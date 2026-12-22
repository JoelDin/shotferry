# Shotferry internals

Python 3.10+, standard library HTTP server on 127.0.0.1, plain HTML/CSS/JS front end (no build step, no
requests to the internet). Phones are only ever read.

## Modules

| Module | Role |
|---|---|
| `models.py` | shared types: `Device`, `MediaFile`, `Source`, `SourceError` |
| `sources/` | `list_devices() -> (list[Device], list[hint_code])`, `open_source(device_id) -> Source` |
| `metadata.py` | `capture_date(path, mtime) -> datetime | None`, thumbnails |
| `library.py` | destination folder: index of what was copied, naming, drives and folder browsing |
| `importer.py` | plan (new / already copied / conflicts) and copy job |
| `organize.py` | undo the sorting by date, and redo it |
| `server.py` | HTTP API, session token, one scan and one job at a time |
| `__main__.py` | command line and the app window |

## Device ids

`iphone:<UDID>`, `adb:<serial>`, `mtp:<serial>`, `disk:<mount path>`, `folder:<absolute path>`, `demo:iphone`,
`demo:android` (only listed when `SHOTFERRY_DEMO=1`).
Hint codes: `apple_driver_missing`, `adb_missing`, `mtp_missing`.
`SourceError` codes: `locked`, `untrusted`, `unauthorized`, `no_access`, `disconnected`, `not_found`.

## HTTP API

Every `/api` request needs the session token: header `X-Token`, or `?token=` for images. The page gets it from
the `#token=` fragment of its URL. The `Host` header must be `127.0.0.1:<port>` or `localhost:<port>`.
JSON in and out. Errors: HTTP 4xx/5xx with `{"error": "<code>", "detail": "..."}`.
Sizes are bytes and dates are ISO strings (`2026-12-22T18:30:00`), local time.

| Request | Answer |
|---|---|
| `GET /api/state` | `{version, platform, settings, demo}` |
| `POST /api/settings` | merges the given keys: `{language: "auto"|"en"|"es", theme: "auto"|"light"|"dark", layout, rename, last_destination, recent_destinations: [path]}` → settings |
| `GET /api/devices` | `{devices: [Device], hints: [code]}` |
| `POST /api/scan` `{device_id}` | starts a scan in the background → `{ok: true}` |
| `GET /api/scan` | `{state: "idle"|"running"|"done"|"error"|"cancelled", device_id, found, error, summary}` |
| `POST /api/scan/cancel` | `{ok: true}` |
| `GET /api/files?folder=&recursive=0&kind=all|photo|video&category=&offset=0&limit=200` | `{folders: [{path, name, files, bytes}], files: [{id, name, folder, size, date, kind, category}], total}`; newest first; `folders` are the direct children of `folder` |
| `GET /api/thumb/<file id>?token=` | JPEG of at most 320 px, or 404 if there is none |
| `GET /api/places` | `{places: [{path, name, kind: "home"|"pictures"|"desktop"|"documents"|"drive", free, total}]}` |
| `GET /api/browse?path=` | `{path, parent, folders: [{name, path}], free, total, writable}` |
| `POST /api/mkdir` `{parent, name}` | `{path}` |
| `GET /api/destination?path=` | `{path, exists, writable, empty, managed, files, bytes, free, total}`; `managed`: Shotferry or the old scripts already copied here |
| `POST /api/plan` `{destination, filters, options}` | `{plan_id, new, new_bytes, existing, conflicts: [{path, device_size, copied_size}], conflicts_total, free, fits, examples: [{from, to}]}` |
| `POST /api/import` `{plan_id}` | `{ok: true}` |
| `GET /api/import` | `{state: "idle"|"running"|"paused"|"done"|"cancelled"|"error", phase: "copy"|"finish", files_done, files_total, bytes_done, bytes_total, speed, eta, current, last_file_id, errors: [{path, code, detail}], errors_total, destination, seconds, copied, copied_bytes, error}` |
| `POST /api/import/pause`, `/resume`, `/cancel` | `{ok: true}` |
| `POST /api/verify` `{destination}` | `{on_device, safe, missing, missing_bytes, damaged, missing_examples: [path]}`: is everything on the scanned phone in this folder, with the right size? |
| `POST /api/organize` `{destination, action: "undo"|"redo"}` | `{moved, missing}`; `/api/destination` also gives `undoable` and `redoable` |
| `GET /api/history` | `{imports: [{date, device_name, device_kind, destination, files, bytes, errors, seconds}]}`, newest first |
| `POST /api/reveal` `{path}` | opens the destination in the file manager |
| `POST /api/quit` | stops the server |

`summary`: `{files, bytes, photos, videos, photo_bytes, video_bytes, live_photos, oldest, newest,
categories: {camera: {files, bytes}, screenshots, whatsapp, other}, months: [{month: "2026-12", files, bytes}],
largest: [file]}`. `others` counts files that are neither photo, video nor sidecar. Sidecar `.aae` files count in `files` but not in `photos` or `videos`.

`filters`: `{kinds: ["photo","video"], categories: [...], from: "2026-01-01"|null, to: "...", folders: [path]|null,
file_ids: [id]|null}`. `folders` include their subfolders. A sidecar follows its photo. Before copying, the date is the one in the file
name if there is one, otherwise the modification date.

`options`: `{layout: "month"|"day"|"year"|"flat"|"original", rename: true, language: "en"|"es"}`; the language names the `undated` and `_other` folders.

## Destination folder

    month:    2024/2024-07/2024-07-15 18.32.10 IMG_1234.HEIC
    day:      2024/2024-07-15/...
    year:     2024/...
    flat:     ...
    original: DCIM/100APPLE/IMG_1234.HEIC   (never renamed)

- No date: `undated/` (`sin-fecha/`). Neither photo nor video (iPhone only): `_other/100APPLE_name` (`_otros/`). A folder
  that already exists in either language is used.
- `source.parallel` files download at once in worker threads. One thread alone names, moves and indexes them.
- Undo and redo move files and append a line with the new path; the last line of a key is the valid one.
- Live Photos (same folder, same stem) share the date of the photo and stay together;
  `IMG_O1234.AAE` belongs to `IMG_1234`.
- Never overwrite. If a name is taken, add ` (100APPLE)`, then ` (100APPLE-2)`...
- Files download to `.shotferry-tmp/*.part` in the destination, are flushed, checked against the size on the
  phone, get their modification date and only then are renamed to their final name. Leftover `.part` files
  are removed at the start of the next import.
- `.shotferry-index.tsv`, append only, one line per copied file, written after the rename and flushed:
  `<device id>::<folder>/<name>\t<size>\t<relative path with />`. UTF-8, `\n`.
- `.indice-iphone.tsv`, from the scripts Shotferry grew out of, is read and never written. Same columns; keys are
  `<UDID>::<folder>/<name>`, `android-<serial>::<folder with _>/<name>` or, with no prefix, `<folder>/<name>` from
  some iPhone. iPhone folders lack the `DCIM/` prefix there. Entries without prefix match any iPhone when
  folder, name and size are all equal.
- A device file whose key is in an index with the same size is "existing"; with another size, a "conflict"
  (reported, never touched). An indexed file the user has since moved or deleted still counts as existing in plans,
  but is "missing" in `verify`.
