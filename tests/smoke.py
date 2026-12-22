"""End-to-end check of the installed `shotferry` command: copy the demo phone twice through the HTTP API."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main():
    work = Path(tempfile.mkdtemp(prefix="shotferry-smoke-"))
    env = {
        **os.environ,
        "SHOTFERRY_CONFIG_DIR": str(work / "config"),
        "SHOTFERRY_DEMO_SPEED": "0",
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
    }
    app = subprocess.Popen(
        [shutil.which("shotferry") or "shotferry", "--demo", "--no-open"],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        while True:
            line = app.stdout.readline()
            if not line:
                sys.exit("the app ended without printing its address")
            if found := re.search(r"(http://127\.0\.0\.1:\d+)/#token=(\S+)", line):
                base, token = found.groups()
                break

        def call(path, body=None):
            data = None if body is None else json.dumps(body).encode()
            request = urllib.request.Request(
                base + path, data, {"X-Token": token, "Content-Type": "application/json"}
            )
            with urllib.request.urlopen(request, timeout=60) as answer:
                return json.load(answer)

        def wait(path):
            deadline = time.monotonic() + 240
            while (status := call(path))["state"] in ("running", "idle"):
                assert time.monotonic() < deadline, status
                time.sleep(0.2)
            assert status["state"] == "done", status
            return status

        with urllib.request.urlopen(base + "/", timeout=10) as page:
            assert b"Shotferry" in page.read()

        assert any(d["id"] == "demo:android" for d in call("/api/devices")["devices"])
        call("/api/scan", {"device_id": "demo:android"})
        total = wait("/api/scan")["summary"]["files"]

        destination = str(work / "photos")
        request = {"destination": destination, "filters": {}, "options": {"layout": "month", "rename": True}}
        plan = call("/api/plan", request)
        assert plan["new"] == total and plan["fits"], plan
        call("/api/import", {"plan_id": plan["plan_id"]})
        result = wait("/api/import")
        assert result["copied"] == total and not result["errors"], result

        assert call("/api/verify", {"destination": destination})["safe"] == total
        assert call("/api/plan", request)["new"] == 0
        print(f"ok: {total} files copied and verified, nothing left to copy")
    finally:
        app.terminate()
        app.wait(10)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
