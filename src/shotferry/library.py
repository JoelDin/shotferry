"""The destination folder: index of what was copied, naming, drives and folder browsing."""

from __future__ import annotations

import os
import re
import shutil
import string
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from .models import MEDIA_EXTENSIONS, MediaFile

INDEX_NAME = ".shotferry-index.tsv"
LEGACY_INDEX_NAME = ".indice-iphone.tsv"
TMP_DIR = ".shotferry-tmp"
UNDATED = "undated"
LAYOUTS = ("month", "day", "year", "flat", "original")

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])\s*(\..*)?", re.IGNORECASE)
_MAX_NAME_BYTES = 180  # leaves room for the date prefix and a collision suffix within 255


# ---------------------------------------------------------------- names


def safe_name(name: str) -> str:
    """One path component that is valid on every system and cannot leave its folder."""
    name = name.encode("utf-8", "replace").decode("utf-8")
    name = _FORBIDDEN.sub("_", name).rstrip(". ")
    if not name:
        return "_"
    lowered = name.casefold()
    if _RESERVED.fullmatch(name) or lowered.startswith(".shotferry") or lowered == LEGACY_INDEX_NAME:
        name = "_" + name
    if len(name.encode()) > _MAX_NAME_BYTES:
        stem, extension = os.path.splitext(name)
        extension = extension if len(extension.encode()) <= 16 else ""
        room = _MAX_NAME_BYTES - len(extension.encode())
        name = stem.encode()[:room].decode("utf-8", "ignore").rstrip(". ") + extension
    return name


def safe_folder(folder: str) -> list[str]:
    return [safe_name(part) for part in folder.replace("\\", "/").split("/") if part not in ("", ".")]


def fold(name: str) -> str:
    """How case-insensitive file systems (NTFS, exFAT, APFS) compare names."""
    return unicodedata.normalize("NFC", name).casefold()


def group_stem(name: str) -> str:
    """IMG_1234.HEIC, .MOV, .AAE and IMG_O1234.AAE belong together."""
    stem, extension = os.path.splitext(name)
    if extension.lower() == ".aae" and stem.upper().startswith("IMG_O"):
        stem = stem[:4] + stem[5:]
    return stem


def resolve_relative(destination: Path, relative: str) -> Path | None:
    """An index path inside the destination, or None if it points outside."""
    parts = relative.split("/")
    if not relative or os.path.isabs(relative) or ".." in parts or (parts[0].endswith(":")):
        return None
    return destination.joinpath(*parts)


# ---------------------------------------------------------------- index


def _clean_key(key: str) -> str:
    return re.sub(r"[\t\r\n\x00]", "_", key).encode("utf-8", "replace").decode("utf-8")


def _canonical(key: str) -> str:
    """One Android phone is `adb:<serial>`, `mtp:<serial>` or, in the old scripts, `android-<serial>`."""
    device, separator, path = key.partition("::")
    match = re.fullmatch(r"(?:adb:|mtp:|android-)(.*)", device)
    if not separator or not match:
        return key
    serial = re.sub(r"[^\w-]", "_", match[1].lower())
    return f"android:{serial}::{path}"


def index_key(device_id: str, file: MediaFile) -> str:
    return _clean_key(f"{device_id}::{file.path}")


def _read_index(path: Path, require_newline: bool) -> dict[str, tuple[int, str]]:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return {}
    lines = data.split(b"\n")
    if require_newline:
        lines.pop()  # empty, or a line torn by a power cut
    entries = {}
    for line in lines:
        fields = line.decode("utf-8", "replace").rstrip("\r").split("\t")
        if len(fields) == 3 and "\x00" not in line.decode("utf-8", "replace") and fields[1].isdigit():
            entries[_canonical(fields[0])] = (int(fields[1]), fields[2])
    return entries


