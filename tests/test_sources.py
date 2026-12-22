import io
import os
import subprocess
import sys
import threading
from datetime import datetime
from typing import ClassVar

import pytest
from PIL import Image

from shotferry import sources
from shotferry.models import Device, MediaFile, SourceError
from shotferry.sources import adb, common, folder, gvfs, iphone, winmtp


def never():
    return False


def nothing(_count):
    pass


@pytest.mark.parametrize(
    "path,name,expected",
    [
        ("DCIM/100APPLE", "IMG_1.HEIC", "camera"),
        ("DCIM/100APPLE", "IMG_1.PNG", "screenshots"),
        ("Pictures/Screenshots", "a.jpg", "screenshots"),
        ("WhatsApp/Media/WhatsApp Images", "a.jpg", "whatsapp"),
        ("Download", "IMG-20250301-WA0001.jpg", "whatsapp"),
        ("Download", "a.jpg", "other"),
        ("1234-ABCD/DCIM/Camera", "a.jpg", "camera"),
    ],
)
def test_categorize(path, name, expected):
    assert common.categorize(path, name) == expected


def test_detectors_are_isolated(monkeypatch):
    release = threading.Event()

    def detect(name):
        if name == "boom":
            raise RuntimeError
        if name == "hang":
            release.wait(5)
        return [Device("adb:ABC", "android", "a"), Device("mtp:abc", "android", "a")], ["x"]

    monkeypatch.setattr(sources, "_detector_names", lambda: ["boom", "hang", "ok"])
    monkeypatch.setattr(sources, "_detect", detect)
    monkeypatch.setattr(sources, "DETECT_TIMEOUT", 0.2)
    devices, hints = sources.list_devices()
    release.set()
    assert [d.id for d in devices] == ["adb:ABC"]
    assert hints == ["x"]


def test_dedupe_keeps_usable_mtp():
    found = sources._dedupe(
        [Device("adb:A1", "android", "a", status="unauthorized"), Device("mtp:a1", "android", "a")]
    )
    assert [d.id for d in found] == ["mtp:a1"]


@pytest.mark.parametrize("device_id", ["nope", "zzz:1", "folder:", "folder:relative", "demo:nope"])
def test_open_unknown(device_id):
    with pytest.raises(SourceError) as error:
        sources.open_source(device_id)
    assert error.value.code == "not_found"


def test_folder_source(tmp_path):
    (tmp_path / "DCIM" / ".hidden").mkdir(parents=True)
    (tmp_path / ".shotferry-tmp").mkdir()
    for name in ("DCIM/ñ foto's.JPG", "DCIM/.hidden/a.jpg", ".shotferry-tmp/b.jpg", "DCIM/n.txt"):
        (tmp_path / name).write_bytes(b"abc")
    if hasattr(os, "symlink") and sys.platform != "win32":
        os.symlink(tmp_path / "DCIM", tmp_path / "link")
    source = sources.open_source(f"folder:{tmp_path}")
    files = source.scan(nothing, never)
    assert [f.path for f in files] == ["DCIM/ñ foto's.JPG"]
    assert b"".join(source.read(files[0])) == b"abc"


def test_cards(monkeypatch, tmp_path):
    (tmp_path / "CARD" / "DCIM").mkdir(parents=True)
    (tmp_path / "DISK").mkdir()
    monkeypatch.setattr(folder, "volumes", lambda: [(str(tmp_path / n), n) for n in ("CARD", "DISK")])
    cards, _ = folder.detect()
    assert [(c.name, c.kind) for c in cards] == [("CARD", "card")]


