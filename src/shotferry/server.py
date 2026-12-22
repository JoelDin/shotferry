"""HTTP API on 127.0.0.1: session token, one scan and one import at a time."""

from __future__ import annotations

import contextlib
import dataclasses
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__, config, importer, library, metadata, organize
from .models import CATEGORIES, SourceError

WEB_DIR = Path(__file__).parent / "web"
MAX_BODY = 1024 * 1024
MAX_THUMB_SOURCE = 60 * 1024 * 1024
THUMB_CACHE_BYTES = 48 * 1024 * 1024
IDLE_TIMEOUT = 90
CSP = "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'"
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def list_devices():
    from . import sources

    return sources.list_devices()


def open_source(device_id: str):
    from . import sources

    return sources.open_source(device_id)


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str = ""):
        super().__init__(code)
        self.status, self.code, self.detail = status, code, detail


def _iso(value) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


class App:
    """The state behind the API."""

    def __init__(self):
        self.lock = threading.RLock()
        self.readers_done = threading.Condition(self.lock)
        self.readers = 0
        self.thumb_slots = threading.Semaphore(2)
        self.thumbs: OrderedDict[int, bytes | None] = OrderedDict()
        self.thumbs_size = 0
        self.source = None
        self.files: dict[int, object] = {}  # id -> MediaFile of the last scan
        self.ids: dict = {}
        self.next_id = 1
        self.scan = self._idle_scan()
        self.scan_cancel = threading.Event()
        self.scan_thread = None
        self.organizing = False
        self.plan = None  # (plan_id, Plan)
        self.job: importer.ImportJob | None = None

    @staticmethod
    def _idle_scan(**values) -> dict:
        return {"state": "idle", "device_id": None, "found": 0, "error": None, "summary": None, **values}

    def busy(self) -> bool:
        with self.lock:
            return self.organizing or self.scan["state"] == "running" or bool(self.job and self.job.active)

    def _check_free(self) -> None:
        if self.busy():
            raise ApiError(409, "busy")

    def _wait_for_readers(self) -> None:
        while self.readers:
            self.readers_done.wait()

    def close(self) -> None:
        self.scan_cancel.set()
        if self.job:
            self.job.cancel()
            self.job.join(10)
        if self.scan_thread:
            self.scan_thread.join(5)
        with self.lock:
            self._close_source()

    def _close_source(self) -> None:
        if self.source:
            with contextlib.suppress(Exception):
                self.source.close()
            self.source = None

    # scan

    def start_scan(self, device_id: str) -> None:
        with self.lock:
            self._check_free()
            self.scan = self._idle_scan(state="running", device_id=device_id)
            self.scan_cancel = threading.Event()
            self.files, self.ids, self.plan, self.job = {}, {}, None, None
            self.thumbs.clear()
            self.thumbs_size = 0
            self.scan_thread = threading.Thread(target=self._scan, args=(device_id,), daemon=True)
            self.scan_thread.start()

    def _scan(self, device_id: str) -> None:
        cancel = self.scan_cancel

        def progress(found: int) -> None:
            self.scan["found"] = found

        try:
            with self.lock:
                self._wait_for_readers()
                self._close_source()
            source = open_source(device_id)
            with self.lock:
                self.source = source
            files = source.scan(progress, cancel.is_set)
            if cancel.is_set():
                result = {"state": "cancelled"}
            else:
                with self.lock:
                    self.files = dict(enumerate(files, self.next_id))
                    self.ids = {f: i for i, f in self.files.items()}
                    self.next_id += len(files)
                result = {"state": "done", "found": len(files), "summary": self._summary(files)}
        except SourceError as error:
            result = {"state": "cancelled"} if cancel.is_set() else {"state": "error", "error": error.code}
        except OSError:
            result = {"state": "error", "error": "disconnected"}
        except Exception as error:  # noqa: BLE001
            result = {"state": "error", "error": "unexpected", "detail": repr(error)}
        with self.lock:
            self.scan = {**self.scan, **result}

    def file_info(self, file) -> dict:
        return {
            "id": self.ids[file],
            "name": file.name,
            "folder": file.folder,
            "size": file.size,
            "date": _iso(importer.quick_date(file)),
            "kind": importer.kind_of(file.name),
            "category": file.category,
        }

    def _summary(self, files: list) -> dict:
        totals = {"photo": [0, 0], "video": [0, 0], "sidecar": [0, 0], "other": [0, 0]}
        categories = {c: {"files": 0, "bytes": 0} for c in CATEGORIES}
        months: dict[str, dict] = {}
        dates = []
        for file in files:
            kind = importer.kind_of(file.name)
            totals[kind][0] += 1
            totals[kind][1] += file.size
            category = categories[file.category if file.category in categories else "other"]
            category["files"] += 1
            category["bytes"] += file.size
            if taken := importer.quick_date(file):
                dates.append(taken)
                month = f"{taken:%Y-%m}"
                entry = months.setdefault(month, {"month": month, "files": 0, "bytes": 0})
                entry["files"] += 1
                entry["bytes"] += file.size
        live = sum(
            {"photo", "video"} <= {importer.kind_of(f.name) for f in members} for members in importer.groups(files)
        )
        largest = sorted(files, key=lambda f: f.size, reverse=True)[:10]
        return {
            "files": len(files),
            "bytes": sum(f.size for f in files),
            "photos": totals["photo"][0],
            "videos": totals["video"][0],
            "photo_bytes": totals["photo"][1],
            "video_bytes": totals["video"][1],
            "live_photos": live,
            "others": totals["other"][0],
            "oldest": _iso(min(dates, default=None)),
            "newest": _iso(max(dates, default=None)),
            "categories": categories,
            "months": [months[m] for m in sorted(months)],
            "largest": [self.file_info(f) for f in largest],
        }

    def _scanned(self) -> list:
        if self.scan["state"] != "done":
            raise ApiError(409, "no_scan")
        return list(self.files.values())

    def list_files(self, folder: str, recursive: bool, kind: str, category: str, offset: int, limit: int) -> dict:
        with self.lock:
            files = self._scanned()
        folder = folder.strip("/")
        prefix = folder + "/" if folder else ""
        folders: dict[str, dict] = {}
        matching = []
        for file in files:
            what = importer.kind_of(file.name)
            if (kind != "all" and what != kind) or (category and file.category != category):
                continue
            direct = file.folder == folder
            if not direct:
                if not file.folder.startswith(prefix):
                    continue
                name = file.folder[len(prefix) :].split("/")[0]
                entry = folders.setdefault(name, {"path": prefix + name, "name": name, "files": 0, "bytes": 0})
                entry["files"] += 1
                entry["bytes"] += file.size
            if (direct or recursive) and what != "sidecar":
                matching.append(file)
        matching.sort(key=lambda f: (_iso(importer.quick_date(f)) or "", f.mtime, f.name), reverse=True)
        with self.lock:
            page = [self.file_info(f) for f in matching[offset : offset + limit] if f in self.ids]
        return {"folders": [folders[n] for n in sorted(folders)], "files": page, "total": len(matching)}

    # thumbnails

    def thumbnail(self, file_id: int) -> bytes | None:
        with self.lock:
            if file_id in self.thumbs:
                self.thumbs.move_to_end(file_id)
                return self.thumbs[file_id]
            file = self.files.get(file_id)
            job = self.job
        if file is None:
            return None
        extension = os.path.splitext(file.name)[1].lower()
        if importer.kind_of(file.name) in ("sidecar", "other") or file.size > MAX_THUMB_SOURCE:
            return None
        if importer.kind_of(file.name) == "video" and not shutil.which("ffmpeg"):
            return None
        with self.thumb_slots:
            copy = job.copied_paths.get(file_id) if job else None
            if copy and copy.is_file():
                image = metadata.thumbnail(copy)
            else:
                with self.lock:
                    # the connection to the device belongs to the scan or the import while they run
                    if self.busy() or not self.source or self.files.get(file_id) is not file:
                        return None
                    source = self.source
                    self.readers += 1
                try:
                    data = bytearray()
                    for chunk in source.read(file):
                        data += chunk
                        if len(data) > MAX_THUMB_SOURCE:
                            return None
                except Exception:  # noqa: BLE001 - sources raise their libraries' errors
                    return None
                finally:
                    with self.lock:
                        self.readers -= 1
                        self.readers_done.notify_all()
                if len(data) != file.size:
                    return None
                image = metadata.thumbnail(bytes(data), "x" + extension)
        with self.lock:
            if self.files.get(file_id) is file and file_id not in self.thumbs:
                self.thumbs[file_id] = image
                self.thumbs_size += len(image or b"")
                while self.thumbs_size > THUMB_CACHE_BYTES or len(self.thumbs) > 20000:
                    self.thumbs_size -= len(self.thumbs.popitem(last=False)[1] or b"")
        return image

    # import

    def make_plan(self, body: dict) -> dict:
        with self.lock:
            self._check_free()
            files = self._scanned()
            device, ids = self.source.device, dict(self.files)
        plan = importer.make_plan(
            device, files, str(body.get("destination") or ""), body.get("filters"), body.get("options"), ids
        )
        plan_id = secrets.token_hex(8)
        with self.lock:
            self.plan = (plan_id, plan)
        return {"plan_id": plan_id, **plan.as_dict()}

    def start_import(self, plan_id: str) -> None:
        with self.lock:
            self._check_free()
            if not self.plan or self.plan[0] != plan_id or not self.source:
                raise ApiError(404, "not_found", "unknown plan")
            plan = self.plan[1]
            self.plan = None
            self.job = importer.ImportJob(self.source, plan, self.ids)
            # new thumbnail readers see the job and keep off; wait for the ones already reading
            self._wait_for_readers()
            self.job.start()
        settings = config.load_settings()
        destination = str(plan.destination)
        recent = [destination] + [p for p in settings["recent_destinations"] if p != destination]
        try:
            config.save_settings({"last_destination": destination, "recent_destinations": recent})
        except OSError:
            pass

    def import_status(self) -> dict:
        job = self.job
        if job:
            return job.status()
        counters = ("files_done", "files_total", "bytes_done", "bytes_total", "speed", "errors_total",
                    "seconds", "copied", "copied_bytes")  # fmt: skip
        zero = dict.fromkeys(counters, 0)
        return {"state": "idle", "phase": "copy", "eta": None, "current": "", "last_file_id": None,
                "errors": [], "destination": "", "error": None, **zero}  # fmt: skip

    def organize(self, destination: str, undo: bool) -> dict:
        _folder(destination)
        with self.lock:
            self._check_free()
            self.organizing = True
            self.plan = None
        try:
            return organize.rearrange(destination, undo)
        finally:
            with self.lock:
                self.organizing = False

    def verify(self, destination: str) -> dict:
        with self.lock:
            self._check_free()
            files = self._scanned()
            device = self.source.device
        return importer.verify(device, files, destination)


