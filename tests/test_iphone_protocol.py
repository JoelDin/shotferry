"""The real pymobiledevice3 client against a fake iPhone that speaks Apple's file protocol over a socket."""

import hashlib
import random
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from shotferry import importer, library
from shotferry.sources import iphone
from shotferry.sources.common import CHUNK

service_connection = pytest.importorskip("pymobiledevice3.service_connection")
UDID = "00008110-000000000000001E"
STATUS, DATA, READ_DIR, INFO, DEVICE_INFO, OPEN, OPENED, READ, CLOSE = 1, 2, 3, 10, 11, 13, 14, 15, 20
MTIME = 1_721_061_130


def content(path, size):
    return random.Random(path).randbytes(size)


class FakePhone:
    def __init__(self, sizes):
        self.files = {f"/{p}": content(p, n) for p, n in sizes.items()}
        self.folders = {"/DCIM": set()}
        for path in self.files:
            folder, _, name = path.rpartition("/")
            self.folders.setdefault(folder, set()).add(name)
            self.folders["/DCIM"].add(folder.rpartition("/")[2])
        self.unreadable, self.forbidden = set(), []
        self.unplug_after = None
        self.reads = self.most_open = 0
        self.handles, self.lock = {}, threading.Lock()
        self.connected = True

    def connect(self):
        ours, theirs = socket.socketpair()
        threading.Thread(target=self.serve, args=(ours,), daemon=True).start()
        return theirs

    def serve(self, sock):
        writing = threading.Lock()
        stream = sock.makefile("rb")
        try:
            while header := stream.read(40):
                magic, length, _, number, operation = struct.unpack("<8sQQQQ", header)
                assert magic == b"CFA6LPAA"
                body = stream.read(length - 40)
                threading.Thread(target=self.answer, args=(sock, writing, number, operation, body), daemon=True).start()
        except (OSError, struct.error):
            pass

    def answer(self, sock, writing, number, operation, body):
        time.sleep(random.random() / 300)  # answers come back in any order
        reply, data = self.handle(operation, body)
        if not self.connected:
            sock.close() if sock.fileno() < 0 else sock.shutdown(socket.SHUT_RDWR)
            return
        try:
            with writing:
                sock.sendall(struct.pack("<8sQQQQ", b"CFA6LPAA", 40 + len(data), 40, number, reply) + data)
        except OSError:
            pass

    def handle(self, operation, body):
        def strings(*values):
            return DATA, b"".join(str(v).encode() + b"\0" for v in values)

        def status(code):
            return STATUS, struct.pack("<Q", code)

        with self.lock:
            if operation == DEVICE_INFO:
                return strings("FSTotalBytes", 10**12, "FSFreeBytes", 10**11)
            if operation == READ_DIR:
                return strings(".", "..", *sorted(self.folders[body.rstrip(b"\0").decode()]))
            if operation == INFO:
                path = body.rstrip(b"\0").decode()
                kind = "S_IFDIR" if path in self.folders else "S_IFREG"
                size, when = len(self.files.get(path, b"")), MTIME * 10**9
                return strings("st_size", size, "st_blocks", 8, "st_nlink", 1, "st_ifmt", kind,
                               "st_mtime", when, "st_birthtime", when)  # fmt: skip
            if operation == OPEN:
                assert struct.unpack("<Q", body[:8])[0] == 1, "opened for writing"
                handle = len(self.handles) + 1
                self.handles[handle] = [body[8:].rstrip(b"\0").decode(), 0]
                self.most_open = max(self.most_open, sum(h is not None for h in self.handles.values()))
                return OPENED, struct.pack("<Q", handle)
            if operation == READ:
                handle, size = struct.unpack("<QQ", body)
                path, position = self.handles[handle]
                self.reads += 1
                if self.unplug_after and self.reads >= self.unplug_after:
                    self.connected = False
                if path in self.unreadable:
                    return status(20)
                self.handles[handle][1] += size
                return DATA, self.files[path][position : position + size]
            if operation == CLOSE:
                self.handles[struct.unpack("<Q", body)[0]] = None
                return status(0)
            self.forbidden.append(operation)
            return status(10)


class FakeLockdown:
    paired = True
    all_values = {"DeviceName": "Fake", "ProductVersion": "27.2.1"}  # noqa: RUF012

    def __init__(self, phone):
        self.phone = phone

    async def start_lockdown_service(self, name, include_escrow_bag=False):
        return await service_connection.ServiceConnection.from_socket(self.phone.connect())

    async def close(self):
        pass


