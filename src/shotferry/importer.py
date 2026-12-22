"""What to copy (plan), copying it (ImportJob) and checking it afterwards (verify)."""

from __future__ import annotations

import contextlib
import errno
import filecmp
import itertools
import os
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from . import config, library, metadata
from .models import (
    IMAGE_EXTENSIONS,
    SIDECAR_EXTENSIONS,
    VIDEO_EXTENSIONS,
    Device,
    MediaFile,
    Source,
    SourceError,
)

FREE_MARGIN = 500 * 1024 * 1024
MAX_FAILURES_IN_A_ROW = 20
MAX_ERRORS_KEPT = 100
_DISK_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}


class ImportFailure(Exception):
    """Stops the whole job. Codes: disconnected, disk_full, destination_unavailable, bad_destination."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class _Cancelled(Exception):
    pass


class _FileError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------- what is on the device


def kind_of(name: str) -> str:
    extension = os.path.splitext(name)[1].lower()
    if extension in VIDEO_EXTENSIONS:
        return "video"
    return "sidecar" if extension in SIDECAR_EXTENSIONS else "photo"


def quick_date(file: MediaFile) -> datetime | None:
    """The best date known without reading the file."""
    return metadata.name_date(file.name) or metadata.from_timestamp(file.mtime)


def _member_order(file: MediaFile) -> tuple:
    extension = os.path.splitext(file.name)[1].lower()
    rank = 0 if extension in IMAGE_EXTENSIONS else 1 if extension in VIDEO_EXTENSIONS else 2
    return rank, file.name


def groups(files: list[MediaFile]) -> list[list[MediaFile]]:
    """Files that belong together, photo first, then video, then sidecar."""
    found: dict[tuple, list[MediaFile]] = {}
    for file in files:
        found.setdefault((file.folder, library.group_stem(file.name)), []).append(file)
    return [sorted(members, key=_member_order) for _, members in sorted(found.items())]


def _parse_day(value) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def apply_filters(files: list[MediaFile], filters: dict, ids: dict[int, MediaFile] | None = None) -> list[MediaFile]:
    """Raises ValueError or TypeError for malformed filters."""
    kinds = set(filters["kinds"]) if filters.get("kinds") is not None else None
    categories = set(filters["categories"]) if filters.get("categories") is not None else None
    first, last = _parse_day(filters.get("from")), _parse_day(filters.get("to"))
    folders = filters.get("folders")
    if folders is not None:
        folders = [str(f).strip("/") for f in folders]
    wanted = filters.get("file_ids")
    if wanted is not None:
        wanted = {(ids or {})[i] for i in wanted if i in (ids or {})}

    def matches(file: MediaFile) -> bool:
        kind = kind_of(file.name)
        if kinds is not None and (kind if kind != "sidecar" else "photo") not in kinds:
            return False
        if categories is not None and file.category not in categories:
            return False
        if folders is not None and not any(
            not f or file.folder == f or file.folder.startswith(f + "/") for f in folders
        ):
            return False
        if first or last:
            taken = quick_date(file)
            if taken is None or (first and taken.date() < first) or (last and taken.date() > last):
                return False
        return wanted is None or file in wanted

    selected = []
    for members in groups(files):
        lead = members[0]
        for file in members:
            follows = kind_of(file.name) == "sidecar" and kind_of(lead.name) != "sidecar"
            if matches(lead if follows else file):
                selected.append(file)
    return selected


# ---------------------------------------------------------------- plan


@dataclass
class Plan:
    device: Device
    destination: Path
    layout: str
    rename: bool
    groups: list[list[MediaFile]]  # only the files to copy
    anchors: list[tuple[str, str] | None]  # per group, a sibling that was copied before
    existed: bool
    existing: int
    conflicts: list[dict]
    free: int
    examples: list[dict]

    @property
    def new(self) -> int:
        return sum(len(g) for g in self.groups)

    @property
    def new_bytes(self) -> int:
        return sum(f.size for g in self.groups for f in g)

    @property
    def fits(self) -> bool:
        return not self.groups or self.free - self.new_bytes >= FREE_MARGIN

    def as_dict(self) -> dict:
        return {
            "new": self.new,
            "new_bytes": self.new_bytes,
            "existing": self.existing,
            "conflicts": self.conflicts[:MAX_ERRORS_KEPT],
            "conflicts_total": len(self.conflicts),
            "free": self.free,
            "fits": self.fits,
            "examples": self.examples,
        }


def check_destination(device: Device, destination: str) -> Path:
    if not destination or not os.path.isabs(destination):
        raise ImportFailure("bad_destination", "not an absolute path")
    path = Path(os.path.abspath(destination))
    if path.exists() and not path.is_dir():
        raise ImportFailure("bad_destination", "not a folder")
    kind, _, root = device.id.partition(":")
    # phones and cards are only ever read
    if kind in ("disk", "folder") and root and path.resolve().is_relative_to(Path(root).resolve()):
        raise ImportFailure("bad_destination", "inside the folder being imported")
    return path


def make_plan(device: Device, files: list[MediaFile], destination: str, filters: dict | None = None,
              options: dict | None = None, ids: dict[int, MediaFile] | None = None) -> Plan:  # fmt: skip
    path = check_destination(device, destination)
    options = options or {}
    layout = options.get("layout", "month")
    if layout not in library.LAYOUTS:
        raise ValueError("unknown layout")
    rename = bool(options.get("rename", True))
    try:
        index = library.Index(path)
    except OSError as error:
        raise ImportFailure("destination_unavailable", str(error)) from error

    selected = set(apply_filters(files, filters or {}, ids))
    todo, anchors, conflicts, existing = [], [], [], 0
    for members in groups(files):
        new, anchor = [], None
        for file in members:
            found = index.lookup(device.id, file)
            if found and found[0] == file.size:
                anchor = anchor or (file.name, found[1])
            if file not in selected:
                continue
            if found is None:
                new.append(file)
            elif found[0] == file.size:
                existing += 1
            else:
                conflicts.append({"path": file.path, "device_size": file.size, "copied_size": found[0]})
        if new:
            todo.append(new)
            anchors.append(anchor)

    namer = library.Namer(path, index)
    examples = []
    for members, anchor in itertools.islice(zip(todo, anchors), 5):
        names = namer.choose(members, quick_date(members[0]), layout, rename, anchor)
        examples += [{"from": f.path, "to": n} for f, n in zip(members, names)]
    free = library.disk_space(path)[0]
    return Plan(device, path, layout, rename, todo, anchors, path.is_dir(), existing, conflicts, free, examples[:5])


# ---------------------------------------------------------------- copy


def move_no_replace(source: Path, target: Path) -> None:
    """Rename that never overwrites. Raises FileExistsError."""
    if sys.platform == "win32":
        os.rename(source, target)
        return
    try:
        os.link(source, target)
    except FileExistsError:
        raise
    except OSError:  # exFAT and others have no hard links: claim the name, then rename over our claim
        os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        try:
            os.replace(source, target)
        except OSError:
            target.unlink(missing_ok=True)
            raise
    else:
        source.unlink()


def _sync_folder(path: Path) -> None:
    if sys.platform != "win32":
        try:
            handle = os.open(path, os.O_RDONLY)
            try:
                os.fsync(handle)
            finally:
                os.close(handle)
        except OSError:
            pass


def is_connected(device: Device) -> bool:
    from . import sources

    kind, _, root = device.id.partition(":")
    if kind in ("disk", "folder"):
        return os.path.isdir(root)
    return any(d.id == device.id and d.status == "ready" for d in sources.list_devices()[0])


class ImportJob:
    def __init__(self, source: Source, plan: Plan, ids: dict[MediaFile, int] | None = None):
        self.source = source
        self.plan = plan
        self.ids = ids or {}
        self.copied_paths: dict[int, Path] = {}
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._parts = itertools.count()
        self._failures = 0
        self._mark = (time.monotonic(), 0)
        self._started = time.monotonic()
        self._data = {
            "state": "running",
            "phase": "copy",
            "files_done": 0,
            "files_total": plan.new,
            "bytes_done": 0,
            "bytes_total": plan.new_bytes,
            "speed": 0.0,
            "eta": None,
            "current": "",
            "last_file_id": None,
            "errors": [],
            "errors_total": 0,
            "destination": str(plan.destination),
            "seconds": 0.0,
            "copied": 0,
            "copied_bytes": 0,
            "error": None,
        }

    # control

    def start(self) -> None:
        self._thread.start()

    def pause(self) -> None:
        with self._lock:
            if self._data["state"] == "running":
                self._resume.clear()
                self._data.update(state="paused", speed=0.0, eta=None)

    def resume(self) -> None:
        with self._lock:
            if self._data["state"] == "paused":
                self._data["state"] = "running"
                self._mark = (time.monotonic(), self._data["bytes_done"])
                self._resume.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._resume.set()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    @property
    def active(self) -> bool:
        return self.status()["state"] in ("running", "paused")

    def status(self) -> dict:
        with self._lock:
            data = dict(self._data, errors=list(self._data["errors"]))
            if data["state"] in ("running", "paused"):
                data["seconds"] = round(time.monotonic() - self._started, 1)
            return data

    # work

    def _run(self) -> None:
        state, error, index = "done", None, None
        try:
            index = self._prepare()
            namer = library.Namer(self.plan.destination, index)
            for members, anchor in zip(self.plan.groups, self.plan.anchors):
                self._copy_group(members, anchor, index, namer)
        except _Cancelled:
            state = "cancelled"
        except ImportFailure as failure:
            state, error = "error", failure.code
            self._note("", failure.code, failure.detail)
        except Exception as failure:  # noqa: BLE001 - never leave the interface waiting for a dead thread
            state, error = "error", "unexpected"
            self._note("", "unexpected", repr(failure))
        with self._lock:
            self._data["phase"] = "finish"
        try:
            if index:
                index.close()
            (self.plan.destination / library.TMP_DIR).rmdir()
        except OSError:
            pass
        seconds = round(time.monotonic() - self._started, 1)
        with self._lock:
            data = self._data
            copied, size, errors = data["copied"], data["copied_bytes"], data["errors_total"]
        if copied or errors:
            try:
                config.add_history(
                    {
                        "date": datetime.now().isoformat(timespec="seconds"),
                        "device_name": self.plan.device.name,
                        "device_kind": self.plan.device.kind,
                        "destination": str(self.plan.destination),
                        "files": copied,
                        "bytes": size,
                        "errors": errors,
                        "seconds": seconds,
                    }
                )
            except OSError:
                pass
        with self._lock:
            self._data.update(state=state, error=error, seconds=seconds, speed=0.0, eta=None, current="")

    def _prepare(self) -> library.Index:
        destination = self.plan.destination
        try:
            if not destination.is_dir():
                if self.plan.existed:  # an unplugged disk: do not recreate its path on another one
                    raise ImportFailure("destination_unavailable")
                destination.mkdir(parents=True, exist_ok=True)
            self._device_number = destination.stat().st_dev
            temporary = destination / library.TMP_DIR
            temporary.mkdir(exist_ok=True)
            for leftover in temporary.glob("*.part"):
                leftover.unlink(missing_ok=True)
            return library.Index(destination)
        except OSError as error:
            raise self._destination_failure(error) from error

    def _destination_failure(self, error: OSError) -> ImportFailure:
        code = "disk_full" if error.errno in _DISK_FULL else "destination_unavailable"
        return ImportFailure(code, str(error))

    def _check_destination(self, size: int) -> None:
        try:
            if self.plan.destination.stat().st_dev != self._device_number:
                raise ImportFailure("destination_unavailable")
        except OSError as error:
            raise ImportFailure("destination_unavailable", str(error)) from error
        if library.disk_space(self.plan.destination)[0] - size < FREE_MARGIN:
            raise ImportFailure("disk_full")

    def _checkpoint(self) -> None:
        self._resume.wait()
        if self._cancel.is_set():
            raise _Cancelled

    def _note(self, path: str, code: str, detail: str = "") -> None:
        with self._lock:
            self._data["errors_total"] += 1
            if len(self._data["errors"]) < MAX_ERRORS_KEPT:
                self._data["errors"].append({"path": path, "code": code, "detail": detail})

    def _copy_group(self, members, anchor, index, namer) -> None:
        ready: list[tuple[MediaFile, Path]] = []
        try:
            for file in members:
                self._checkpoint()
                self._check_destination(file.size)
                part = self.plan.destination / library.TMP_DIR / f"{os.getpid()}-{next(self._parts)}.part"
                with self._lock:
                    self._data["current"] = file.path
                    before = self._data["bytes_done"]
                try:
                    self._download(file, part)
                    ready.append((file, part))
                    self._failures = 0
                except _FileError as error:
                    self._note(file.path, error.code, error.detail)
                    self._failures += 1
                    if self._failures >= MAX_FAILURES_IN_A_ROW:
                        raise ImportFailure("disconnected", error.detail) from error
                with self._lock:
                    self._data["bytes_done"] = before + file.size
                    self._data["files_done"] += 1
        except (_Cancelled, ImportFailure):
            try:  # keep what arrived whole
                self._finish_group(ready, anchor, index, namer)
            except ImportFailure:
                pass
            raise
        self._finish_group(ready, anchor, index, namer)

    def _download(self, file: MediaFile, part: Path) -> None:
        complete = False
        chunks = None
        try:
            try:
                out = open(part, "xb")  # noqa: SIM115
            except OSError as error:
                raise self._destination_failure(error) from error
            received = 0
            try:
                try:
                    chunks = iter(self.source.read(file))
                except Exception as error:
                    raise self._read_failure(error) from error
                while True:
                    self._checkpoint()
                    try:
                        chunk = next(chunks, None)
                    except Exception as error:
                        raise self._read_failure(error) from error
                    if chunk is None:
                        break
                    received += len(chunk)
                    if received > file.size:
                        break
                    try:
                        out.write(chunk)
                    except OSError as error:
                        raise self._destination_failure(error) from error
                    self._progress(len(chunk))
                if received != file.size:
                    raise _FileError("incomplete", f"{received} of {file.size} bytes")
                try:
                    out.flush()
                    os.fsync(out.fileno())
                except OSError as error:
                    raise self._destination_failure(error) from error
            finally:
                try:
                    out.close()
                except OSError:
                    pass
            try:
                os.utime(part, (file.mtime, file.mtime))
            except (OSError, OverflowError, ValueError):
                pass
            complete = True
        finally:
            if hasattr(chunks, "close"):
                with contextlib.suppress(Exception):
                    chunks.close()
            if not complete:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass

    def _read_failure(self, error: Exception) -> Exception:
        """One unreadable file must not block the rest, but a missing phone must stop the job."""
        if isinstance(error, SourceError) and error.code in ("not_found", "no_access"):
            return _FileError(error.code, error.detail)
        if not isinstance(error, (FileNotFoundError, PermissionError)) and not is_connected(self.plan.device):
            return ImportFailure("disconnected", str(error))
        return _FileError("read_error", str(error))

    def _progress(self, size: int) -> None:
        with self._lock:
            data = self._data
            data["bytes_done"] += size
            now = time.monotonic()
            then, done = self._mark
            if now - then >= 0.5:
                current = (data["bytes_done"] - done) / (now - then)
                data["speed"] = current if not data["speed"] else 0.7 * data["speed"] + 0.3 * current
                self._mark = (now, data["bytes_done"])
            if data["speed"]:
                data["eta"] = max(0, round((data["bytes_total"] - data["bytes_done"]) / data["speed"]))

    def _finish_group(self, ready, anchor, index, namer) -> None:
        if not ready:
            return
        try:
            files = [f for f, _ in ready]
            taken = next((d for f, p in ready if (d := metadata.embedded_date(p, f.name))), None)
            taken = taken or metadata.name_date(files[0].name) or metadata.from_timestamp(files[0].mtime)

            def same(i: int, path: Path) -> bool:
                file, part = ready[i]
                try:
                    return path.stat().st_size == file.size and filecmp.cmp(part, path, shallow=False)
                except OSError:
                    return False

            while True:
                names = namer.choose(files, taken, self.plan.layout, self.plan.rename, anchor, same)
                try:
                    while ready:
                        file, part = ready[0]
                        self._place(file, part, names[len(files) - len(ready)], index, namer)
                        ready.pop(0)
                    break
                except FileExistsError:  # someone else took the name meanwhile: choose again
                    namer = library.Namer(self.plan.destination, index)
                    files = [f for f, _ in ready]
        except OSError as error:
            raise self._destination_failure(error) from error
        finally:
            for _, part in ready:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass

    def _place(self, file, part: Path, relative: str, index, namer) -> None:
        folder, _, name = relative.rpartition("/")
        existing = namer.destination / folder / name
        if existing.is_file() and existing.stat().st_size == file.size and filecmp.cmp(part, existing, False):
            part.unlink()  # copied by a run that stopped before writing the index
            copied = False
        else:
            existing.parent.mkdir(parents=True, exist_ok=True)
            move_no_replace(part, existing)
            _sync_folder(existing.parent)
            copied = True
        index.append(library.index_key(self.plan.device.id, file), file.size, relative)
        with self._lock:
            if copied:
                self._data["copied"] += 1
                self._data["copied_bytes"] += file.size
            if file in self.ids:
                self.copied_paths[self.ids[file]] = existing
                if kind_of(file.name) != "sidecar":
                    self._data["last_file_id"] = self.ids[file]


# ---------------------------------------------------------------- verify


def verify(device: Device, files: list[MediaFile], destination: str) -> dict:
    path = check_destination(device, destination)
    if not path.is_dir():
        raise ImportFailure("destination_unavailable")
    index = library.Index(path)
    safe = missing = missing_bytes = damaged = 0
    examples = []
    for file in files:
        found = index.lookup(device.id, file)
        copy = library.resolve_relative(path, found[1]) if found and found[0] == file.size else None
        try:
            size = copy.stat().st_size if copy else None
        except OSError:
            size = None
        if size == file.size:
            safe += 1
            continue
        if size is None:
            missing += 1
            missing_bytes += file.size
        else:
            damaged += 1
        if len(examples) < 20:
            examples.append(file.path)
    return {
        "on_device": len(files),
        "safe": safe,
        "missing": missing,
        "missing_bytes": missing_bytes,
        "damaged": damaged,
        "missing_examples": examples,
    }
