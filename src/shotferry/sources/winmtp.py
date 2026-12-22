"""Android over MTP on Windows, through the Shell COM objects (as Explorer does).

COM objects cannot change threads, so one worker thread owns all of them and the rest only hold indexes."""

from __future__ import annotations

import os
import queue
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path

from ..models import Device, MediaFile, SourceError
from .common import ANDROID_ROOTS, clean_serial, is_media, make_file, primary_first, read_path

THIS_PC = 17
# no progress window, yes to all, no folder confirmation, no error dialogs
COPY_FLAGS = 4 | 16 | 512 | 1024

_jobs: queue.Queue = queue.Queue()
_thread: threading.Thread | None = None
_lock = threading.Lock()
_busy = threading.Event()
_last_detected: list[Device] = []


def _initialize() -> None:
    import pythoncom

    pythoncom.CoInitialize()


def _shell():
    import win32com.client

    return win32com.client.Dispatch("Shell.Application")


def _worker() -> None:
    try:
        _initialize()
    except Exception:  # noqa: BLE001, S110
        pass  # every job will then fail and report it
    while True:
        function, args, future = _jobs.get()
        _busy.set()
        try:
            future.set_result(function(*args))
        except BaseException as e:  # noqa: BLE001
            future.set_exception(e)
        finally:
            # no reference to a COM object may survive into the next wait
            function = args = future = None
            _busy.clear()


def _call(function, *args, timeout: float = 900):
    global _thread
    with _lock:
        if _thread is None:
            _thread = threading.Thread(target=_worker, name="shell-com", daemon=True)
            _thread.start()
    future: Future = Future()
    _jobs.put((function, args, future))
    try:
        return future.result(timeout)
    except SourceError:
        raise
    except Exception as e:
        raise OSError(f"Windows Shell: {e or type(e).__name__}") from e


def _phones() -> list:
    """[(serial, name, Shell item)] of the MTP devices in "This PC"."""
    phones = []
    for item in _shell().NameSpace(THIS_PC).Items():
        path = str(item.Path).lower()
        if item.IsFileSystem or "usb#vid_" not in path or "vid_05ac" in path:  # 05ac = Apple
            continue
        m = re.search(r"usb#vid_[0-9a-f]{4}&pid_[0-9a-f]{4}(?:&mi_[0-9a-f]{2})?#([^#]+)#", path)
        phones.append((clean_serial(m.group(1) if m else path), str(item.Name), item))
    return phones


def _device(serial: str, name: str) -> Device:
    return Device(f"mtp:{serial}", "android", name, "Android · MTP", connection="mtp")


def _detect_job() -> list[Device]:
    return [_device(serial, name) for serial, name, _ in _phones()]


def detect() -> tuple[list[Device], list[str]]:
    global _last_detected
    # while a long copy holds the worker, the list from before is still the best answer
    if not _busy.is_set():
        _last_detected = _call(_detect_job, timeout=7)
    return list(_last_detected), []


def _folder_items(folder) -> list:
    return [i for i in folder.Items() if i.IsFolder]


def _child(folder, name: str):
    for item in _folder_items(folder):
        if str(item.Name).lower() == name.lower():
            return item.GetFolder
    return None


def _real_name(item) -> str:
    """With its extension, which Explorer may hide in item.Name."""
    try:
        if name := item.ExtendedProperty("System.FileName"):
            return str(name)
    except Exception:  # noqa: BLE001, S110
        pass
    return str(item.Name)


def _size(item) -> int:
    try:
        if (size := item.ExtendedProperty("System.Size")) is not None:
            return int(size)  # item.Size overflows beyond 2 GB
    except Exception:  # noqa: BLE001, S110
        pass
    return int(item.Size)


def _mtime(item) -> float:
    try:
        return item.ModifyDate.timestamp()
    except Exception:  # noqa: BLE001
        return time.time()


def _open_job(serial: str, store: dict) -> str:
    phone = next((p for p in _phones() if p[0] == serial), None)
    if phone is None:
        raise SourceError("not_found", serial)
    try:
        storages = [(str(i.Name), i.GetFolder) for i in _folder_items(phone[2].GetFolder)]
    except Exception:  # noqa: BLE001
        storages = []
    if not storages:
        raise SourceError("locked")
    store["storages"] = primary_first(storages, lambda s: s[0])
    return phone[1]


def _roots_job(store: dict) -> list[tuple[str, int]]:
    """[(relative path, folder index)] of the media roots that exist."""
    roots = []
    for index, (storage_name, storage) in enumerate(store["storages"]):
        prefix = "" if index == 0 else f"{storage_name}/"
        for root in ANDROID_ROOTS:
            folder = storage
            for part in root.split("/"):
                folder = _child(folder, part) if folder is not None else None
            if folder is not None:
                roots.append((prefix + root, len(store["folders"])))
                store["folders"].append(folder)
    return roots


def _list_job(store: dict, index: int, relative: str) -> tuple[list, list[tuple[str, int]]]:
    """Files of one folder as (name, size, mtime, item index), and its subfolders."""
    files, subfolders = [], []
    for item in store["folders"][index].Items():
        if item.IsFolder:
            name = str(item.Name)
            if not name.startswith("."):
                subfolders.append((f"{relative}/{name}", len(store["folders"])))
                store["folders"].append(item.GetFolder)
            continue
        name = _real_name(item)
        if is_media(name):
            files.append((name, _size(item), _mtime(item), len(store["items"])))
            store["items"].append(item)
    return files, subfolders


def _copy_job(store: dict, index: int, size: int, directory: str) -> str:
    _shell().NameSpace(directory).CopyHere(store["items"][index], COPY_FLAGS)
    deadline = time.monotonic() + 120 + size / 2e6  # at least 2 MB/s
    while time.monotonic() < deadline:
        time.sleep(0.2)
        present = [p for p in Path(directory).iterdir() if p.is_file()]
        if len(present) == 1 and present[0].stat().st_size == size:
            done = Path(directory) / "complete"
            try:
                os.rename(present[0], done)  # fails while Windows is still writing
            except PermissionError:
                continue
            return str(done)
    raise OSError("Windows did not finish copying the file in time")


def open_device(device_id: str) -> WinMtpSource:
    serial = device_id.partition(":")[2]
    store: dict = {"storages": [], "folders": [], "items": []}
    try:
        name = _call(_open_job, serial, store, timeout=30)
    except OSError as e:
        raise SourceError("disconnected", str(e)) from e
    return WinMtpSource(_device(serial, name), store)


class WinMtpSource:
    def __init__(self, device: Device, store: dict):
        self.device = device
        self._store = store

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        found: list[MediaFile] = []
        try:
            pending = _call(_roots_job, self._store)
            # one job per folder, so that detection can get in between
            while pending and not cancelled():
                relative, index = pending.pop()
                files, subfolders = _call(_list_job, self._store, index, relative)
                found += [make_file(relative, n, s, m, i) for n, s, m, i in files]
                pending += subfolders
                progress(len(found))
        except OSError as e:
            raise SourceError("disconnected", str(e)) from e
        return found

    def read(self, file: MediaFile) -> Iterator[bytes]:
        directory = tempfile.mkdtemp(prefix="shotferry-")
        try:
            copy = _call(_copy_job, self._store, file.ref, file.size, directory, timeout=None)
            yield from read_path(copy)
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def close(self) -> None:
        def release() -> None:
            for value in self._store.values():
                value.clear()

        try:
            _call(release, timeout=10)
        except OSError:
            pass
