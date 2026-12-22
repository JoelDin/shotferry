"""Types shared by the sources, the import engine and the server."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

IMAGE_EXTENSIONS = frozenset(
    [
        ".heic",
        ".heif",
        ".jpg",
        ".jpeg",
        ".png",
        ".avif",
        ".dng",
        ".gif",
        ".webp",
        ".tif",
        ".tiff",
        ".cr2",
        ".cr3",
        ".nef",
        ".arw",
        ".raf",
        ".orf",
        ".rw2",
    ]
)
VIDEO_EXTENSIONS = frozenset([".mov", ".mp4", ".m4v", ".3gp", ".mkv", ".webm", ".avi", ".mts"])
SIDECAR_EXTENSIONS = frozenset({".aae"})
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS | SIDECAR_EXTENSIONS

CATEGORIES = ("camera", "screenshots", "whatsapp", "other")


class SourceError(Exception):
    """A problem the user can solve. `code` is translated by the interface."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Device:
    id: str
    kind: str  # "iphone" | "android" | "card" | "folder" | "demo"
    name: str
    detail: str = ""  # "iOS 26.1", "Android · MTP", a path...
    status: str = "ready"  # "ready" | "locked" | "untrusted" | "unauthorized" | "no_access"
    connection: str = ""  # "usb" | "mtp" | "adb" | "disk"
    capacity: int | None = None
    free: int | None = None


@dataclass(frozen=True)
class MediaFile:
    folder: str  # path inside the device with "/" separators: "DCIM/100APPLE"
    name: str
    size: int
    mtime: float
    category: str = "camera"
    ref: Any = field(default=None, compare=False, repr=False)  # private to the source

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}" if self.folder else self.name


class Source(Protocol):
    """An open connection to one device. Read-only by design: there is no way to write or delete.

    Methods are synchronous and may be called from any thread."""

    device: Device
    parallel: int = 1  # how many read() may run at once

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]: ...

    def read(self, file: MediaFile) -> Iterator[bytes]:
        """The bytes of the file, in chunks. Raises OSError if the device goes away."""

    def close(self) -> None: ...
