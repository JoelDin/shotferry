"""Command line: starts the server and opens the interface in its own window."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__, config


def _candidates():
    if sys.platform == "win32":
        roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for tail in (
            r"Google\Chrome\Application\chrome.exe",
            r"Microsoft\Edge\Application\msedge.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe",
            r"Chromium\Application\chrome.exe",
        ):
            for root in filter(None, roots):
                yield os.path.join(root, tail)
    elif sys.platform == "darwin":
        for name in ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser"):
            for root in (Path("/Applications"), Path.home() / "Applications"):
                yield str(root / f"{name}.app" / "Contents" / "MacOS" / name)
    for name in (
        "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
        "microsoft-edge-stable", "brave-browser", "brave", "chrome", "msedge",
    ):  # fmt: skip
        if found := shutil.which(name):
            yield found


def find_browser() -> str | None:
    """A browser that can show a page as an application window."""
    return next((path for path in _candidates() if os.path.isfile(path)), None)


def open_interface(url: str, use_default: bool = False) -> None:
    browser = None if use_default else find_browser()
    if browser:
        profile = config.config_dir() / "window"  # its own profile keeps it apart from the user's browser
        try:
            profile.mkdir(parents=True, exist_ok=True)
            process = subprocess.Popen(
                [browser, f"--app={url}", "--window-size=1240,840", f"--user-data-dir={profile}",
                 "--no-first-run", "--no-default-browser-check"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )  # fmt: skip
            threading.Thread(target=process.wait, daemon=True).start()
            return
        except OSError:
            pass
    webbrowser.open(url)


def main(argv: list[str] | None = None) -> int:
    # pythonw and gui-scripts have no console
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    parser = argparse.ArgumentParser(prog="shotferry", description="Copy the photos and videos off your phone.")
    parser.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free one)")
    parser.add_argument("--browser", action="store_true", help="use the default browser, not an app window")
    parser.add_argument("--no-open", action="store_true", help="only start the server and print its address")
    parser.add_argument("--shortcut", action="store_true", help="add Shotferry to the applications menu and quit")
    parser.add_argument("--demo", action="store_true", help="add pretend phones to try the app")
    parser.add_argument("--version", action="version", version=f"shotferry {__version__}")
    args = parser.parse_args(argv)
    if args.shortcut:
        from .shortcut import create

        print(f"Created {create()}")
        return 0
    if args.demo:
        os.environ["SHOTFERRY_DEMO"] = "1"

    from .server import Server

    try:
        server = Server(args.port)
    except (OSError, OverflowError) as error:
        print(f"shotferry: cannot use port {args.port}: {error}", file=sys.stderr)
        return 1
    print(f"Shotferry {__version__}: {server.url}\nPress Ctrl+C to quit.", flush=True)
    if not args.no_open:
        threading.Thread(target=open_interface, args=(server.url, args.browser), daemon=True).start()
        server.watch_idle()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.app.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
