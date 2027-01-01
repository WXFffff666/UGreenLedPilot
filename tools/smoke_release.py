#!/usr/bin/env python3
"""Loopback smoke test of a published UGreenLedPilot FPK (no NAS access)."""

import argparse
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tarfile
import tempfile
import threading
import time
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

def run(fpk: Path, work: Path) -> None:
    checks = []
    def check(label, condition):
        if not condition:
            raise AssertionError(label)
        checks.append(label)
        print("PASS:", label)

    print("FPK SHA256:", hashlib.sha256(fpk.read_bytes()).hexdigest())
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fpk-smoke-", dir=work) as td:
        root = Path(td)
        with tarfile.open(fpk, "r:*") as outer:
            manifest = outer.extractfile("manifest").read().decode("utf-8")
            version = next(line.partition("=")[2].strip() for line in manifest.splitlines()
                           if line.partition("=")[0].strip() == "version")
            with tarfile.open(fileobj=io.BytesIO(outer.extractfile("app.tgz").read()), mode="r:*") as app:
                app.extractall(root / "app", filter="data")
        # The extracted binary is never executed. All external device access
        # is replaced by the deterministic in-process hardware adapter below.
        store = root / "state"
        store.mkdir()
        os.environ["TRIM_PKGVAR"] = str(store)
        sys.path.insert(0, str(root / "app/server"))
        import app_context
        import http_handler
        import main
        import pilot_core

        led_names = ["power", "netdev", "disk1", "disk2", "disk3", "disk4"]
        status_lines = "\n".join(f"{led}: status = off, brightness = 255, color = RGB(255, 255, 255)"
                                 for led in led_names)
        commands = []
        disk_map = {1: "fixture-a"}
        def runner(*args):
            commands.append(tuple(args))
            if "-status" in args:
                return True, status_lines, ""
            return True, "", ""

        watcher = MagicMock()
        watcher.available = False
        watcher.is_running.return_value = False
        with ExitStack() as stack:
            # Explicitly disable all real command execution, uevents, and
            # device/network stat readers, even on a Linux host.
            stack.enter_context(patch("subprocess.run", side_effect=AssertionError("hardware access forbidden")))
            stack.enter_context(patch.object(app_context, "make_cli_runner", return_value=runner))
            stack.enter_context(patch.object(app_context, "detect_model",
                                            return_value=dict(pilot_core.DXP4800_PLUS_PROFILE)))
            for key, value in {
                "detect_net_iface": "fixture-net", "list_net_ifaces": ["fixture-net"],
                "disk_signature": (), "net_signature": (), "read_stats": 0, "read_disk_io": 0,
            }.items():
                stack.enter_context(patch.object(pilot_core, key, return_value=value))
            stack.enter_context(patch.object(pilot_core, "detect_disks", side_effect=lambda *a: dict(disk_map)))
            stack.enter_context(patch.object(pilot_core, "disk_present", side_effect=lambda dev: dev in disk_map.values()))
            stack.enter_context(patch.object(pilot_core, "UeventWatcher", return_value=watcher))

            ctx = app_context.AppContext()
            http_handler.PilotHandler.app = ctx
            server = main.ThreadedHTTPServer(("127.0.0.1", 0), http_handler.PilotHandler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            headers = {}
            def request(path, payload=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.request("GET" if payload is None else "POST", path,
                                 None if payload is None else json.dumps(payload),
                                 {"Content-Type": "application/json", **headers})
                    response = conn.getresponse()
                    body = response.read()
                    if "application/json" in response.getheader("Content-Type", ""):
                        body = json.loads(body)
                    return response.status, body, response.getheader("Set-Cookie", "")
                finally:
                    conn.close()

            def post(path, payload):
                status, result, _ = request(path, payload)
                check(path, status == 200 and result["success"])
                return result

            def login(password):
                status, result, cookie = request("/api/login", {"username": "admin", "password": password})
                check("fixture login", status == 200 and result["success"] and cookie.startswith("pilot_session="))
                headers["Cookie"] = cookie.split(";", 1)[0]
                headers["X-CSRF-Token"] = result["csrf_token"]
                return result

            try:
                check("login page", request("/")[0] == 200)
                check("first-run password prompt", login("admin123")["must_change_password"])
                password = secrets.token_urlsafe(18)
                post("/api/change-password", {"old_password": "admin123", "new_password": password})
                headers.clear()
                check("new fixture password", not login(password)["must_change_password"])
                check("authenticated UI", request("/")[0] == 200)
                check("static frontend asset", request("/static/app.js")[0] == 200)
                deadline = time.monotonic() + 3
                while ctx.probe_pending and time.monotonic() < deadline:
                    time.sleep(.05)
                status, snapshot, _ = request("/api/status")
                check("published version and hardware probe", status == 200 and snapshot["version"] == version
                      and ctx.detected == 4 and not ctx.probe_pending)
                post("/api/all/on", {})
                post("/api/control", {"led": "power", "action": "on"})
                post("/api/color", {"led": "power", "r": 10, "g": 20, "b": 30})
                post("/api/brightness", {"led": "power", "brightness": 120})
                post("/api/effect", {"led": "power", "effect": "breath", "t_on": 600, "t_off": 800})
                post("/api/activity-blink", {"enabled": False})
                post("/api/speed-blink", {"enabled": True})
                post("/api/night-schedule", {"enabled": False, "start_hour": 22, "end_hour": 7,
                                              "night_brightness": 13})
                post("/api/alerts", {"enabled": False, "disk_failure": True, "network_down": True})
                post("/api/remap", {})
                post("/api/save", {})
                status, snapshot, _ = request("/api/status")
                check("state after UI operations", status == 200 and snapshot["modes"]["power"] == "on"
                      and snapshot["settings"]["power"]["color"] == [10, 20, 30]
                      and snapshot["settings"]["power"]["brightness"] == 120
                      and snapshot["effects"]["power"] == "breath")
                # SSE response is a real HTTP event, not a mocked handler.
                sse = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    sse.request("GET", "/api/events", headers=headers)
                    response = sse.getresponse()
                    first = response.readline().decode("utf-8")
                    check("SSE snapshot", response.status == 200 and first.startswith("data: ")
                          and json.loads(first[6:])["modes"]["power"] == "on")
                finally:
                    sse.close()
                ctx.ctrl.stop_monitor()
                ctx = app_context.AppContext()
                http_handler.PilotHandler.app = ctx
                status, snapshot, _ = request("/api/status")
                check("persisted status after controller restart", status == 200
                      and snapshot["modes"]["power"] == "on"
                      and snapshot["settings"]["power"]["color"] == [10, 20, 30]
                      and snapshot["settings"]["power"]["brightness"] == 120
                      and snapshot["effects"]["power"] == "breath")
                disk_map[1] = "fixture-b"
                post("/api/remap", {})
                status, snapshot, _ = request("/api/status")
                check("synthetic disk replacement is reflected", status == 200
                      and snapshot["disk_map"]["1"] == "fixture-b")
                post("/api/all/off", {})
                status, snapshot, _ = request("/api/status")
                check("all-off state", status == 200 and all(v == "off" for v in snapshot["modes"].values()))
                post("/api/logout", {})
                headers.clear()
                check("fixture re-login", login(password)["success"])
                check("hardware commands only recorded in mock adapter",
                      len(commands) > 0 and all(c[0] == "all" or c[0] in led_names for c in commands))
            finally:
                ctx.ctrl.stop_monitor()
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
    print(f"{len(checks)} isolated release smoke assertions passed; no real device access.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fpk", type=Path)
    parser.add_argument("--work", type=Path, default=Path("build/smoke"))
    args = parser.parse_args()
    run(args.fpk.resolve(strict=True), args.work.resolve())
