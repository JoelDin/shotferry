"""Android over USB debugging. Only `devices`, `find`, `stat`, `df` and `cat` are ever run."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

from ..models import Device, MediaFile, SourceError
from .common import ANDROID_ROOTS, CHUNK, is_media, make_file

END = "__SHOTFERRY_END__"
INTERNAL = "/sdcard"
_STAT_LINE = re.compile(r"^(\d+) (\d+) (/.*)$")


def find_adb() -> str | None:
    if found := shutil.which("adb"):
        return found
    exe = "adb.exe" if sys.platform == "win32" else "adb"
    roots = [os.environ.get(v) for v in ("ANDROID_HOME", "ANDROID_SDK_ROOT")]
    home = Path.home()
    roots += [home / "Android" / "Sdk", home / "Library" / "Android" / "sdk"]
    if local := os.environ.get("LOCALAPPDATA"):
        roots.append(Path(local) / "Android" / "Sdk")
    for root in filter(None, roots):
        path = Path(root) / "platform-tools" / exe
        if path.is_file():
            return str(path)
    return None


def _no_window() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def _run(args: list[str], timeout: float = 6) -> str:
    result = subprocess.run(
        args, check=False, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **_no_window()
    )
    return result.stdout.decode("utf-8", "surrogateescape")


def quote(path: str) -> str:
    """Single-quoted for the device shell, so that no file name can be read as a command."""
    return "'" + path.replace("'", "'\\''") + "'"


def parse_devices(output: str) -> list[tuple[str, str, str]]:
    """[(serial, status, model)] from `adb devices -l`."""
    result = []
    for line in output.splitlines():
        match = re.match(r"^(\S+)\s+(device|unauthorized|no permissions)\b(.*)$", line)
        if not match:
            continue
        serial, state, rest = match.groups()
        status = {"device": "ready", "unauthorized": "unauthorized"}.get(state, "no_access")
        model = re.search(r"\bmodel:(\S+)", rest)
        result.append((serial, status, model.group(1).replace("_", " ") if model else "Android"))
    return result


def parse_df(output: str) -> tuple[int | None, int | None]:
    for line in reversed(output.splitlines()):
        numbers = re.search(r"\s(\d+)\s+(\d+)\s+(\d+)\s+\d+%", line)
        if numbers:
            return int(numbers.group(1)) * 1024, int(numbers.group(3)) * 1024
    return None, None


def _describe(adb: str, serial: str, status: str, model: str) -> Device:
    capacity = free = None
    if status == "ready":
        try:
            capacity, free = parse_df(_run([adb, "-s", serial, "exec-out", f"df -k {INTERNAL}"], 3))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return Device(f"adb:{serial}", "android", model, "Android · ADB", status, "adb", capacity, free)


def _listed(adb: str) -> list[tuple[str, str, str]]:
    return parse_devices(_run([adb, "devices", "-l"]))


def detect() -> tuple[list[Device], list[str]]:
    adb = find_adb()
    if not adb:
        return [], []
    return [_describe(adb, *d) for d in _listed(adb)], []


def open_device(device_id: str) -> AdbSource:
    serial = device_id.partition(":")[2]
    adb = find_adb()
    if not adb:
        raise SourceError("not_found", "adb")
    try:
        entry = next((d for d in _listed(adb) if d[0] == serial), None)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SourceError("disconnected", str(e)) from e
    if entry is None:
        raise SourceError("not_found", device_id)
    if entry[1] != "ready":
        raise SourceError(entry[1])
    return AdbSource(adb, _describe(adb, *entry))


def scan_script(volumes: list[str]) -> str:
    bases = [quote(f"{v}/{root}") for v in [INTERNAL, *volumes] for root in ANDROID_ROOTS]
    # `stat -c` through `find -exec`, because older toybox has no `find -printf`
    return (
        f"for d in {' '.join(bases)}; do "
        '[ -d "$d" ] && find "$d" -name \'.*\' -prune -o -type f '
        "-exec stat -c '%s %Y %n' {} + 2>/dev/null; "
        f"done; echo {END}"
    )


class AdbSource:
    parallel = 3

    def __init__(self, adb: str, device: Device):
        self.device = device
        self._adb = adb
        self._serial = device.id.partition(":")[2]

    def _command(self, script: str) -> list[str]:
        return [self._adb, "-s", self._serial, "exec-out", script]

    def _volumes(self) -> list[str]:
        names = _run(self._command("ls /storage 2>/dev/null"), 10).split()
        return [f"/storage/{n}" for n in names if n not in ("emulated", "self") and "/" not in n]

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        try:
            volumes = self._volumes()
            process = subprocess.Popen(
                self._command(scan_script(volumes)),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                **_no_window(),
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise SourceError("disconnected", str(e)) from e
        found: list[MediaFile] = []
        complete = broken = False
        last = None
        try:
            for raw in process.stdout:
                if cancelled():
                    return found
                line = raw.decode("utf-8", "surrogateescape").rstrip("\r\n")
                if line == END:
                    complete = True
                    continue
                match = _STAT_LINE.match(line)
                if not match:
                    # rest of a name with a line break in it: the previous entry is cut short
                    if last is not None and not broken:
                        found.pop()
                    broken = True
                    continue
                broken = False
                last = self._parse(match, volumes)
                if last is not None:
                    found.append(last)
                    if len(found) % 100 == 0:
                        progress(len(found))
        finally:
            if process.poll() is None and not complete:
                process.kill()
            process.wait()
            process.stdout.close()
        require(complete)
        progress(len(found))
        return found

    def _parse(self, match: re.Match, volumes: list[str]) -> MediaFile | None:
        size, mtime, path = int(match[1]), int(match[2]), match[3]
        for volume in [INTERNAL, *volumes]:
            if path.startswith(volume + "/"):
                folder, _, name = path[len(volume) + 1 :].rpartition("/")
                if volume != INTERNAL:
                    folder = f"{volume.rsplit('/', 1)[1]}/{folder}"
                return make_file(folder, name, size, mtime, path) if is_media(name) else None
        return None

    def read(self, file: MediaFile) -> Iterator[bytes]:
        process = subprocess.Popen(
            self._command(f"cat {quote(file.ref)} 2>/dev/null"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            **_no_window(),
        )
        # a stalled cable must not block the import for ever
        stalled = threading.Event()

        def stall() -> None:
            stalled.set()
            process.kill()

        total = 0
        try:
            while True:
                timer = threading.Timer(60, stall)
                timer.daemon = True
                timer.start()
                try:
                    chunk = process.stdout.read(CHUNK)
                finally:
                    timer.cancel()
                if not chunk:
                    break
                total += len(chunk)
                yield chunk
            status = process.wait(timeout=30)
            # exec-out does not always pass the remote status on, hence the size check
            if stalled.is_set() or status != 0 or total != file.size:
                raise OSError(f"adb read {total} of {file.size} bytes (status {status}): {file.path}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()

    def close(self) -> None:
        pass


def require(complete: bool) -> None:
    if not complete:
        raise SourceError("disconnected")