class Index:
    def __init__(self, destination: str | os.PathLike):
        self.destination = Path(destination)
        self.own = _read_index(self.destination / INDEX_NAME, True)
        self.legacy = _read_index(self.destination / LEGACY_INDEX_NAME, False)
        self._file = None
        self._unsynced = 0

    def lookup(self, device_id: str, file: MediaFile) -> tuple[int, str] | None:
        """(size, relative path) recorded for this device file, or None."""
        key = _canonical(index_key(device_id, file))
        if key in self.own:
            return self.own[key]
        kind, _, serial = device_id.partition(":")
        if kind == "iphone":
            folder = file.folder.removeprefix("DCIM/")
            plain = _clean_key(f"{folder}/{file.name}")
            if found := self.legacy.get(f"{serial}::{plain}"):
                return found
            found = self.legacy.get(plain)
            return found if found and found[0] == file.size else None
        if kind in ("adb", "mtp"):
            folder = file.folder.replace("/", "_")
            return self.legacy.get(_canonical(_clean_key(f"android-{serial}::{folder}/{file.name}")))
        return None

    def paths(self) -> list[str]:
        return [path for entries in (self.own, self.legacy) for _, path in entries.values()]

    def append(self, key: str, size: int, relative: str) -> None:
        if self._file is None:
            self._file = open(self.destination / INDEX_NAME, "a+b")  # noqa: SIM115
            if self._file.seek(0, os.SEEK_END):
                self._file.seek(-1, os.SEEK_END)
                if self._file.read(1) != b"\n":
                    self._file.write(b"\x00\n")  # marks the torn line as void
        self._file.write(f"{key}\t{size}\t{relative}\n".encode())
        self._file.flush()
        self.own[_canonical(key)] = (size, relative)
        self._unsynced += 1
        if self._unsynced >= 20:
            self.sync()

    def sync(self) -> None:
        if self._file and self._unsynced:
            os.fsync(self._file.fileno())
            self._unsynced = 0

    def close(self) -> None:
        if self._file:
            try:
                self.sync()
            finally:
                self._file.close()
                self._file = None


# ---------------------------------------------------------------- destination names


def date_folder(date: datetime | None, layout: str) -> str:
    if date is None:
        return UNDATED
    if layout == "month":
        return f"{date:%Y}/{date:%Y-%m}"
    if layout == "day":
        return f"{date:%Y}/{date:%Y-%m-%d}"
    return f"{date:%Y}" if layout == "year" else ""


class Namer:
    """Chooses names that are free in the destination, ignoring case."""

    def __init__(self, destination: str | os.PathLike, index: Index):
        self.destination = Path(destination)
        self._indexed = {fold(path) for path in index.paths()}
        self._listings: dict[str, dict[str, str]] = {}

    def _listing(self, folder: str) -> dict[str, str]:
        if folder not in self._listings:
            try:
                names = os.listdir(self.destination / folder)
            except OSError:
                names = []
            self._listings[folder] = {fold(n): n for n in names}
        return self._listings[folder]

    def existing(self, folder: str, name: str) -> Path | None:
        actual = self._listing(folder).get(fold(name))
        return None if actual is None else self.destination / folder / actual

    def reserve(self, folder: str, name: str) -> None:
        self._listing(folder)[fold(name)] = name
        self._indexed.add(fold(_join(folder, name)))

    def choose(self, files: list[MediaFile], date: datetime | None, layout: str, rename: bool,
               anchor: tuple[str, str] | None = None, same=None) -> list[str]:  # fmt: skip
        """Relative paths for a group of files that must keep sharing a name.

        `anchor` is (file name on the device, relative path) of a sibling copied earlier.
        `same(i, path)` says that the file at `path` already is files[i], left there by an interrupted copy."""
        folders, parts = [], []
        if layout == "original":
            prefix = ""
            folders = ["/".join(safe_folder(f.folder)) for f in files]
        else:
            prefix = f"{date:%Y-%m-%d %H.%M.%S} " if date and rename else ""
            folders = [date_folder(date, layout)] * len(files)
        parts = [os.path.splitext(safe_name(f.name)) for f in files]

        if anchor and layout != "original":
            folder, _, copied = anchor[1].rpartition("/")
            copied_stem = os.path.splitext(copied)[0]
            stem = os.path.splitext(safe_name(anchor[0]))[0]
            if stem in copied_stem:
                before, _, after = copied_stem.rpartition(stem)
                names = [before + s + after + e for s, e in parts]
                if all(self.existing(folder, n) is None for n in names):
                    for n in names:
                        self.reserve(folder, n)
                    return [_join(folder, n) for n in names]

        label = safe_name(files[0].folder.rsplit("/", 1)[-1] or "copy")[:40]
        number = 0
        while True:
            suffix = "" if number == 0 else f" ({label})" if number == 1 else f" ({label}-{number})"
            names = [prefix + stem + suffix + extension for stem, extension in parts]
            targets = [fold(_join(folder, n)) for folder, n in zip(folders, names)]
            if len(set(targets)) == len(targets) and all(
                self._usable(i, folders[i], n, same) for i, n in enumerate(names)
            ):
                break
            number += 1
        for folder, n in zip(folders, names):
            self.reserve(folder, n)
        return [_join(folder, n) for folder, n in zip(folders, names)]

    def _usable(self, i: int, folder: str, name: str, same) -> bool:
        path = self.existing(folder, name)
        if path is not None:
            return bool(same and same(i, path))
        return fold(_join(folder, name)) not in self._indexed


def _join(folder: str, name: str) -> str:
    return f"{folder}/{name}" if folder else name


# ---------------------------------------------------------------- places and folders


