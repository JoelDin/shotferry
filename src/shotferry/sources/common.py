"""Helpers shared by the sources."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterator

from ..models import MEDIA_EXTENSIONS, MediaFile, SourceError

CHUNK = 4 * 1024 * 1024
ANDROID_ROOTS = (
    "DCIM",
    "Pictures",
    "Movies",
    "Download",
    "Android/media/com.whatsapp/WhatsApp/Media",
    "WhatsApp/Media",
)
OWN_TEMP = ".shotferry-tmp"

_WHATSAPP_NAME = re.compile(r"(IMG|VID)-\d{8}-WA\d+", re.IGNORECASE)
_APPLE_FOLDER = re.compile(r"(^|/)DCIM/\d{3}APPLE$", re.IGNORECASE)


def categorize(folder: str, name: str) -> str:
    low_folder, low_name = folder.lower(), name.lower()
    if "whatsapp" in low_folder or _WHATSAPP_NAME.match(name):
        return "whatsapp"
    if (
        "screenshot" in low_folder
        or "screen recording" in low_folder
        or low_name.startswith(("screenshot", "screen_recording", "screenrecord", "captura"))
        or (low_name.endswith(".png") and _APPLE_FOLDER.search(folder))
    ):
        return "screenshots"
    if "dcim" in low_folder.split("/"):
        return "camera"
    return "other"


def is_media(name: str) -> bool:
    return not name.startswith(".") and os.path.splitext(name)[1].lower() in MEDIA_EXTENSIONS


def make_file(folder: str, name: str, size: int, mtime: float, ref=None) -> MediaFile:
    return MediaFile(folder, name, size, mtime, categorize(folder, name), ref)


def clean_serial(serial: str) -> str:
    return re.sub(r"[^\w-]+", "_", serial.lower()).strip("_")


def primary_first(storages: list, name: Callable) -> list:
    """The internal storage goes first: only the others get their name as a folder prefix."""
    internal = re.compile(r"intern|phone|tel[eé]fono", re.IGNORECASE)
    return sorted(storages, key=lambda s: (not internal.search(name(s)), name(s).lower()))


def walk(
    base: str,
    relative: str,
    found: list[MediaFile],
    progress: Callable[[int], None],
    cancelled: Callable[[], bool],
) -> None:
    """Appends the media under `base` to `found`. Symlinks and hidden entries are skipped."""
    stack = [(base, relative)]
    while stack and not cancelled():
        path, folder = stack.pop()
        try:
            with os.scandir(path) as entries:
                listing = sorted(entries, key=lambda e: e.name)
        except OSError:
            continue
        for entry in listing:
            if entry.name.startswith(".") or entry.name == OWN_TEMP:
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    stack.append((entry.path, f"{folder}/{entry.name}" if folder else entry.name))
                elif entry.is_file(follow_symlinks=False) and is_media(entry.name):
                    st = entry.stat(follow_symlinks=False)
                    found.append(make_file(folder, entry.name, st.st_size, st.st_mtime, entry.path))
            except OSError:
                continue
        progress(len(found))


def read_path(path: str) -> Iterator[bytes]:
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            yield chunk


def require(found: bool, code: str = "disconnected", detail: str = "") -> None:
    if not found:
        raise SourceError(code, detail)
