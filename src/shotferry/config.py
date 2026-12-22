"""Settings and import history, kept in the user's configuration folder."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

DEFAULTS = {
    "language": "auto",
    "theme": "auto",
    "layout": "month",
    "rename": True,
    "last_destination": "",
    "recent_destinations": [],
}
_CHOICES = {
    "language": ("auto", "en", "es"),
    "theme": ("auto", "light", "dark"),
    "layout": ("month", "day", "year", "flat", "original"),
}
_HISTORY_LIMIT = 500
_lock = threading.RLock()


def config_dir() -> Path:
    if override := os.environ.get("SHOTFERRY_CONFIG_DIR"):
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "shotferry"


def _read(name: str, kind: type):
    try:
        value = json.loads((config_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return kind()
    return value if isinstance(value, kind) else kind()


def _write(name: str, value) -> None:
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(value, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, folder / name)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _valid(key: str, value) -> bool:
    if key in _CHOICES:
        return value in _CHOICES[key]
    if key == "recent_destinations":
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    return key in DEFAULTS and type(value) is type(DEFAULTS[key])


def load_settings() -> dict:
    stored = _read("settings.json", dict)
    return {**DEFAULTS, **{k: v for k, v in stored.items() if _valid(k, v)}}


def save_settings(changes: dict) -> dict:
    with _lock:
        settings = load_settings()
        settings.update({k: v for k, v in changes.items() if _valid(k, v)})
        settings["recent_destinations"] = settings["recent_destinations"][:10]
        _write("settings.json", settings)
        return settings


def load_history() -> list[dict]:
    """Newest first."""
    return [entry for entry in _read("history.json", list) if isinstance(entry, dict)]


def add_history(entry: dict) -> None:
    with _lock:
        _write("history.json", [entry, *load_history()][:_HISTORY_LIMIT])
