"""Android over MTP on Linux, through the GNOME virtual file system (`gio` and its FUSE mount)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

from ..models import Device, MediaFile, SourceError
from .common import ANDROID_ROOTS, clean_serial, primary_first, read_path, require, walk


def _gio(*args: str, timeout: float = 6) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["gio", *args],
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C.UTF-8"},
    )


def parse_mounts(output: str) -> list[tuple[str, str, str]]:
    """[(serial, name, mtp uri)] from `gio mount -li`."""
    found: dict[str, tuple[str, str, str]] = {}
    name, is_mtp = None, False
    for line in output.splitlines():
        if m := re.match(r"\s*Volume\(\d+\): (.+)", line):
            name, is_mtp = m.group(1), False
        elif "Type:" in line:
            is_mtp = "MTP" in line
        elif is_mtp and (m := re.search(r"activation_root=(mtp://([^/]+)/?)", line)):
            uri, host = m.group(1), m.group(2)
            if host.lower().startswith("apple"):
                continue
            serial = clean_serial(host.rsplit("_", 1)[-1])
            found[host] = (serial, name or "Android", uri)
    return list(found.values())


def _mount_path(uri: str) -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "gvfs" / f"mtp:host={re.match(r'mtp://([^/]+)', uri).group(1)}"


def _storages(base: Path) -> list[Path]:
    try:
        return primary_first([p for p in base.iterdir() if p.is_dir()], lambda p: p.name)
    except OSError:
        return []


def _with_space(device: Device, base: Path) -> Device:
    storages = _storages(base)
    if not storages:
        return device
    try:
        usage = shutil.disk_usage(storages[0])
    except OSError:
        return device
    return replace(device, capacity=usage.total or None, free=usage.free if usage.total else None)


def _listed() -> list[tuple[str, str, str]]:
    if not shutil.which("gio"):
        return []
    return parse_mounts(_gio("mount", "-li").stdout)


def _device(serial: str, name: str) -> Device:
    return Device(f"mtp:{serial}", "android", name, "Android · MTP", connection="mtp")


def detect() -> tuple[list[Device], list[str]]:
    return [_with_space(_device(s, n), _mount_path(uri)) for s, n, uri in _listed()], []


def open_device(device_id: str) -> GvfsSource:
    serial = device_id.partition(":")[2]
    try:
        entry = next((e for e in _listed() if e[0] == serial), None)
        if entry is None:
            raise SourceError("not_found", device_id)
        _gio("mount", entry[2], timeout=20)  # fails harmlessly when already mounted
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SourceError("disconnected", str(e)) from e
    base = _mount_path(entry[2])
    if not _storages(base):
        raise SourceError("locked")
    return GvfsSource(_with_space(_device(serial, entry[1]), base), base)


class GvfsSource:
    def __init__(self, device: Device, base: Path):
        self.device = device
        self._base = base

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        storages = _storages(self._base)
        require(bool(storages))
        found: list[MediaFile] = []
        for index, storage in enumerate(storages):
            prefix = "" if index == 0 else f"{storage.name}/"
            for root in ANDROID_ROOTS:
                path = storage / root
                if path.is_dir():
                    walk(str(path), prefix + root, found, progress, cancelled)
        require(cancelled() or bool(_storages(self._base)))
        return found

    def read(self, file: MediaFile) -> Iterator[bytes]:
        return read_path(file.ref)

    def close(self) -> None:
        pass  # the mount belongs to the desktop, which may be using it
