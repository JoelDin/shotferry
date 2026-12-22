import os

import pytest

from shotferry import library
from shotferry.models import MediaFile


def media(folder, name, size=3):
    return MediaFile(folder, name, size, 0)


@pytest.mark.parametrize("name", ["..", ".", "", "a/b", "..\\x", "CON", "nul.jpg", "a:b", "x. ", "é" * 300 + ".jpg"])
def test_safe_name(name):
    safe = library.safe_name(name)
    assert safe not in ("", ".", "..") and not set(safe) & set('/\\:*?"<>|')
    assert safe.split(".")[0].upper() not in ("CON", "NUL") and not safe.endswith((".", " "))
    assert len(safe.encode()) <= 180


def test_own_files_cannot_be_named_by_a_phone():
    assert library.safe_name(".shotferry-index.tsv").startswith("_")


def test_legacy_index_three_key_forms(tmp_path):
    (tmp_path / library.LEGACY_INDEX_NAME).write_text(
        "U1::100APPLE/a.jpg\t3\t2024/a.jpg\n"
        "101APPLE/b.jpg\t3\t2024/b.jpg\n"
        "android-S1::DCIM_Camera/c.jpg\t3\t2024/c.jpg\n",
        encoding="utf-8",
    )
    index = library.Index(tmp_path)
    assert index.lookup("iphone:U1", media("DCIM/100APPLE", "a.jpg"))[1] == "2024/a.jpg"
    assert index.lookup("iphone:OTHER", media("DCIM/101APPLE", "b.jpg"))[1] == "2024/b.jpg"
    assert index.lookup("iphone:OTHER", media("DCIM/101APPLE", "b.jpg", 4)) is None
    assert index.lookup("adb:S1", media("DCIM/Camera", "c.jpg"))[1] == "2024/c.jpg"
    assert index.lookup("mtp:s1", media("DCIM/Camera", "c.jpg"))[1] == "2024/c.jpg"


def test_torn_line(tmp_path):
    path = tmp_path / library.INDEX_NAME
    path.write_bytes(b"d::a\t1\ta\nd::b\t2\tpart-of-a-na")
    index = library.Index(tmp_path)
    assert set(index.own) == {"d::a"}
    index.append("d::c", 3, "c")
    index.close()
    assert set(library.Index(tmp_path).own) == {"d::a", "d::c"}


def test_mkdir_and_browse(tmp_path):
    for bad in ("..", "a/b", "a\\b", "", "CON"):
        with pytest.raises(ValueError):
            library.mkdir(str(tmp_path), bad)
    assert os.path.isdir(library.mkdir(str(tmp_path), "Photos"))
    assert [f["name"] for f in library.browse(str(tmp_path))["folders"]].count("Photos") == 1
    info = library.destination_info(str(tmp_path / "new"))
    assert not info["exists"] and info["writable"] and info["empty"] and info["free"] > 0
