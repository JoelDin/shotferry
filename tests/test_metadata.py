import io
import struct
from datetime import datetime, timezone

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