def test_demo(monkeypatch):
    monkeypatch.setenv("SHOTFERRY_DEMO_SPEED", "0")
    for device_id, low, high in (("demo:iphone", 1100, 1350), ("demo:android", 650, 750)):
        source = sources.open_source(device_id)
        files = source.scan(nothing, never)
        assert low < len(files) < high
        assert len({f.path for f in files}) == len(files)
        sample = {os.path.splitext(f.name)[1].lower(): f for f in files}
        for extension, file in sample.items():
            data = b"".join(source.read(file))
            assert len(data) == file.size
            if extension in (".jpg", ".png"):
                Image.open(io.BytesIO(data)).load()
            elif extension in (".mp4", ".mov"):
                assert data[4:8] == b"ftyp" and b"mvhd" in data[:200]
    photo = next(f for f in files if f.name[0] == "2" and f.name.endswith(".jpg"))
    image = Image.open(io.BytesIO(b"".join(source.read(photo))))
    taken = image.getexif().get_ifd(0x8769)[0x9003]
    assert datetime.strptime(taken, "%Y:%m:%d %H:%M:%S").timestamp() == photo.mtime


# iPhone


class FakeAfc:
    tree: ClassVar = {"/DCIM": ["100APPLE", ".x"], "/DCIM/100APPLE": ["IMG_1.HEIC", "IMG_1.MOV", "note.txt"]}

    def __init__(self):
        self.closed = []

    async def listdir(self, path):
        return self.tree[path]

    async def stat(self, path):
        kind = "S_IFDIR" if path in self.tree else "S_IFREG"
        return {"st_ifmt": kind, "st_size": 5, "st_mtime": datetime(2025, 1, 1)}

    async def fopen(self, path):
        self.data = b"hello"
        return 7

    async def fread(self, handle, size):
        chunk, self.data = self.data[:2], self.data[2:]
        return chunk

    async def fclose(self, handle):
        self.closed.append(handle)


def test_iphone_scan_and_read():
    afc = FakeAfc()
    source = iphone.IPhoneSource(Device("iphone:x", "iphone", "p"), None, afc)
    files = source.scan(nothing, never)
    assert [f.path for f in files] == [f"DCIM/100APPLE/{n}" for n in ("IMG_1.HEIC", "IMG_1.MOV", "note.txt")]
    assert b"".join(source.read(files[0])) == b"hello"
    partial = source.read(files[0])
    next(partial)
    partial.close()
    assert afc.closed == [7, 7]
    with pytest.raises(OSError):
        list(source.read(MediaFile("DCIM", "a.jpg", 99, 0)))


def test_udid():
    assert iphone.udid_normal("000081400123456789abcdef") == "00008140-0123456789ABCDEF"


# adb


def test_adb_parsing():
    output = (
        "List of devices attached\n"
        "ABC123  device usb:1-1 product:x model:SM_S921B transport_id:1\n"
        "XYZ     unauthorized usb:1-2\n"
        "OFF     offline\n"
    )
    assert adb.parse_devices(output) == [("ABC123", "ready", "SM S921B"), ("XYZ", "unauthorized", "Android")]
    df = "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 1000 400 600 40% /storage/emulated\n"
    assert adb.parse_df(df) == (1024000, 614400)


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell")
@pytest.mark.parametrize("name", ["a'; echo pwned; '.jpg", '$(id) `id` "x".jpg', "ñ 日本.jpg"])
def test_adb_quoting(name):
    out = subprocess.run(
        ["sh", "-c", f"printf %s {adb.quote(name)}"], check=False, capture_output=True, text=True
    )
    assert out.stdout == name


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs GNU or toybox stat")
def test_adb_scan_and_read_with_local_shell(monkeypatch, tmp_path):
    """The real device script, run by the local shell on a temporary tree."""
    camera = tmp_path / "DCIM" / "Camera"
    camera.mkdir(parents=True)
    (tmp_path / "DCIM" / ".thumbnails").mkdir()
    (tmp_path / "DCIM" / ".thumbnails" / "t.jpg").write_bytes(b"1")
    (camera / "it's here.jpg").write_bytes(b"photo")
    (camera / "bad\nname.jpg").write_bytes(b"1")
    monkeypatch.setattr(adb, "INTERNAL", str(tmp_path))
    source = adb.AdbSource("adb", Device("adb:S", "android", "a"))
    monkeypatch.setattr(source, "_command", lambda script: ["sh", "-c", script])
    monkeypatch.setattr(source, "_volumes", list)
    files = source.scan(nothing, never)
    assert [(f.folder, f.name, f.size) for f in files] == [("DCIM/Camera", "it's here.jpg", 5)]
    assert b"".join(source.read(files[0])) == b"photo"
    with pytest.raises(OSError):
        list(source.read(MediaFile("DCIM", "gone.jpg", 5, 0, ref=str(camera / "gone.jpg"))))
    monkeypatch.setattr(source, "_command", lambda script: ["sh", "-c", "exit 1"])
    with pytest.raises(SourceError):
        source.scan(nothing, never)


