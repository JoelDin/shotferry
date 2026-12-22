import errno

import pytest
from fakes import FakeSource

from shotferry import config, importer, library

LIVE = {
    "DCIM/100APPLE/IMG_1.HEIC": b"photo-bytes",
    "DCIM/100APPLE/IMG_1.MOV": b"video-bytes-longer",
    "DCIM/100APPLE/IMG_O1.AAE": b"edit",
}
PREFIX = "2024/2024-07/2024-07-15 18.32.10 "


def plan_for(source, destination, **kwargs):
    return importer.make_plan(source.device, source.files(), str(destination), **kwargs)


def run(source, destination, **kwargs):
    job = importer.ImportJob(source, plan_for(source, destination, **kwargs))
    job.start()
    job.join(60)
    return job.status()


def copies(destination):
    return sorted(
        p.relative_to(destination).as_posix()
        for p in destination.rglob("*")
        if p.is_file() and p.name != library.INDEX_NAME
    )


def test_fresh_then_nothing(tmp_path):
    source, out = FakeSource(LIVE), tmp_path / "out"
    status = run(source, out)
    assert (status["state"], status["copied"], status["errors_total"]) == ("done", 3, 0)
    assert copies(out) == [PREFIX + "IMG_1.HEIC", PREFIX + "IMG_1.MOV", PREFIX + "IMG_O1.AAE"]
    again = plan_for(source, out)
    assert (again.new, again.existing) == (0, 3)
    assert config.load_history()[0]["files"] == 3


def test_same_android_phone_over_adb_and_mtp(tmp_path):
    out = tmp_path / "out"
    run(FakeSource({"DCIM/Camera/a.jpg": b"one"}, "adb:ABC123"), out)
    plan = plan_for(FakeSource({"DCIM/Camera/a.jpg": b"one"}, "mtp:abc123"), out)
    assert (plan.new, plan.existing) == (0, 1)
    assert (out / library.INDEX_NAME).read_text().startswith("adb:ABC123::")


def test_later_sidecar_keeps_the_photo_name(tmp_path):
    out = tmp_path / "out"
    photo = {"DCIM/100APPLE/IMG_20200101_000000.HEIC": b"p"}
    run(FakeSource(photo), out)
    run(FakeSource({**photo, "DCIM/100APPLE/IMG_20200101_000000.AAE": b"e"}), out)
    assert [p.rsplit(".", 1)[0] for p in copies(out)] == ["2020/2020-01/2020-01-01 00.00.00 IMG_20200101_000000"] * 2


def test_conflict_is_not_touched(tmp_path):
    out = tmp_path / "out"
    run(FakeSource({"A/a.jpg": b"one"}), out)
    plan = plan_for(FakeSource({"A/a.jpg": b"other"}), out)
    assert plan.new == 0 and plan.conflicts == [{"path": "A/a.jpg", "device_size": 5, "copied_size": 3}]


def test_name_collision(tmp_path):
    out = tmp_path / "out"
    run(FakeSource({"A/a.jpg": b"one"}), out)
    run(FakeSource({"B/A.jpg": b"two!"}, "iphone:FAKE-2"), out)
    assert copies(out) == [PREFIX + "A (B).jpg", PREFIX + "a.jpg"]


def test_cancel_mid_file_then_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(FakeSource, "parallel", 1)
    source, out = FakeSource(LIVE), tmp_path / "out"
    job = importer.ImportJob(source, plan_for(source, out))
    source.hook = lambda file, i: job.cancel() if file.name == "IMG_1.MOV" and i else None
    job.start()
    job.join(60)
    assert job.status()["state"] == "cancelled" and job.status()["files_done"] == 1
    assert copies(out) == [PREFIX + "IMG_1.HEIC"]
    source.hook = None
    assert run(source, out)["copied"] == 2
    assert len(copies(out)) == 3


def test_copy_left_without_index_is_not_duplicated(tmp_path):
    source, out = FakeSource(LIVE), tmp_path / "out"
    run(source, out)
    (out / library.INDEX_NAME).unlink()
    status = run(source, out)
    assert status["copied"] == 0 and len(copies(out)) == 3
    assert plan_for(source, out).existing == 3


def test_malicious_names(tmp_path):
    names = {"../../x.jpg": b"1", "/abs/y.jpg": b"22", "A/CON.jpg": b"333", "A/a:b.jpg": b"4444", "../z/..": b"5"}
    out = tmp_path / "deep" / "out"
    for layout in ("original", "flat"):
        assert run(FakeSource(names), out, options={"layout": layout})["errors_total"] == 0
    assert all(p.is_relative_to(out) for p in tmp_path.rglob("*") if p.is_file() and "config" not in p.parts)
    assert len(copies(out)) == 5


def test_short_read_leaves_nothing(tmp_path):
    out = tmp_path / "out"
    status = run(FakeSource({"A/a.jpg": b"123456"}, short=["A/a.jpg"]), out)
    assert status["state"] == "done" and status["errors"][0]["code"] == "incomplete"
    assert copies(out) == [] and plan_for(FakeSource({"A/a.jpg": b"123456"}), out).new == 1


@pytest.mark.parametrize("error, code", [(OSError(errno.EIO, "gone"), "disconnected"), (None, "disk_full")])
def test_fatal_errors(tmp_path, monkeypatch, error, code):
    monkeypatch.setattr(FakeSource, "parallel", 1)
    source = FakeSource(LIVE)

    def hook(file, i):
        if error:
            raise error
        monkeypatch.setattr(library, "disk_space", lambda path: (0, 1))

    source.hook = hook
    status = run(source, tmp_path / "out")
    assert (status["state"], status["error"]) == ("error", code)
    assert not list((tmp_path / "out").rglob("*.part"))


def test_unplugged_destination(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    plan = plan_for(FakeSource(LIVE), out)
    out.rmdir()
    job = importer.ImportJob(FakeSource(LIVE), plan)
    job.start()
    job.join(60)
    assert job.status()["error"] == "destination_unavailable" and not out.exists()


def test_filters(tmp_path):
    source = FakeSource({**LIVE, "B/c.mp4": b"v"})
    plan = plan_for(source, tmp_path / "o", filters={"kinds": ["photo"], "folders": ["DCIM"]})
    assert [f.name for g in plan.groups for f in g] == ["IMG_1.HEIC", "IMG_O1.AAE"]
    assert plan_for(source, tmp_path / "o", filters={"from": "2025-01-01"}).new == 0


def test_verify(tmp_path):
    source, out = FakeSource(LIVE), tmp_path / "out"
    run(source, out)
    assert importer.verify(source.device, source.files(), str(out))["safe"] == 3
    (out / (PREFIX + "IMG_1.HEIC")).unlink()
    (out / (PREFIX + "IMG_1.MOV")).write_bytes(b"cut")
    result = importer.verify(source.device, source.files(), str(out))
    assert (result["safe"], result["missing"], result["damaged"]) == (1, 1, 1)


def test_unreadable_file_does_not_block_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "is_connected", lambda device: True)
    source, out = FakeSource({"A/a.jpg": b"1", "A/bad.jpg": b"22", "A/c.jpg": b"333"}), tmp_path / "out"

    def fail(file, i):
        if file.name == "bad.jpg":
            raise OSError(errno.EIO, "unreadable")

    source.hook = fail
    status = run(source, out)
    assert status["state"] == "done" and status["copied"] == 2
    assert [(e["path"], e["code"]) for e in status["errors"]] == [("A/bad.jpg", "read_error")]
