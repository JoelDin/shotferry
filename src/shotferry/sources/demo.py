"""Two made-up phones, generated in memory, to try the app (and test it) without hardware."""

from __future__ import annotations

import io
import math
import os
import random
import struct
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from functools import cache

from PIL import Image, ImageDraw

from ..models import Device, MediaFile, SourceError
from .common import make_file

LAST_DAY = datetime(2026, 12, 20, 21, 0)
SPAN_DAYS = 3 * 365
POOL = 40
_PLACEHOLDER = "0000:00:00 00:00:00"
_MB = 1_000_000

DEVICES = {
    "demo:iphone": Device(
        "demo:iphone", "demo", "Lucía's iPhone", "iOS 26.1", "ready", "usb", 128 * 10**9, 41 * 10**9
    ),
    "demo:android": Device(
        "demo:android", "demo", "Galaxy S24", "Android 16", "ready", "usb", 256 * 10**9, 98 * 10**9
    ),
}

# (sky top, sky bottom, sun, far hills, near ground)
_PALETTES = [
    ((64, 120, 200), (190, 224, 245), (255, 246, 200), (96, 140, 120), (52, 110, 70)),
    ((70, 40, 110), (255, 150, 90), (255, 214, 120), (130, 70, 110), (60, 35, 70)),
    ((30, 90, 160), (150, 215, 235), (255, 255, 230), (40, 120, 160), (225, 200, 150)),
    ((240, 120, 100), (255, 215, 160), (255, 250, 225), (170, 100, 90), (95, 60, 60)),
    ((8, 14, 40), (50, 55, 100), (235, 235, 215), (26, 30, 58), (12, 14, 30)),
    ((120, 160, 190), (230, 235, 235), (255, 255, 255), (130, 150, 170), (235, 240, 245)),
    ((0, 110, 130), (180, 235, 200), (255, 240, 170), (20, 130, 100), (10, 80, 65)),
    ((200, 90, 140), (255, 200, 190), (255, 235, 200), (140, 80, 140), (80, 50, 100)),
]


@cache
def _picture(index: int) -> bytes:
    """A small landscape JPEG: sea, hills or a city at night."""
    rng = random.Random(f"picture-{index}")
    width, height = (600, 800) if index % 7 == 3 else (800, 600)
    palette = index % len(_PALETTES)
    top, bottom, sun, far, near = _PALETTES[palette]
    ramp = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / height
        ramp.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    image = ramp.resize((width, height))
    draw = ImageDraw.Draw(image)
    if palette == 4:
        for _ in range(130):
            x, y = rng.randrange(width), rng.randrange(height // 2)
            draw.point((x, y), fill=(235, 235, 255))
    x, y, r = rng.randrange(80, width - 80), rng.randrange(70, height // 2), rng.randrange(30, 65)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=sun)
    horizon = int(height * rng.uniform(0.55, 0.68))
    if palette == 4:
        left = 0
        while left < width:
            w, h = rng.randrange(45, 100), rng.randrange(90, height // 2)
            draw.rectangle((left, height - 100 - h, left + w, height), fill=far)
            for wx in range(left + 8, left + w - 8, 16):
                for wy in range(height - 90 - h, height - 110, 22):
                    if rng.random() < 0.4:
                        draw.rectangle((wx, wy, wx + 6, wy + 9), fill=(255, 205, 100))
            left += w + 3
        draw.rectangle((0, height - 100, width, height), fill=near)
    elif palette == 2:
        draw.rectangle((0, horizon, width, height), fill=far)
        for _ in range(90):
            sx, sy = rng.randrange(width), rng.randrange(horizon + 4, height)
            draw.line((sx, sy, sx + rng.randrange(8, 45), sy), fill=(130, 195, 215), width=2)
        draw.polygon([(0, height), (0, height - 90), (width, height - 25), (width, height)], fill=near)
    else:
        for colour, base, amplitude in ((far, horizon, 70), (near, horizon + 90, 45)):
            phase, waves = rng.uniform(0, 6.3), rng.uniform(1.2, 3.0)
            points = [
                (px, base + amplitude * math.sin(phase + waves * 6.3 * px / width))
                for px in range(0, width + 20, 20)
            ]
            draw.polygon([*points, (width, height), (0, height)], fill=colour)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=82)
    return out.getvalue()


@cache
def _screenshot(index: int) -> bytes:
    """A made-up app screen."""
    rng = random.Random(f"screen-{index}")
    dark = index % 2
    image = Image.new("RGB", (540, 1170), (24, 26, 32) if dark else (246, 247, 250))
    draw = ImageDraw.Draw(image)
    accent = rng.choice([(0, 122, 255), (52, 168, 83), (234, 88, 60), (140, 80, 220)])
    draw.rectangle((0, 0, 540, 120), fill=accent)
    y = 150
    while y < 1070:
        h = rng.randrange(70, 190)
        draw.rounded_rectangle((28, y, 512, y + h), 18, fill=(44, 47, 56) if dark else (255, 255, 255))
        draw.ellipse((48, y + 18, 88, y + 58), fill=accent)
        for line in range(2):
            top = y + 22 + 22 * line
            draw.rounded_rectangle(
                (108, top, 108 + rng.randrange(150, 370), top + 10), 5, fill=(140, 144, 154)
            )
        y += h + 20
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@cache
def _exif_template() -> bytes:
    exif = Image.Exif()
    exif[0x0132] = _PLACEHOLDER
    exif.get_ifd(0x8769)[0x9003] = _PLACEHOLDER
    data = exif.tobytes()
    return b"\xff\xe1" + struct.pack(">H", len(data) + 2) + data


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload) + 8) + kind + payload


