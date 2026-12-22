import os
import plistlib
import sys

import pytest

from shotferry import shortcut


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX launchers")
def test_menu_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(shortcut, "_command", lambda: ["/a b/shotferry-window"])
    entry = shortcut._linux()
    assert 'Exec="/a b/shotferry-window"\n' in entry.read_text(encoding="utf-8")
    app = shortcut._macos()
    assert plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleExecutable"] == "Shotferry"
    assert os.access(app / "Contents/MacOS/Shotferry", os.X_OK)


@pytest.mark.skipif(sys.platform != "win32", reason="Start menu")
def test_start_menu(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    (tmp_path / "Microsoft/Windows/Start Menu/Programs").mkdir(parents=True)
    assert shortcut.create().is_file()
