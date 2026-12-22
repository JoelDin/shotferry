"""Finding devices and opening them. Platform-specific modules are imported only when needed."""

from __future__ import annotations

import importlib
import logging
import os
import shutil
import sys
import threading
import time

from ..models import Device, Source, SourceError
from .common import categorize, clean_serial

__all__ = ["categorize", "list_devices", "open_source"]

DETECT_TIMEOUT = 8.0
_PREFIXES = {
    "iphone": "iphone",
    "adb": "adb",
    "mtp": "mtp",
    "disk": "folder",
    "folder": "folder",
    "demo": "demo",
}
_running: dict[str, threading.Thread] = {}
_lock = threading.Lock()


def _mtp_module() -> str | None:
    if sys.platform == "win32":
        return "winmtp"
    if sys.platform.startswith("linux"):
        return "gvfs"
    return None


def _detector_names() -> list[str]:
    names = ["iphone", "adb", _mtp_module(), "folder"]
    if os.environ.get("SHOTFERRY_DEMO") == "1":
        names.append("demo")
    return [n for n in names if n]


def _detect(name: str) -> tuple[list[Device], list[str]]:
    return importlib.import_module(f".{name}", __name__).detect()


def list_devices() -> tuple[list[Device], list[str]]:
    results: dict[str, tuple[list[Device], list[str]]] = {}

    def run(name: str) -> None:
        try:
            results[name] = _detect(name)
        except Exception:
            logging.getLogger(__name__).debug("detector %s failed", name, exc_info=True)

    names = _detector_names()
    started = []
    with _lock:
        for name in names:
            # a detector still stuck from last time is not started again
            if name in _running and _running[name].is_alive():
                continue
            thread = _running[name] = threading.Thread(target=run, args=(name,), daemon=True)
            thread.start()
            started.append(thread)
    deadline = time.monotonic() + DETECT_TIMEOUT
    for thread in started:
        thread.join(max(0.0, deadline - time.monotonic()))

    devices: list[Device] = []
    hints: list[str] = []
    for name in names:
        found, codes = results.get(name, ([], []))
        devices += found
        hints += [c for c in codes if c not in hints]
    devices = _dedupe(devices)
    hints += [c for c in _android_hints(devices) if c not in hints]
    return devices, hints


def _dedupe(devices: list[Device]) -> list[Device]:
    """One Android seen through adb and MTP is listed once: adb, unless only MTP is usable."""

    def serials(prefix: str, ready: bool) -> set[str]:
        return {
            clean_serial(d.id[len(prefix) :])
            for d in devices
            if d.id.startswith(prefix) and (d.status == "ready" or not ready)
        }

    adb_ready, adb_all, mtp_all = serials("adb:", True), serials("adb:", False), serials("mtp:", False)
    result = []
    for d in devices:
        prefix, _, serial = d.id.partition(":")
        key = clean_serial(serial)
        if prefix == "mtp" and key in adb_ready:
            continue
        if prefix == "adb" and d.status != "ready" and key in adb_all & mtp_all:
            continue
        result.append(d)
    return result


def _android_hints(devices: list[Device]) -> list[str]:
    if any(d.id.startswith(("adb:", "mtp:")) for d in devices):
        return []
    from .adb import find_adb

    module = _mtp_module()
    if module is None:
        return [] if find_adb() else ["adb_missing"]
    if module == "gvfs":
        return [] if shutil.which("gio") or find_adb() else ["mtp_missing"]
    try:
        importlib.import_module("win32com.client")
    except ImportError:
        return ["mtp_missing"]
    return []


def open_source(device_id: str) -> Source:
    prefix, _, rest = device_id.partition(":")
    if prefix not in _PREFIXES or not rest:
        raise SourceError("not_found", device_id)
    return importlib.import_module(f".{_PREFIXES[prefix]}", __name__).open_device(device_id)