def _video_head(taken: datetime, brand: bytes, size: int) -> bytes:
    seconds = int(taken.timestamp()) + 2_082_844_800  # MP4 counts from 1904, in UTC
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    mvhd = struct.pack(">IIIII", 0, seconds, seconds, 1000, 3000)
    mvhd += struct.pack(">IH10x", 0x10000, 0x100) + matrix + struct.pack(">24xI", 1)
    head = _box(b"ftyp", brand + b"\0\0\2\0" + brand) + _box(b"moov", _box(b"mvhd", mvhd))
    return head + struct.pack(">I", size - len(head)) + b"mdat"


_AAE = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0">\n<dict>\n'
    b"\t<key>adjustmentFormatIdentifier</key>\n\t<string>com.apple.photo</string>\n</dict>\n</plist>\n"
)


def _content(spec: tuple) -> bytes:
    """Everything before the zero padding."""
    kind, pool, taken, size = spec
    if kind == "photo":
        exif = _exif_template().replace(_PLACEHOLDER.encode(), taken.strftime("%Y:%m:%d %H:%M:%S").encode())
        body = _picture(pool)
        return body[:2] + exif + body[2:]
    if kind == "plain":
        return _picture(pool)
    if kind == "screenshot":
        return _screenshot(pool % 8)
    if kind == "aae":
        return _AAE
    return _video_head(taken, b"qt  " if kind == "mov" else b"isom", size)


