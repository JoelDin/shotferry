"""Capture dates and thumbnails."""

from __future__ import annotations

import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS

MIN_YEAR = 1995
QUICKTIME = frozenset({".mov", ".mp4", ".m4v", ".3gp"})
THUMB_SIZE = 320
_EXIF_IFD, _DATE_ORIGINAL, _DATE_DIGITIZED = 0x8769, 36867, 36868
_NAME_PATTERNS = (
    r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?:\d{3})?(?!\d)",  # IMG_20240101_120500
    r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ _-](\d{2})[-.](\d{2})[-.](\d{2})(?!\d)",
    r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)",  # IMG-20250301-WA0001: day only
)


def valid_date(date: datetime | None) -> datetime | None:
    if date is None or not MIN_YEAR <= date.year <= datetime.now().year:
        return None
    return date


def from_timestamp(stamp: float) -> datetime | None:
    try:
        return valid_date(datetime.fromtimestamp(stamp))
    except (OverflowError, OSError, ValueError):
        return None


def name_date(name: str) -> datetime | None:
    for pattern in _NAME_PATTERNS:
        if match := re.search(pattern, name):
            try:
                return valid_date(datetime(*map(int, match.groups())))
            except ValueError:
                return None
    return None


def _register_heif() -> None:
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass


def _exif_date(path: Path) -> datetime | None:
    try:
        from PIL import Image

        _register_heif()
        with Image.open(path) as image:
            exif = image.getexif().get_ifd(_EXIF_IFD)
            text = str(exif.get(_DATE_ORIGINAL) or exif.get(_DATE_DIGITIZED) or "")
        return valid_date(datetime.strptime(text.strip()[:19], "%Y:%m:%d %H:%M:%S"))
    except Exception:  # noqa: BLE001 - damaged files raise all sorts of things
        return None


def _video_date(path: Path) -> datetime | None:
    try:
        with open(path, "rb") as f:
            moov = next(((a, b) for kind, a, b in _boxes(f, 0, os.fstat(f.fileno()).st_size) if kind == b"moov"), None)
            if moov is None:
                return None
            return _place_date(f, *moov) or _header_date(f, *moov)
    except (OSError, struct.error, OverflowError, ValueError, IndexError):
        return None


def _boxes(f, start: int, end: int):
    """(type, start, end) of the contents of each box between two offsets."""
    while start + 8 <= end:
        f.seek(start)
        size, kind = struct.unpack(">I4s", f.read(8))
        header = 8
        if size == 1:
            size, header = struct.unpack(">Q", f.read(8))[0], 16
        elif size == 0:
            size = end - start
        if size < header:
            return
        yield kind, start + header, min(start + size, end)
        start += size


def _place_date(f, start: int, end: int) -> datetime | None:
    """Apple's creation date: the local time of the place where the video was recorded."""
    for kind, a, b in _boxes(f, start, end):
        if kind != b"meta":
            continue
        f.seek(a + 4)
        if f.read(4) != b"hdlr":  # MP4 has four more bytes here than QuickTime
            a += 4
        parts = {k: (x, y) for k, x, y in _boxes(f, a, b)}
        if b"keys" not in parts or b"ilst" not in parts:
            continue
        position, limit = parts[b"keys"]
        position += 8
        names = []
        while position + 8 <= limit:
            f.seek(position)
            size = struct.unpack(">I", f.read(4))[0]
            if size < 8:
                break
            names.append(f.read(min(size, 256) - 4)[4:])
            position += size
        for number, x, y in _boxes(f, *parts[b"ilst"]):
            position = int.from_bytes(number, "big") - 1
            if not 0 <= position < len(names) or names[position] != b"com.apple.quicktime.creationdate":
                continue
            for inner, p, _ in _boxes(f, x, y):
                if inner == b"data":
                    f.seek(p + 8)
                    text = f.read(19).decode("ascii", "replace")
                    return valid_date(datetime.strptime(text, "%Y-%m-%dT%H:%M:%S"))
    return None


def _header_date(f, start: int, end: int) -> datetime | None:
    """UTC in the file, given in the computer's local time."""
    for kind, a, _ in _boxes(f, start, end):
        if kind == b"mvhd":
            f.seek(a)
            version = f.read(4)[0]
            seconds = struct.unpack(">Q" if version == 1 else ">I", f.read(8 if version == 1 else 4))[0]
            if not seconds:
                return None
            utc = datetime(1904, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)
            return valid_date(utc.astimezone().replace(tzinfo=None))
    return None


def embedded_date(path: str | os.PathLike, name: str | None = None) -> datetime | None:
    """The date inside the file. `name` gives the type when `path` is a temporary file."""
    extension = Path(name or path).suffix.lower()
    if extension in QUICKTIME:
        return _video_date(Path(path))
    if extension in IMAGE_EXTENSIONS:
        return _exif_date(Path(path))
    return None


def capture_date(path: str | os.PathLike, mtime: float, name: str | None = None) -> datetime | None:
    name = name or Path(path).name
    return embedded_date(path, name) or name_date(name) or from_timestamp(mtime)


def thumbnail(source: bytes | str | os.PathLike, name: str | None = None) -> bytes | None:
    """A JPEG of at most 320 px, or None. `name` is needed to recognise videos given as bytes."""
    if name is None and not isinstance(source, bytes):
        name = Path(source).name
    if Path(name or "").suffix.lower() in VIDEO_EXTENSIONS:
        return _video_thumbnail(source)
    try:
        from PIL import Image, ImageOps

        _register_heif()
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
            image.draft("RGB", (THUMB_SIZE, THUMB_SIZE))
            image = ImageOps.exif_transpose(image)
            image.thumbnail((THUMB_SIZE, THUMB_SIZE))
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            output = io.BytesIO()
            image.convert("RGB").save(output, "JPEG", quality=80)
            return output.getvalue()
    except Exception:  # noqa: BLE001
        return None


def _video_thumbnail(source: bytes | str | os.PathLike) -> bytes | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    temporary = None
    try:
        if isinstance(source, bytes):
            # ffmpeg cannot read a pipe when the MP4 index is at the end
            with tempfile.NamedTemporaryFile(delete=False) as f:
                temporary = f.name
                f.write(source)
        result = subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
             "-i", os.path.abspath(temporary or source), "-frames:v", "1",
             "-vf", f"scale={THUMB_SIZE}:{THUMB_SIZE}:force_original_aspect_ratio=decrease",
             "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
            check=False, capture_output=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        return result.stdout or None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
