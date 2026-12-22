import pytest
from fakes import FakeSource
from test_importer import LIVE, PREFIX, copies, plan_for, run

from shotferry import library, organize

ORIGINAL = ["DCIM/100APPLE/IMG_1.HEIC", "DCIM/100APPLE/IMG_1.MOV", "DCIM/100APPLE/IMG_O1.AAE"]


def test_undo_and_sort_again(tmp_path):
    source, out = FakeSource(LIVE), tmp_path / "out"
    run(source, out)
    sorted_paths = copies(out)
    assert organize.available(out) == {"undoable": 3, "redoable": 0}
    assert organize.rearrange(out, True) == {"moved": 3, "missing": 0}
    assert copies(out) == ORIGINAL and not (out / "2024").exists()
    assert (out / ORIGINAL[0]).read_bytes() == LIVE[ORIGINAL[0]]
    assert plan_for(source, out).new == 0  # still counts as copied
    assert organize.available(out) == {"undoable": 0, "redoable": 3}
    assert organize.rearrange(out, False)["moved"] == 3
    assert copies(out) == sorted_paths and not (out / "DCIM").exists()
    assert organize.rearrange(out, True)["moved"] == 3 and copies(out) == ORIGINAL


def test_undo_never_replaces_nor_removes_other_files(tmp_path):
    source, out = FakeSource(LIVE), tmp_path / "out"
    run(source, out)
    (out / "DCIM/100APPLE").mkdir(parents=True)
    (out / ORIGINAL[0]).write_bytes(b"mine")
    (out / "2024/2024-07/notes.txt").write_bytes(b"mine too")
    assert organize.rearrange(out, True)["moved"] == 3
    assert (out / ORIGINAL[0]).read_bytes() == b"mine"
    assert (out / "DCIM/100APPLE/IMG_1 (2).HEIC").read_bytes() == LIVE[ORIGINAL[0]]
    assert (out / "2024/2024-07/notes.txt").exists()


def test_undo_with_moved_or_deleted_files(tmp_path):
    out = tmp_path / "out"
    run(FakeSource(LIVE), out)
    (out / (PREFIX + "IMG_1.MOV")).unlink()
    assert organize.rearrange(out, True) == {"moved": 2, "missing": 1}


def test_two_phones_do_not_mix(tmp_path):
    out = tmp_path / "out"
    one, two = FakeSource(LIVE), FakeSource({k: v + b"2" for k, v in LIVE.items()}, "iphone:FAKE-2")
    run(one, out)
    run(two, out)
    assert organize.rearrange(out, True)["moved"] == 6
    for source in (one, two):
        for path, data in source.contents.items():
            assert (out / source.device.id.replace(":", "_") / path).read_bytes() == data
    assert organize.available(out) == {"undoable": 0, "redoable": 6}
    assert plan_for(one, out).new == plan_for(two, out).new == 0


@pytest.mark.parametrize("stop_at", [0, 1, 2])
def test_undo_interrupted_between_moving_and_writing(tmp_path, monkeypatch, stop_at):
    source, out = FakeSource(LIVE), tmp_path / "out"
    run(source, out)
    real, calls = library.Index.append, []

    def append(self, *args):
        if len(calls) == stop_at:
            raise OSError("power cut")
        calls.append(args)
        real(self, *args)

    monkeypatch.setattr(library.Index, "append", append)
    with pytest.raises(OSError):
        organize.rearrange(out, True)
    monkeypatch.setattr(library.Index, "append", real)
    assert organize.rearrange(out, True) == {"moved": 3 - stop_at, "missing": 0}
    assert copies(out) == ORIGINAL and plan_for(source, out).new == 0


@pytest.mark.parametrize("language, folder", [("en", "_other"), ("es", "_otros")])
def test_files_that_are_not_media(tmp_path, language, folder):
    source, out = FakeSource({**LIVE, "DCIM/100APPLE/IMG_1.xyz": b"odd"}), tmp_path / "out"
    assert run(source, out, options={"language": language})["copied"] == 4
    assert (out / folder / "100APPLE_IMG_1.xyz").read_bytes() == b"odd"
    assert plan_for(source, out).new == 0
    only_photos = plan_for(source, tmp_path / "b", filters={"kinds": ["photo"]})
    assert only_photos.new == 2
    everything = plan_for(source, tmp_path / "b", filters={"kinds": ["photo", "video"]})
    assert everything.new == 4


def test_folders_of_the_old_scripts_are_kept(tmp_path):
    (tmp_path / library.LEGACY_INDEX_NAME).write_text("")
    source = FakeSource({"DCIM/100APPLE/a.xyz": b"odd"})
    run(source, tmp_path)
    assert (tmp_path / "_otros/100APPLE_a.xyz").exists()