# gvfs

GIO = """\
Drive(0): disk
  Type: GProxyDrive (GProxyVolumeMonitorUDisks2)
Volume(0): Galaxy S24
  Type: GProxyVolume (GProxyVolumeMonitorMTP)
  activation_root=mtp://SAMSUNG_Android_R5ABC123/
  Mount(0): Galaxy S24 -> mtp://SAMSUNG_Android_R5ABC123/
"""


def test_gvfs(monkeypatch, tmp_path):
    assert gvfs.parse_mounts(GIO) == [("r5abc123", "Galaxy S24", "mtp://SAMSUNG_Android_R5ABC123/")]
    for path in ("Internal storage/DCIM/Camera/a.jpg", "Card/DCIM/b.jpg", "Internal storage/Other/c.jpg"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(b"x")
    files = gvfs.GvfsSource(Device("mtp:s", "android", "a"), tmp_path).scan(nothing, never)
    assert sorted(f.path for f in files) == ["Card/DCIM/b.jpg", "DCIM/Camera/a.jpg"]


# Windows MTP


class Item:
    def __init__(self, name, children=None, data=b"", path=""):
        self.Name, self.data, self.Path = name, data, path
        self.IsFolder = children is not None
        self.IsFileSystem = False
        self.Size = len(data)
        self.GetFolder = Folder(children or [])

    def ExtendedProperty(self, key):
        return {"System.FileName": self.Name, "System.Size": self.Size}[key]


class Folder:
    def __init__(self, items):
        self.items = items

    def Items(self):
        return self.items


def test_winmtp(monkeypatch):
    camera = Item("Camera", [Item("a.jpg", data=b"jpeg!"), Item("x.txt", data=b"1")])
    storage = Item("Phone", [Item("DCIM", [camera])])
    phone = Item("Pixel", [storage], path=r"::{x}\\?\usb#vid_18d1&pid_4ee1#ABC123#{y}")

    class Shell:
        def NameSpace(self, where):
            if where == winmtp.THIS_PC:
                return Folder([phone])

            class Target:
                def CopyHere(self, item, flags):
                    with open(os.path.join(where, item.Name), "wb") as f:
                        f.write(item.data)

            return Target()

    monkeypatch.setattr(winmtp, "_initialize", lambda: None)
    monkeypatch.setattr(winmtp, "_shell", Shell)
    assert [d.id for d in winmtp.detect()[0]] == ["mtp:abc123"]
    source = winmtp.open_device("mtp:abc123")
    files = source.scan(nothing, never)
    assert [f.path for f in files] == ["DCIM/Camera/a.jpg"]
    assert b"".join(source.read(files[0])) == b"jpeg!"
    source.close()


def test_iphone_with_a_broken_close_is_listed_once(monkeypatch):
    class Lockdown:
        paired = True

        def __init__(self):
            self.all_values = {"DeviceName": "Phone", "ProductVersion": "27.2.1"}

        async def get_value(self, **_):
            raise AssertionError("iOS 27 never answers disk queries, and the connection breaks")

        async def close(self):
            raise OSError("broken")

    class Afc:
        def __init__(self, lockdown):
            pass

        async def __aenter__(self):
            return self

        async def get_device_info(self):
            return {"FSTotalBytes": "1000", "FSFreeBytes": "400"}

        async def aclose(self):
            pass

    class Usb:
        serial, is_usb = "00000000-0000000000000001", True

    async def list_usb():
        return [Usb()]

    async def connect(**_):
        return Lockdown()

    monkeypatch.setattr(iphone, "_api", lambda: (list_usb, connect, Afc))
    devices, _ = iphone.detect()
    assert [(d.name, d.status, d.capacity, d.free) for d in devices] == [("Phone", "ready", 1000, 400)]
