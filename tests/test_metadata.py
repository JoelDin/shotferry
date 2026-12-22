import io
import struct
from datetime import datetime, timezone

import pytest
from PIL import Image

from shotferry import metadata


def jpeg(taken=None, size=(800, 400), orientation=None):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[36867] = taken
    if orientation:
        exif[274] = orientation
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_name_dates():
    assert metadata.name_date("IMG_20240101_120500.jpg") == datetime(2024, 1, 1, 12, 5)
    assert metadata.name_date("Screenshot_2025-02-03-10-20-30.png") == datetime(2025, 2, 3, 10, 20, 30)
    assert metadata.name_date("IMG-20250301-WA0001.jpg") == datetime(2025, 3, 1)
    assert metadata.name_date("IMG_20981231_000000.jpg") is None
    assert metadata.name_date("IMG_1234.HEIC") is None


def test_capture_date_order(tmp_path):
    path = tmp_path / "IMG_20200101_000000.jpg"
    path.write_bytes(jpeg("2023:05:06 07:08:09"))
    assert metadata.capture_date(path, 0) == datetime(2023, 5, 6, 7, 8, 9)
    path.write_bytes(jpeg())
    assert metadata.capture_date(path, 0) == datetime(2020, 1, 1)
    stamp = datetime(2022, 3, 4, 5, 6).timestamp()
    assert metadata.capture_date(tmp_path / "a.jpg", stamp) == datetime(2022, 3, 4, 5, 6)
    assert metadata.capture_date(tmp_path / "a.jpg", 0) is None


def test_video_date(tmp_path):
    utc = datetime(2024, 7, 15, 12, tzinfo=timezone.utc)
    seconds = int((utc - datetime(1904, 1, 1, tzinfo=timezone.utc)).total_seconds())
    mvhd = struct.pack(">I4sII", 16, b"mvhd", 0, seconds)
    path = tmp_path / "x.part"
    path.write_bytes(struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd)
    assert metadata.embedded_date(path, "a.MOV") == utc.astimezone().replace(tzinfo=None)


def test_thumbnail_is_small_and_upright():
    result = Image.open(io.BytesIO(metadata.thumbnail(jpeg(orientation=6))))
    assert result.size == (160, 320)
    assert metadata.thumbnail(b"not an image") is None


@pytest.mark.parametrize("version", [b"", b"\0\0\0\0"], ids=["mov", "mp4"])
def test_video_uses_the_time_of_the_place(tmp_path, version):
    def box(kind, *content):
        data = b"".join(content)
        return struct.pack(">I4s", len(data) + 8, kind) + data

    names = [b"com.apple.quicktime.make", b"com.apple.quicktime.creationdate"]
    keys = box(b"keys", bytes(4), struct.pack(">I", 2), *(box(b"mdta", n) for n in names))
    values = [b"Apple", b"2023-08-09T07:06:05+0900"]
    items = [box(struct.pack(">I", i), box(b"data", bytes(8), v)) for i, v in enumerate(values, 1)]
    meta = box(b"meta", version, box(b"hdlr", bytes(24)), keys, box(b"ilst", *items))
    header = box(b"mvhd", bytes(4), struct.pack(">I", 3_700_000_000), bytes(8))
    video = tmp_path / "v.mov"
    video.write_bytes(box(b"ftyp", b"qt  ") + box(b"mdat", bytes(50)) + box(b"moov", header, meta))
    assert metadata.embedded_date(video) == datetime(2023, 8, 9, 7, 6, 5)
