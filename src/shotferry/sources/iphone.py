"""iPhone and iPad over USB, through pymobiledevice3 (AFC). Only listing, stat and read are used."""

from __future__ import annotations

import asyncio
import concurrent.futures
import sys
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace

from ..models import Device, MediaFile, SourceError
from .common import CHUNK, is_media, make_file

ROOT = "DCIM"
AT_ONCE = 32

_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _loop_lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="iphone-loop", daemon=True).start()
        return _loop


def _run(function, *args, timeout: float | None = 30, **kwargs):
    """Runs an async (or decorated async) call on the private loop and waits for it."""

    async def call():
        return await asyncio.wait_for(function(*args, **kwargs), timeout)

    future = asyncio.run_coroutine_threadsafe(call(), _get_loop())
    try:
        return future.result()
    except (asyncio.TimeoutError, concurrent.futures.TimeoutError) as e:
        raise OSError("the iPhone did not answer in time") from e


def udid_normal(serial: str) -> str:
    """Windows sometimes reports the UDID without its hyphen."""
    s = serial.replace("-", "").upper()
    return f"{s[:8]}-{s[8:]}" if len(s) == 24 else s


def _api():
    """(list_devices, create_using_usbmux, AfcService), imported late: it is slow."""
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.afc import AfcService
    from pymobiledevice3.usbmux import list_devices

    return list_devices, create_using_usbmux, AfcService


def _usb_devices() -> list:
    return [d for d in _run(_api()[0], timeout=5) if d.is_usb]


def _open_afc(lockdown):
    afc_class = _api()[2]

    async def start():
        service = afc_class(lockdown=lockdown)
        await service.__aenter__()
        return service

    return _run(start, timeout=10)


def _space(afc) -> tuple[int | None, int | None]:
    # not lockdown's com.apple.disk_usage: iOS 27 never answers it, and giving up breaks the connection
    try:
        info = _run(afc.get_device_info, timeout=3)
        return int(info["FSTotalBytes"]), int(info["FSFreeBytes"])
    except Exception:  # noqa: BLE001
        return None, None


def _describe(lockdown, udid: str) -> Device:
    values = lockdown.all_values or {}
    paired = getattr(lockdown, "paired", True)
    version = values.get("ProductVersion")
    return Device(
        id=f"iphone:{udid}",
        kind="iphone",
        name=values.get("DeviceName") or "iPhone",
        detail=f"iOS {version}" if version else "",
        status="ready" if paired else "untrusted",
        connection="usb",
    )


def _with_space(device: Device, afc) -> Device:
    capacity, free = _space(afc)
    return replace(device, capacity=capacity, free=free)


def _error_code(error: Exception) -> str:
    from pymobiledevice3 import exceptions as ex

    if isinstance(error, ex.PasswordRequiredError):
        return "locked"
    if isinstance(error, (ex.NotTrustedError, ex.PairingError, ex.NotPairedError)):
        return "untrusted"
    return "disconnected"


def detect() -> tuple[list[Device], list[str]]:
    try:
        usb = _usb_devices()
    except Exception:  # noqa: BLE001
        # on Linux usbmuxd only runs while an iPhone is plugged in
        return [], [] if sys.platform.startswith("linux") else ["apple_driver_missing"]
    devices = []
    for d in usb:
        udid = udid_normal(d.serial)
        try:
            lockdown = _run(_api()[1], serial=d.serial, autopair=False, timeout=5)
            try:
                device = _describe(lockdown, udid)
                if device.status == "ready":
                    device = _measure(device, lockdown)
            finally:
                _quietly(lockdown.close)
            devices.append(device)
        except Exception as e:  # noqa: BLE001
            code = _error_code(e)
            status = code if code in ("locked", "untrusted") else "untrusted"
            devices.append(Device(f"iphone:{udid}", "iphone", "iPhone", status=status, connection="usb"))
    return devices, []


def _measure(device: Device, lockdown) -> Device:
    try:
        afc = _open_afc(lockdown)
    except Exception:  # noqa: BLE001
        return device
    try:
        return _with_space(device, afc)
    finally:
        _quietly(afc.aclose)


def open_device(device_id: str) -> IPhoneSource:
    udid = udid_normal(device_id.partition(":")[2])
    connect = _api()[1]
    try:
        serial = next((d.serial for d in _usb_devices() if udid_normal(d.serial) == udid), None)
    except Exception as e:
        raise SourceError("disconnected", str(e)) from e
    if serial is None:
        raise SourceError("not_found", device_id)
    lockdown = None
    try:
        lockdown = _run(connect, serial=serial, autopair=True, pair_timeout=60, timeout=75)
        afc = _open_afc(lockdown)
        device = _with_space(_describe(lockdown, udid), afc)
    except Exception as e:
        if lockdown is not None:
            _quietly(lockdown.close)
        raise SourceError(_error_code(e), str(e)) from e
    return IPhoneSource(device, lockdown, afc)


def _quietly(function, *args) -> None:
    try:
        _run(function, *args, timeout=5)
    except Exception:  # noqa: BLE001, S110
        pass


class IPhoneSource:
    def __init__(self, device: Device, lockdown, afc):
        self.device = device
        self._lockdown = lockdown
        self._afc = afc

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        try:
            return _run(self._scan, progress, cancelled, timeout=None)
        except Exception as e:
            raise SourceError(_error_code(e), str(e)) from e

    async def _scan(self, progress, cancelled) -> list[MediaFile]:
        from pymobiledevice3.exceptions import AfcFileNotFoundError

        found: list[MediaFile] = []
        limit = asyncio.Semaphore(AT_ONCE)

        async def look(folder: str, name: str, subfolders: list[str]) -> None:
            async with limit:
                if cancelled():
                    return
                try:
                    st = await asyncio.wait_for(self._afc.stat(f"/{folder}/{name}"), 30)
                except AfcFileNotFoundError:
                    return
            if st["st_ifmt"] == "S_IFDIR":
                subfolders.append(f"{folder}/{name}")
            elif st["st_ifmt"] == "S_IFREG" and is_media(name):
                found.append(make_file(folder, name, st["st_size"], st["st_mtime"].timestamp()))
                if len(found) % 100 == 0:
                    progress(len(found))

        pending = [ROOT]
        while pending and not cancelled():
            folder = pending.pop(0)
            names = await asyncio.wait_for(self._afc.listdir(f"/{folder}"), 120)
            # inside DCIM/xxxAPPLE only media is worth a round trip
            wanted = [n for n in names if not n.startswith(".") and "/" not in n]
            if folder != ROOT:
                wanted = [n for n in wanted if is_media(n)]
            await asyncio.gather(*(look(folder, n, pending) for n in wanted))
            pending.sort()
            progress(len(found))
        found.sort(key=lambda f: (f.folder, f.name))
        return found

    def read(self, file: MediaFile) -> Iterator[bytes]:
        try:
            handle = _run(self._afc.fopen, f"/{file.path}")
        except Exception as e:
            raise OSError(f"cannot open {file.path}: {e}") from e
        try:
            remaining = file.size
            while remaining > 0:
                try:
                    chunk = _run(self._afc.fread, handle, min(CHUNK, remaining), timeout=60)
                except Exception as e:
                    raise OSError(f"cannot read {file.path}: {e}") from e
                if not chunk:
                    raise OSError(f"{file.path} ended {remaining} bytes early")
                remaining -= len(chunk)
                yield chunk
        finally:
            _quietly(self._afc.fclose, handle)

    def close(self) -> None:
        _quietly(self._afc.aclose)
        _quietly(self._lockdown.close)
