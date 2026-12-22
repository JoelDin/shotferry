"""An entry in the applications menu of each system, for people who don't live in a terminal."""

from __future__ import annotations

import os
import plistlib
import shlex
import shutil
import sys
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"


def _command() -> list[str]:
    beside = Path(sys.executable).parent / ("shotferry-window.exe" if sys.platform == "win32" else "shotferry-window")
    if beside.is_file():
        return [str(beside)]
    return [sys.executable, "-m", "shotferry"]


def create() -> Path:
    if sys.platform == "win32":
        return _windows()
    return _macos() if sys.platform == "darwin" else _linux()


def _linux() -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    icon = data / "icons" / "hicolor" / "256x256" / "apps" / "shotferry.png"
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ASSETS / "icon.png", icon)
    entry = data / "applications" / "shotferry.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    # quoting rules of the Desktop Entry specification
    command = " ".join('"' + "".join(f"\\{c}" if c in '"`$\\' else c for c in a) + '"' for a in _command())
    command = command.replace("\\", "\\\\").replace("%", "%%")
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=Shotferry\n"
        "Comment=Copy the photos and videos off your phone\n"
        "Comment[es]=Copia las fotos y los vídeos de tu móvil\n"
        f"Exec={command}\nIcon=shotferry\nTerminal=false\nCategories=Graphics;Photography;\n",
        encoding="utf-8",
    )
    return entry


def _macos() -> Path:
    app = Path.home() / "Applications" / "Shotferry.app"
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "Resources").mkdir(exist_ok=True)
    shutil.copyfile(ASSETS / "icon.icns", app / "Contents" / "Resources" / "icon.icns")
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump(
            {
                "CFBundleName": "Shotferry",
                "CFBundleIdentifier": "io.github.joeldin.shotferry",
                "CFBundleExecutable": "Shotferry",
                "CFBundleIconFile": "icon",
                "CFBundlePackageType": "APPL",
            },
            f,
        )
    launcher = app / "Contents" / "MacOS" / "Shotferry"
    # apps opened from Finder don't get the shell's PATH, where Homebrew puts adb
    launcher.write_text(
        f'#!/bin/sh\nexport PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"\nexec {shlex.join(_command())}\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    return app


def _windows() -> Path:
    from win32com.client import Dispatch

    link = Path(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "Shotferry.lnk")
    command = _command()
    shortcut = Dispatch("WScript.Shell").CreateShortcut(str(link))
    shortcut.TargetPath = command[0]
    shortcut.Arguments = " ".join(command[1:])
    shortcut.IconLocation = str(ASSETS / "icon.ico")
    shortcut.Save()
    return link
