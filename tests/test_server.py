import http.client
import json
import threading
import time

import pytest
from fakes import FakeSource

from shotferry import server as module


@pytest.fixture
def app(monkeypatch):
    source = FakeSource({"DCIM/100APPLE/IMG_1.HEIC": b"photo", "DCIM/100APPLE/IMG_1.MOV": b"video!"})
    monkeypatch.setattr(module, "open_source", lambda device_id: source)
    monkeypatch.setattr(module, "list_devices", lambda: ([source.device], ["adb_missing"]))
    server = module.Server()
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()

    def call(method, path, body=None, headers=None, raw=False):
        connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        connection.request(
            method, path, json.dumps(body) if body is not None else None,
            {"X-Token": server.token, **(headers or {})},
        )  # fmt: skip
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data if raw else json.loads(data)

    yield call
    server.shutdown()
    server.app.close()
    server.server_close()


def wait(call, path, state):
    for _ in range(200):
        data = call("GET", path)[1]
        if data["state"] == state:
            return data
        time.sleep(0.02)
    raise AssertionError(data)


def test_security(app, tmp_path, monkeypatch):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("hi")
    (tmp_path / "secret.js").write_text("no")
    monkeypatch.setattr(module, "WEB_DIR", tmp_path / "web")
    assert app("GET", "/api/state", headers={"X-Token": "x"})[0] == 403
    assert app("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert app("GET", "/", headers={"Host": "evil.example"})[0] == 403
    assert app("GET", "/", raw=True) == (200, b"hi")
    for path in ("/../secret.js", "/%2e%2e/secret.js", "/..%2fsecret.js", "//etc/passwd"):
        assert app("GET", path)[0] == 404
    assert app("POST", "/api/settings", headers={"Content-Length": str(10**8)})[0] == 413
    assert app("GET", "/api/state")[1]["settings"]["layout"] == "month"


def test_whole_flow(app, tmp_path):
    assert app("GET", "/api/devices")[1]["hints"] == ["adb_missing"]
    assert app("POST", "/api/plan", {"destination": str(tmp_path / "o")})[1]["error"] == "no_scan"
    app("POST", "/api/scan", {"device_id": "iphone:FAKE-1"})
    summary = wait(app, "/api/scan", "done")["summary"]
    assert (summary["files"], summary["photos"], summary["videos"], summary["live_photos"]) == (2, 1, 1, 1)
    listing = app("GET", "/api/files")[1]
    assert listing["total"] == 0 and listing["folders"][0]["path"] == "DCIM"
    assert app("GET", "/api/files?folder=DCIM&recursive=1&kind=video")[1]["total"] == 1
    plan = app("POST", "/api/plan", {"destination": str(tmp_path / "o")})[1]
    assert plan["new"] == 2 and plan["fits"]
    assert app("POST", "/api/import", {"plan_id": plan["plan_id"]})[0] == 200
    assert wait(app, "/api/import", "done")["copied"] == 2
    assert app("POST", "/api/verify", {"destination": str(tmp_path / "o")})[1]["safe"] == 2
    assert app("GET", "/api/history")[1]["imports"][0]["files"] == 2
    assert app("GET", "/api/nope")[0] == 404


def test_stops_when_the_window_is_gone(monkeypatch):
    monkeypatch.setattr(module, "IDLE_TIMEOUT", 0)
    instance = module.Server()
    instance.watch_idle()
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    thread.join(15)
    instance.server_close()
    assert not thread.is_alive()
