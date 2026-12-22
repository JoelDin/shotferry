"""Plain folders, and memory cards or cameras that mount as a disk."""

from __future__ import annotations

import getpass
import os
import shutil
import string
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from ..models import Device, MediaFile, SourceError
from .common import read_path, require, walk


def _windows_volumes() -> list[tuple[str, str]]:
    import ctypes

    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    result = []
    for i, letter in enumerate(string.ascii_uppercase):
        root = f"{letter}:\\"
        if mask & (1 << i) and kernel.GetDriveTypeW(root) == 2:  # removable
            label = ctypes.create_unicode_buffer(261)
            kernel.GetVolumeInformationW(root, label, 261, None, None, None, None, 0)
            result.append((root, label.value or root[:2]))
    return result


def _mount_parents() -> list[Path]:
    if sys.platform == "darwin":
        return [Path("/Volumes")]
    user = getpass.getuser()
    return [Path("/run/media") / user, Path("/media") / user, Path("/mnt")]


def volumes() -> list[tuple[str, str]]:
    """[(path, name)] of the removable volumes."""
    if sys.platform == "win32":
        return _windows_volumes()
    result = []
    for parent in _mount_parents():
        try:
            children = sorted(parent.iterdir())
        except OSError:
            continue
        result += [(str(c), c.name) for c in children if not c.is_symlink()]
    return result


def _space(path: str) -> tuple[int | None, int | None]:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None, None
    return usage.total, usage.free


def _card(path: str, name: str) -> Device:
    return Device(f"disk:{path}", "card", name, path, "ready", "disk", *_space(path))


def detect() -> tuple[list[Device], list[str]]:
    cards = []
    for path, name in volumes():
        try:
            if os.path.isdir(os.path.join(path, "DCIM")):
                cards.append(_card(path, name))
        except OSError:
            continue
    return cards, []


def open_device(device_id: str) -> FolderSource:
    prefix, _, path = device_id.partition(":")
    if not os.path.isabs(path) or not os.path.isdir(path):
        raise SourceError("not_found", path)
    try:
        with os.scandir(path):
            pass
    except PermissionError as e:
        raise SourceError("no_access", path) from e
    except OSError as e:
        raise SourceError("disconnected", path) from e
    name = Path(path).name or path
    if prefix == "disk":
        return FolderSource(_card(path, name), path)
    return FolderSource(Device(device_id, "folder", name, path, "ready", "disk", *_space(path)), path)


class FolderSource:
    def __init__(self, device: Device, root: str):
        self.device = device
        self._root = root

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        found: list[MediaFile] = []
        require(os.path.isdir(self._root))
        walk(self._root, "", found, progress, cancelled)
        require(os.path.isdir(self._root))
        progress(len(found))
        return found

    def read(self, file: MediaFile) -> Iterator[bytes]:
        return read_path(file.ref)

    def close(self) -> None:
        pass