@pytest.fixture
def plug(monkeypatch):
    if not hasattr(service_connection.ServiceConnection, "from_socket"):
        pytest.skip("older pymobiledevice3")
    from pymobiledevice3.services.afc import AfcService

    sources = []

    def plug(phone):
        async def devices():
            return [SimpleNamespace(serial=UDID, is_usb=True)] if phone.connected else []

        async def connect(**kwargs):
            return FakeLockdown(phone)

        class Afc(AfcService):
            def __init__(self, lockdown):
                super().__init__(lockdown, "com.apple.afc")

        monkeypatch.setattr(iphone, "_api", lambda: (devices, connect, Afc))
        monkeypatch.setattr(iphone.sys, "platform", "linux")
        sources.append(iphone.open_device(f"iphone:{UDID}"))
        return sources[-1]

    yield plug
    for source in sources:
        source.close()


def sizes(count=150):
    """Live Photos whose names repeat in every folder, and sizes around the edges of a chunk."""
    pick = random.Random(7)
    special = [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 2 * CHUNK, 2 * CHUNK + 7]
    result = {}
    for i in range(count):
        base = f"DCIM/{100 + i % 5}APPLE/IMG_{i // 5:04d}"
        result[f"{base}.HEIC"] = special[i] if i < len(special) else pick.randrange(200_000)
        result[f"{base}.MOV"] = pick.randrange(300_000)
    return {**result, "DCIM/100APPLE/strange.xyz": 1234}


def copy(source, out):
    files = source.scan(lambda n: None, lambda: False)
    plan = importer.make_plan(source.device, files, str(out), options={"language": "es"})
    job = importer.ImportJob(source, plan)
    job.start()
    job.join(90)
    return files, job.status()


def check(phone, source, files, out, missing=()):
    index = library.Index(out)
    seen = set()
    for file in files:
        found = index.lookup(source.device.id, file)
        if f"/{file.path}" in missing:
            assert found is None
            continue
        copied = (out / found[1]).read_bytes()
        assert hashlib.sha256(copied).digest() == hashlib.sha256(phone.files[f"/{file.path}"]).digest(), file.path
        seen.add(found[1])
        if file.name.endswith(".HEIC") and f"/{file.path[:-5]}.MOV" not in missing:
            video = next(f for f in files if f.path == file.path[:-5] + ".MOV")
            assert index.lookup(source.device.id, video)[1] == found[1][:-5] + ".MOV"
    on_disk = [p for p in out.rglob("*") if p.is_file() and p.name != library.INDEX_NAME]
    assert len(on_disk) == len(seen) == len(files) - len(missing)
    assert not phone.forbidden  # nothing but reading was ever asked of the phone


def test_whole_copy(plug, tmp_path):
    phone = FakePhone(sizes())
    assert len(iphone.detect()[0]) in (0, 1)
    source = plug(phone)
    assert [d.status for d in iphone.detect()[0]] == ["ready"]
    files, status = copy(source, tmp_path / "out")
    assert (status["state"], status["copied"], status["errors_total"]) == ("done", 301, 0)
    check(phone, source, files, tmp_path / "out")
    assert (tmp_path / "out/_otros/100APPLE_strange.xyz").exists()
    assert 2 <= phone.most_open <= source.parallel
    assert not any(phone.handles.values())  # every file was closed
    assert copy(source, tmp_path / "out")[1]["copied"] == 0


def test_photos_the_phone_cannot_read(plug, tmp_path):
    phone = FakePhone(sizes())
    bad = phone.unreadable = {p for i, p in enumerate(sorted(phone.files)) if i % 23 == 5 and len(phone.files[p])}
    source = plug(phone)
    files, status = copy(source, tmp_path / "out")
    assert status["state"] == "done" and {"/" + e["path"] for e in status["errors"]} == bad
    check(phone, source, files, tmp_path / "out", missing=bad)
    phone.unreadable = set()
    assert copy(source, tmp_path / "out")[1]["copied"] == len(bad)
    check(phone, source, files, tmp_path / "out")


@pytest.mark.parametrize("reads", [1, 40, 170])
def test_unplugged_then_finished(plug, tmp_path, reads):
    phone = FakePhone(sizes())
    phone.unplug_after = reads
    source = plug(phone)
    start = time.monotonic()
    _, status = copy(source, tmp_path / "out")
    assert (status["state"], status["error"]) == ("error", "disconnected")
    assert time.monotonic() - start < 30
    phone.unplug_after, phone.connected = None, True
    source = plug(phone)
    files, again = copy(source, tmp_path / "out")
    assert again["state"] == "done" and again["copied"] == 301 - status["copied"]
    check(phone, source, files, tmp_path / "out")