def _entry(rng: random.Random, folder: str, name: str, kind: str, taken: datetime) -> MediaFile:
    pool = rng.randrange(POOL)
    if kind in ("mov", "mp4"):
        size = rng.randrange(_MB // 2, 2 * _MB)
    elif kind == "aae":
        size = len(_AAE)
    else:
        size = int(rng.triangular(0.1 * _MB, 0.6 * _MB, 0.2 * _MB))
        size = max(size, len(_content((kind, pool, taken, 0))))
    return make_file(folder, name, size, taken.timestamp(), (kind, pool, taken, size))


def _moments(rng: random.Random, count: int) -> list[datetime]:
    """Dates in bursts, as people take pictures: trips and parties among quiet days."""
    result: list[datetime] = []
    while len(result) < count:
        start = LAST_DAY - timedelta(days=rng.randrange(SPAN_DAYS), seconds=rng.randrange(12 * 3600))
        for _ in range(int(rng.paretovariate(1.1))):
            start -= timedelta(seconds=rng.randrange(5, 900))
            result.append(start.replace(microsecond=0))
    return sorted(result[:count])


def _iphone_files() -> list[MediaFile]:
    rng = random.Random("iphone")
    files: list[MediaFile] = []
    for number, taken in enumerate(_moments(rng, 820), 1):
        folder = "DCIM/100APPLE" if number <= 500 else "DCIM/101APPLE"
        stem = f"IMG_{number + 1200:04d}"

        def add(name: str, kind: str, folder: str = folder, taken: datetime = taken) -> None:
            files.append(_entry(rng, folder, name, kind, taken))

        roll = rng.random()
        if roll < 0.08:
            add(f"{stem}.PNG", "screenshot")
        elif roll < 0.13:
            add(f"{stem}.MOV", "mov")
        else:
            add(f"{stem}.JPG", "photo")
            if roll > 0.62:
                add(f"{stem}.MOV", "mov")
            if roll > 0.96:
                add(f"{stem}.AAE", "aae")
    return files


def _android_files() -> list[MediaFile]:
    rng = random.Random("android")
    media = "Android/media/com.whatsapp/WhatsApp/Media"
    files = []
    for number, taken in enumerate(_moments(rng, 700), 1):
        stamp = taken.strftime("%Y%m%d_%H%M%S")
        day = taken.strftime("%Y%m%d")
        roll = rng.random()
        if roll < 0.55:
            folder, name, kind = "DCIM/Camera", f"{stamp}.jpg", "photo"
        elif roll < 0.60:
            folder, name, kind = "DCIM/Camera", f"{stamp}.mp4", "mp4"
        elif roll < 0.70:
            folder, kind = "DCIM/Screenshots", "screenshot"
            name = f"Screenshot_{day}-{taken:%H%M%S}_{rng.choice(['Chrome', 'Maps', 'Instagram'])}.png"
        elif roll < 0.94:
            folder, name, kind = f"{media}/WhatsApp Images", f"IMG-{day}-WA{number:04d}.jpg", "plain"
        elif roll < 0.97:
            folder, name, kind = f"{media}/WhatsApp Video", f"VID-{day}-WA{number:04d}.mp4", "mp4"
        else:
            folder, name, kind = "Download", f"wallpaper_{number:04d}.jpg", "plain"
        files.append(_entry(rng, folder, name, kind, taken))
    # two shots within one second get the same name
    return list({f.path: f for f in files}.values())


@cache
def _files(device_id: str) -> tuple[MediaFile, ...]:
    return tuple(_iphone_files() if device_id == "demo:iphone" else _android_files())


def _speed() -> float:
    """Bytes per second; 0 means unlimited."""
    try:
        return max(0.0, float(os.environ.get("SHOTFERRY_DEMO_SPEED", "60"))) * _MB
    except ValueError:
        return 60.0 * _MB


def detect() -> tuple[list[Device], list[str]]:
    return list(DEVICES.values()), []


def open_device(device_id: str) -> DemoSource:
    if device_id not in DEVICES:
        raise SourceError("not_found", device_id)
    return DemoSource(DEVICES[device_id])


class DemoSource:
    parallel = 4

    def __init__(self, device: Device):
        self.device = device

    def scan(self, progress: Callable[[int], None], cancelled: Callable[[], bool]) -> list[MediaFile]:
        files = list(_files(self.device.id))
        if _speed():
            for step in range(1, 16):
                if cancelled():
                    return files[: len(files) * step // 16]
                time.sleep(0.1)
                progress(len(files) * step // 15)
        else:
            progress(len(files))
        return files

    def read(self, file: MediaFile) -> Iterator[bytes]:
        head = _content(file.ref)
        speed = _speed() / self.parallel
        start = time.monotonic()
        sent = 0
        while sent < file.size:
            end = min(sent + 1024 * 1024, file.size)
            chunk = head[sent:end]
            chunk += bytes(end - sent - len(chunk))
            sent = end
            if speed:
                time.sleep(max(0.0, start + sent / speed - time.monotonic()))
            yield chunk

    def close(self) -> None:
        pass