def nearest_existing(path: str | os.PathLike) -> Path:
    path = Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def disk_space(path: str | os.PathLike) -> tuple[int, int]:
    """(free, total) of the disk that holds, or would hold, this path."""
    try:
        usage = shutil.disk_usage(nearest_existing(path))
        return usage.free, usage.total
    except OSError:
        return 0, 0


def _user_folders() -> dict[str, Path]:
    home = Path.home()
    folders = {"pictures": home / "Pictures", "desktop": home / "Desktop", "documents": home / "Documents"}
    if sys.platform == "win32":
        import ctypes

        for kind, csidl in (("pictures", 39), ("desktop", 16), ("documents", 5)):  # follows OneDrive
            buffer = ctypes.create_unicode_buffer(1024)
            if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer) == 0 and buffer.value:
                folders[kind] = Path(buffer.value)
    elif sys.platform.startswith("linux"):
        base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
        try:
            text = (base / "user-dirs.dirs").read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        for kind, value in re.findall(r'^XDG_(PICTURES|DESKTOP|DOCUMENTS)_DIR="(.*)"', text, re.MULTILINE):
            path = Path(value.replace("$HOME", str(home)))
            if path != home:
                folders[kind.lower()] = path
    return folders


def _drives() -> list[tuple[Path, str]]:
    if sys.platform == "win32":
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        return [(Path(f"{d}:\\"), f"{d}:") for i, d in enumerate(string.ascii_uppercase) if mask >> i & 1]
    if sys.platform == "darwin":
        roots = [Path("/Volumes")]
    else:
        user = os.environ.get("USER") or Path.home().name
        roots = [Path("/run/media") / user, Path("/media") / user, Path("/media"), Path("/mnt")]
    found = []
    for root in roots:
        try:
            for entry in sorted(root.iterdir()):
                listed = entry.is_dir() and not entry.name.startswith(".") and entry not in roots
                if listed and (root != Path("/media") or os.path.ismount(entry)):
                    found.append((entry, entry.name))
        except OSError:
            pass
    return found


def places() -> list[dict]:
    candidates = [(Path.home(), "home", Path.home().name)]
    candidates += [(path, kind, path.name) for kind, path in _user_folders().items()]
    candidates += [(path, "drive", name) for path, name in _drives()]
    result = []
    for path, kind, name in candidates:
        try:
            if not path.is_dir():
                continue
            usage = shutil.disk_usage(path)
        except OSError:  # empty card readers and the like
            continue
        result.append({"path": str(path), "name": name, "kind": kind, "free": usage.free, "total": usage.total})
    return result


def browse(path: str) -> dict:
    """Raises OSError if the folder cannot be listed."""
    folder = Path(os.path.abspath(os.path.expanduser(path) if path else Path.home()))
    folders = []
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if not entry.name.startswith((".", "$")) and entry.is_dir():
                    folders.append({"name": entry.name, "path": entry.path})
            except OSError:
                pass
    folders.sort(key=lambda f: f["name"].casefold())
    free, total = disk_space(folder)
    return {
        "path": str(folder),
        "parent": None if folder.parent == folder else str(folder.parent),
        "folders": folders,
        "free": free,
        "total": total,
        "writable": os.access(folder, os.W_OK),
    }


def mkdir(parent: str, name: str) -> str:
    """Raises ValueError for a bad name, OSError if it cannot be created."""
    name = name.strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or safe_name(name) != name:
        raise ValueError("invalid folder name")
    if not os.path.isabs(parent) or not os.path.isdir(parent):
        raise ValueError("invalid parent folder")
    path = os.path.join(parent, name)
    os.mkdir(path)
    return path


def destination_info(path: str, time_limit: float = 5.0) -> dict:
    folder = Path(path)
    exists = folder.is_dir()
    files = size = 0
    empty = True
    if exists:
        deadline = time.monotonic() + time_limit  # a whole disk must not hang the interface
        for root, dirs, names in os.walk(folder):
            empty = empty and not dirs and not names
            dirs[:] = [d for d in dirs if not d.startswith((".", "$"))]
            for name in names:
                if not name.startswith(".") and os.path.splitext(name)[1].lower() in MEDIA_EXTENSIONS:
                    try:
                        size += os.stat(os.path.join(root, name)).st_size
                        files += 1
                    except OSError:
                        pass
            if time.monotonic() > deadline:
                break
    free, total = disk_space(folder)
    base = nearest_existing(folder)
    return {
        "path": str(folder),
        "exists": exists,
        "writable": base.is_dir() and os.access(base, os.W_OK),
        "empty": empty,
        "managed": any((folder / n).is_file() for n in (INDEX_NAME, LEGACY_INDEX_NAME)),
        "files": files,
        "bytes": size,
        "free": free,
        "total": total,
    }
