import contextlib
import errno
import random
import threading
import time

import pytest
from fakes import FakeSource
from test_importer import copies, plan_for, run

from shotferry import importer, library


def phone(count=120):
    """Same names in several folders, same date for all: every photo but the first needs another name."""
    contents = {}
    for i in range(count):
        base = f"DCIM/{100 + i % 6}APPLE/IMG_{i // 6:04d}"
        contents[f"{base}.HEIC"] = f"photo {i}".encode() * (1 + i % 9)
        contents[f"{base}.MOV"] = f"video {i}".encode() * (1 + i % 13)
    return contents


def shake(file, position):
    time.sleep(random.random() / 2000)


def check(source, out, failed=()):
    """Every file is there once, with its own content, and each photo keeps its video."""
    index = library.Index(out)
    places = {}
    for file in source.files():
        found = index.lookup(source.device.id, file)
        if file.path in failed:
            assert found is None
            continue
        assert (out / found[1]).read_bytes() == source.contents[file.path], file.path
        places[file.path] = found[1]
    assert len({library.fold(p) for p in places.values()}) == len(places) == len(copies(out))
    for path, place in places.items():
        video = path.replace(".HEIC", ".MOV")
        if path.endswith(".HEIC") and video in places:
            assert places[video] == place.replace(".HEIC", ".MOV")
    assert not (out / library.TMP_DIR).exists()


def test_everything_arrives_with_its_own_name(tmp_path):
    source, out = FakeSource(phone()), tmp_path / "out"
    source.hook = shake
    status = run(source, out)
    assert (status["state"], status["copied"], status["errors_total"]) == ("done", 240, 0)
    assert status["bytes_done"] == status["bytes_total"] and status["files_done"] == status["files_total"]
    check(source, out)
    assert plan_for(source, out).new == 0


def test_bad_files_among_good_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "is_connected", lambda device: True)
    source, out = FakeSource(phone()), tmp_path / "out"
    bad = set(random.Random(1).sample(sorted(source.contents), 9))

    def hook(file, position):
        shake(file, position)
        if file.path in bad:
            raise OSError(errno.EIO, "unreadable")

    source.hook = hook
    status = run(source, out)
    assert status["state"] == "done" and {e["path"] for e in status["errors"]} == bad
    assert status["bytes_done"] == status["bytes_total"]
    check(source, out, failed=bad)
    source.hook = None
    assert run(source, out)["copied"] == 9
    check(source, out)


@pytest.mark.parametrize("how", ["cancel", "unplug"])
def test_stopped_half_way_then_finished(tmp_path, how):
    source, out = FakeSource(phone()), tmp_path / "out"
    job = importer.ImportJob(source, plan_for(source, out))
    reads = [0]
    lock = threading.Lock()

    def hook(file, position):
        shake(file, position)
        with lock:
            reads[0] += 1
        if reads[0] > 400:
            if how == "unplug":
                raise OSError(errno.EIO, "gone")
            job.cancel()

    source.hook = hook
    job.start()
    job.join(20)
    status = job.status()
    assert status["state"] == ("cancelled" if how == "cancel" else "error")
    assert 0 < status["copied"] < 240 and status["copied"] == len(copies(out)) == len(library.Index(out).own)
    source.hook = None
    assert run(source, out)["copied"] == 240 - status["copied"]
    check(source, out)


def test_files_on_their_way_count_as_used_space(tmp_path, monkeypatch):
    source, out = FakeSource({f"A/{i}.jpg": bytes(100) for i in range(40)}), tmp_path / "out"
    plan = plan_for(source, out)

    def disk_space(path):
        used = 0
        for file in out.rglob("*"):
            with contextlib.suppress(FileNotFoundError):  # renamed while we were looking
                used += file.stat().st_size if file.suffix in (".jpg", ".part") else 0
        return 1000 - used, 1000

    monkeypatch.setattr(library, "disk_space", disk_space)
    source.hook = shake
    job = importer.ImportJob(source, plan)
    job.start()
    job.join(10)
    assert job.status()["error"] == "disk_full", job.status()["errors"]
    assert 4 <= len(copies(out)) <= 10


def test_interrupted_before_indexing_the_video(tmp_path):
    contents = {"DCIM/100APPLE/IMG_1.HEIC": b"photo", "DCIM/100APPLE/IMG_1.MOV": b"video"}
    source, out = FakeSource(contents), tmp_path / "out"
    run(source, out)
    index = out / library.INDEX_NAME
    index.write_text("".join(x for x in index.read_text().splitlines(True) if ".MOV" not in x))
    assert run(source, out)["copied"] == 0
    check(source, out)
