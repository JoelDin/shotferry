"""Undoing the sorting by date: files go back to the folders and names they had on the phone, and forth.

Nothing is copied or deleted, only renamed inside the destination. Only files in Shotferry's own index move.
Each move adds a line to the index, so the files still count as copied and the move can be reversed."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import library
from .importer import move_no_replace


@dataclass
class _Entry:
    key: str
    size: int
    paths: list[str] = field(default_factory=list)  # every place it has been in, the last one is current

    @property
    def device(self) -> str:
        return self.key.partition("::")[0]

    @property
    def folder(self) -> str:
        return "/".join(library.safe_folder(self.key.partition("::")[2].rpartition("/")[0]))

    @property
    def name(self) -> str:
        return library.safe_name(self.key.rpartition("/")[2] if "/" in self.key else self.key.partition("::")[2])

    def is_original(self, path: str) -> bool:
        folder = library.fold(path.rpartition("/")[0])
        own = library.fold(self.folder)
        return folder in (own, library.fold(f"{library.safe_name(self.device)}/{own}"))

    def undo_path(self, several_devices: bool) -> str | None:
        if self.is_original(self.paths[-1]):
            return None
        folder = self.folder
        if several_devices:  # two phones can both have DCIM/100APPLE/IMG_0001
            folder = f"{library.safe_name(self.device)}/{folder}".rstrip("/")
        return f"{folder}/{self.name}" if folder else self.name

    def redo_path(self) -> str | None:
        if not self.is_original(self.paths[-1]):
            return None
        return next((p for p in reversed(self.paths) if not self.is_original(p)), None)


def _entries(destination: Path) -> list[_Entry]:
    entries: dict[str, _Entry] = {}
    for key, size, path in library.read_lines(destination / library.INDEX_NAME):
        if "::" not in key or library.resolve_relative(destination, path) is None:
            continue
        entry = entries.setdefault(library.canonical(key), _Entry(key, size))
        entry.key, entry.size = key, size
        entry.paths.append(path)
    return list(entries.values())


def _targets(destination: Path, undo: bool) -> list[tuple[_Entry, str]]:
    entries = _entries(destination)
    several = len({library.canonical(e.device + "::") for e in entries}) > 1
    pairs = ((e, e.undo_path(several) if undo else e.redo_path()) for e in entries)
    return [(e, target) for e, target in pairs if target]


def available(destination: str | os.PathLike) -> dict:
    path = Path(destination)
    return {"undoable": len(_targets(path, True)), "redoable": len(_targets(path, False))}


def _has_size(path: Path, size: int) -> bool:
    try:
        return path.is_file() and path.stat().st_size == size
    except OSError:
        return False


def _variants(relative: str):
    yield relative
    stem, extension = os.path.splitext(relative)
    number = 2
    while True:
        yield f"{stem} ({number}){extension}"
        number += 1


def rearrange(destination: str | os.PathLike, undo: bool) -> dict:
    """Raises OSError if the destination cannot be written; what was moved until then stays recorded."""
    base = Path(destination)
    index = library.Index(base)
    claimed = {library.fold(p) for p in index.paths()}
    moved = missing = 0
    emptied: set[Path] = set()
    try:
        for entry, wanted in _targets(base, undo):
            source = library.resolve_relative(base, entry.paths[-1])
            present = os.path.lexists(source)
            for relative in _variants(wanted):
                target = library.resolve_relative(base, relative)
                if target is None:
                    break
                if not os.path.lexists(target):
                    if not present:
                        target = None  # the user moved or deleted it
                        break
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        move_no_replace(source, target)
                    except FileExistsError:
                        continue
                    break
                # moved by a run that stopped before writing the index
                if not present and _has_size(target, entry.size) and library.fold(relative) not in claimed:
                    break
            if target is None:
                missing += 1
                continue
            index.append(entry.key, entry.size, relative)
            claimed.add(library.fold(relative))
            emptied.add(source.parent)
            moved += 1
    finally:
        index.close()
    for folder in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        while folder != base and base in folder.parents:
            try:
                folder.rmdir()  # only succeeds when empty
            except OSError:
                break
            folder = folder.parent
    return {"moved": moved, "missing": missing}