def _folder(path: str) -> str:
    if not os.path.isabs(path) or not os.path.isdir(path):
        raise ApiError(404, "not_found", "no such folder")
    return path


def reveal(path: str) -> None:
    _folder(path)
    program = "explorer" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    process = subprocess.Popen(
        [program, os.path.normpath(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    threading.Thread(target=process.wait, daemon=True).start()


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0):
        self.app = App()
        self.token = secrets.token_urlsafe(32)
        self.last_request = time.monotonic()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def port(self) -> int:
        return self.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/#token={self.token}"

    def handle_error(self, request, client_address):
        pass  # closed connections; API errors are answered by the handler

    def watch_idle(self) -> None:
        """Stops the server when the page is gone and nothing is running."""

        def watch():
            checked = time.monotonic()
            while True:
                time.sleep(5)
                slept = time.monotonic() - checked > 20  # the computer was suspended, and so was the page
                checked = time.monotonic()
                if slept or self.app.busy():
                    self.last_request = time.monotonic()
                elif time.monotonic() - self.last_request > IDLE_TIMEOUT:
                    self.shutdown()
                    return

        threading.Thread(target=watch, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server: Server
    server_version = "Shotferry"
    sys_version = ""
    timeout = 30

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value, status: int = 200) -> None:
        self._send(status, json.dumps(value).encode(), MIME[".json"])

    def _handle(self, method: str) -> None:
        try:
            try:
                self._route(method)
            except ApiError as error:
                self._json({"error": error.code, "detail": error.detail}, error.status)
            except importer.ImportFailure as error:
                self._json({"error": error.code, "detail": error.detail}, 400)
            except SourceError as error:
                self._json({"error": error.code, "detail": error.detail}, 400)
            except PermissionError as error:
                self._json({"error": "no_access", "detail": str(error)}, 403)
            except FileNotFoundError as error:
                self._json({"error": "not_found", "detail": str(error)}, 404)
            except FileExistsError as error:
                self._json({"error": "exists", "detail": str(error)}, 409)
            except (ValueError, TypeError, KeyError) as error:
                self._json({"error": "bad_request", "detail": str(error)}, 400)
            except (BrokenPipeError, ConnectionError):
                raise
            except Exception as error:  # noqa: BLE001
                self._json({"error": "unexpected", "detail": repr(error)}, 500)
        except (BrokenPipeError, ConnectionError, TimeoutError):
            pass

    def _route(self, method: str) -> None:
        port = self.server.port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise ApiError(403, "forbidden", "bad host")
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            if method != "GET":
                raise ApiError(405, "bad_request")
            return self._static(url.path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        token = self.headers.get("X-Token") or (query.get("token", "") if method == "GET" else "")
        if not hmac.compare_digest(token.encode("utf-8", "replace"), self.server.token.encode()):
            raise ApiError(403, "forbidden", "bad token")
        self.server.last_request = time.monotonic()
        body = self._body() if method == "POST" else {}
        app = self.server.app
        route = (method, url.path[len("/api/") :])

        if route[0] == "GET" and route[1].startswith("thumb/"):
            image = app.thumbnail(int(route[1][len("thumb/") :]))
            if image is None:
                raise ApiError(404, "not_found")
            return self._send(200, image, "image/jpeg", "private, max-age=600")
        match route:
            case ("GET", "state"):
                platform = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
                result = {"version": __version__, "platform": platform, "settings": config.load_settings(),
                          "demo": os.environ.get("SHOTFERRY_DEMO") == "1"}  # fmt: skip
            case ("POST", "settings"):
                result = config.save_settings(body)
            case ("GET", "devices"):
                devices, hints = list_devices()
                result = {"devices": [dataclasses.asdict(d) for d in devices], "hints": hints}
            case ("POST", "scan"):
                app.start_scan(str(body["device_id"]))
                result = {"ok": True}
            case ("GET", "scan"):
                with app.lock:
                    result = dict(app.scan)
            case ("POST", "scan/cancel"):
                app.scan_cancel.set()
                result = {"ok": True}
            case ("GET", "files"):
                result = app.list_files(
                    query.get("folder", ""),
                    query.get("recursive") == "1",
                    query.get("kind") or "all",
                    query.get("category", ""),
                    max(0, int(query.get("offset", 0))),
                    min(1000, max(0, int(query.get("limit", 200)))),
                )
            case ("GET", "places"):
                result = {"places": library.places()}
            case ("GET", "browse"):
                result = library.browse(query.get("path", ""))
            case ("POST", "mkdir"):
                result = {"path": library.mkdir(str(body["parent"]), str(body["name"]))}
            case ("GET", "destination"):
                path = query.get("path", "")
                if not os.path.isabs(path):
                    raise ApiError(400, "bad_destination")
                result = {**library.destination_info(path), **organize.available(path)}
            case ("POST", "plan"):
                result = app.make_plan(body)
            case ("POST", "import"):
                app.start_import(str(body["plan_id"]))
                result = {"ok": True}
            case ("GET", "import"):
                result = app.import_status()
            case ("POST", "import/pause" | "import/resume" | "import/cancel"):
                if app.job:
                    getattr(app.job, route[1].split("/")[1])()
                result = {"ok": True}
            case ("POST", "verify"):
                result = app.verify(str(body["destination"]))
            case ("POST", "organize"):
                if body.get("action") not in ("undo", "redo"):
                    raise ApiError(400, "bad_request", "unknown action")
                result = app.organize(str(body["destination"]), body["action"] == "undo")
            case ("GET", "history"):
                result = {"imports": config.load_history()}
            case ("POST", "reveal"):
                reveal(str(body["path"]))
                result = {"ok": True}
            case ("POST", "quit"):
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            case _:
                raise ApiError(404, "not_found")
        self._json(result)

    def _body(self) -> dict:
        length = self.headers.get("Content-Length", "0")
        if not length.isdigit() or self.headers.get("Transfer-Encoding"):
            raise ApiError(400, "bad_request", "length required")
        if int(length) > MAX_BODY:
            raise ApiError(413, "too_large")
        data = self.rfile.read(int(length))
        value = json.loads(data) if data else {}
        if not isinstance(value, dict):
            raise ApiError(400, "bad_request", "expected an object")
        return value

    def _static(self, path: str) -> None:
        relative = unquote(path).lstrip("/") or "index.html"
        root = WEB_DIR.resolve()
        try:
            file = (root / relative).resolve()
            content_type = MIME.get(file.suffix.lower())
            if "\\" in relative or not file.is_relative_to(root) or not content_type or not file.is_file():
                raise ApiError(404, "not_found")
            data = file.read_bytes()
        except (OSError, ValueError) as error:
            raise ApiError(404, "not_found") from error
        self._send(200, data, content_type, "no-cache")
