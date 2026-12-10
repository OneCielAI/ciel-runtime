"""Per-priority fork start delay on every surface, real code paths, isolated config.

REST (GET settings, POST commands/settings-update), the web console Settings
tab in Chromium, ciel-runtimectl work set/get, the prelaunch menu, the router
MCP work_live_settings tool, and a real router reservation carrying the delay.
Nothing touches the live runtime and no provider is called.

usage: python start-delay-surfaces.py <repo root> <evidence dir>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
for key in [k for k in os.environ if k.startswith("CIEL_RUNTIME_")]:
    del os.environ[key]
CONFIG = Path(tempfile.mkdtemp(prefix="ciel-start-delay-e2e-"))
os.environ["TEMP"] = os.environ["TMP"] = str(CONFIG)
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG)
os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
sys.path.insert(0, str(ROOT))

from ciel_runtime_support import work_plan_tree as tree  # noqa: E402
from ciel_runtime_support.work_http_runtime import build_work_http  # noqa: E402
from ciel_runtime_support.work_plan_store import session_work_plan_store  # noqa: E402

SESSION = str(uuid.uuid4())
IDENTITY = "claude:" + SESSION
TOKEN = "t" * 48
CONFIG_VALUES = {"work_mode": True, "language": "ko", "current_provider": "cielairouter",
                 "providers": {"cielairouter": {"current_model": "stub-model", "custom_models": []}},
                 "work_parallel_host": {"token": TOKEN, "capability_ready": True}}
STATE = CONFIG
INSTANCE = CONFIG / "instance"
INSTANCE.mkdir(parents=True)
(INSTANCE / "compaction-scope.json").write_text(json.dumps({"runtime": "claude", "session_id": SESSION,
                                                            "epoch": "e1"}), encoding="utf-8")
facts: list[dict] = []


def fact(name, ok, detail=None):
    facts.append({"fact": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + ("" if detail is None else " :: " + json.dumps(detail, ensure_ascii=False)[:300]))


def load():
    return json.loads(json.dumps(CONFIG_VALUES))


def save(value):
    CONFIG_VALUES.clear()
    CONFIG_VALUES.update(json.loads(json.dumps(value)))


board_store = session_work_plan_store(STATE, IDENTITY)
_, ROOT_ID = board_store.transaction(lambda d: tree.set_plan(d, {"title": "Unranked goal", "children": [
    {"title": "phase", "children": [{"title": "task one"}, {"title": "task two"}]}]}, None))


class Observer:
    @staticmethod
    def snapshot(scope):
        return {}


def write_json(handler, payload, status=200):
    body = json.dumps(payload).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def write_text(handler, text, content_type="text/html", status=200, headers=None):
    body = text.encode() if isinstance(text, str) else text
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    for key, value in (headers or {}).items():
        handler.send_header(key, value)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


routes = build_work_http(STATE, INSTANCE, load, lambda cfg: ("cielairouter", cfg["providers"]["cielairouter"]),
                         lambda cfg: "alias", write_json, "e2e", "fp", "inst", Observer(),
                         save_config=save, write_text=write_text)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.endswith("/events"):
            body = b": ready\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not routes.get(self, path):
            self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if not routes.post(self, self.path.split("?", 1)[0], body):
            self.send_error(404)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % server.server_address[1]
Q = "?session_id=" + IDENTITY.replace(":", "%3A")


def rest(path, body=None, key=None, **params):
    data = None if body is None else json.dumps({"session_id": IDENTITY, **body}).encode()
    headers = {"Content-Type": "application/json", **({"Idempotency-Key": key} if key else {})}
    query = urllib.parse.urlencode({"session_id": IDENTITY, **params}) if body is None else ""
    url = BASE + "/ca/work/api/v1/" + path + ("?" + query if query else "")
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def delay_rows(view):
    return {row["key"]: row["value"] for row in view.get("settings", [])
            if row["key"].startswith("work_parallel_start_delay_")}


# --- 1. REST: defaults, then a fingerprinted update -----------------------------
status, view = rest("settings")
defaults = delay_rows(view)
fact("REST settings list the six delays at their defaults (P0 0 s ... P5 540 s)",
     status == 200 and defaults == {"work_parallel_start_delay_p0": 0, "work_parallel_start_delay_p1": 60,
                                    "work_parallel_start_delay_p2": 180, "work_parallel_start_delay_p3": 300,
                                    "work_parallel_start_delay_p4": 420, "work_parallel_start_delay_p5": 540}, defaults)
(OUT / "rest-settings-defaults.json").write_text(json.dumps(defaults, indent=2), encoding="utf-8")
status, updated = rest("commands/settings-update", {"key": "work_parallel_start_delay_p3", "value": "120",
                                                     "expected_settings_fingerprint": view["settings_fingerprint"]},
                       key="e2e-" + uuid.uuid4().hex)
status2, view2 = rest("settings")
fact("REST settings-update stores P3 = 120 s", status == 200 and delay_rows(view2)["work_parallel_start_delay_p3"] == 120
     and CONFIG_VALUES["work_parallel_start_delays"] == {"P3": 120}, {"status": status, "stored": CONFIG_VALUES.get("work_parallel_start_delays")})
status, bad = rest("commands/settings-update", {"key": "work_parallel_start_delay_p3", "value": "-1",
                                                 "expected_settings_fingerprint": view2["settings_fingerprint"]},
                   key="e2e-" + uuid.uuid4().hex)
fact("REST refuses a negative delay and names the range", status == 422 and "0 to 3600" in (bad.get("message") or ""),
     bad.get("message"))

# --- 2. ctl work set / get -------------------------------------------------------
from ciel_runtime_support.work_settings_cli import command as ctl_command  # noqa: E402
import ciel_runtime_support.work_ctl as work_ctl  # noqa: E402
work_ctl.state_dir = lambda: STATE


def ctl(action, key=None, value=None, **extra):
    base = dict(action=action, key=key, value=value, json=False, session=None, confirm=False, expected_version=None,
                expected_finalization_version=None, preview_digest=None, attempt_ref=None,
                expected_settings_fingerprint=None, revision=None, clear_wait=[], activate=False, operation_id=None)
    base.update(extra)
    lines = []
    try:
        ctl_command(load, save, lines.append, error_output=lines.append)(argparse.Namespace(**base))
        code = 0
    except SystemExit as stop:
        code = stop.code
    return code, lines


code, lines = ctl("set", "work_parallel_start_delay_p1", "30")
code2, got = ctl("get", "work_parallel_start_delay_p1")
fact("ctl work set/get changes and reads P1 = 30 s", code in (0, None) and code2 in (0, None)
     and CONFIG_VALUES["work_parallel_start_delays"].get("P1") == 30 and any("30" in line for line in got),
     {"set": lines[-2:], "get": got[-2:]})
(OUT / "ctl.txt").write_text("\n".join(lines + ["---"] + got) + "\n", encoding="utf-8")

# --- 3. prelaunch menu ------------------------------------------------------------
from ciel_runtime_support.work_settings_menu import apply as menu_apply, choices, panel_rows  # noqa: E402
labels, keys = panel_rows(load())
row = next((label for label, key in zip(labels, keys) if key == "work_parallel_start_delay_p5"), None)
choice_labels, choice_values = choices(load(), "work_parallel_start_delay_p5")
shown = menu_apply(load(), "work_parallel_start_delay_p5", "600", save)
fact("menu lists P5's delay, offers presets and saves 600 s",
     row is not None and "540" in row and "300" in choice_values
     and CONFIG_VALUES["work_parallel_start_delays"].get("P5") == 600, {"row": row, "values": choice_values, "shown": shown})
(OUT / "menu.txt").write_text(json.dumps({"row": row, "choices": choice_labels, "applied": shown},
                                         ensure_ascii=False, indent=2), encoding="utf-8")

# --- 4. MCP work_live_settings ---------------------------------------------------
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool  # noqa: E402
reply = dispatch_work_tool(1, "work_live_settings", {"key": "work_parallel_start_delay_p2", "value": "90",
                                                     "session_id": IDENTITY, "_host": {"token": TOKEN}},
                           load_config=load, state_dir=STATE, save_config=save,
                           respond=lambda _id, text, error=False: {"text": text, "error": error})
fact("MCP work_live_settings stores P2 = 90 s", not reply["error"]
     and CONFIG_VALUES["work_parallel_start_delays"].get("P2") == 90, reply["text"][:200])

# --- 5. router reservation carries the configured delay -------------------------
from ciel_runtime_support import work_parallel_mcp as m  # noqa: E402
from ciel_runtime_support.work_parallel import WorkParallelStore  # noqa: E402
store = WorkParallelStore(CONFIG / "e2e-ledger.json")
board_store.transaction(lambda d: tree.set_phase(d, tree.PHASE_EXECUTING, ROOT_ID))
with patch.object(m, "ledger", return_value=store):
    reserved = json.loads(m.run("work_parallel_event", {"event": "reserve_next", "expected_version": 0,
                                                        "_host": {"token": TOKEN, "fork": True,
                                                                  "dispatch_name": "work-e2e-1"},
                                                        "session_id": IDENTITY},
                                board_store, IDENTITY, load(), save))
fact("an unranked goal reserves as P3 and names the stored P3 delay (120 s)",
     reserved.get("priority") == "P3" and reserved.get("start_delay_seconds") == 120,
     {k: reserved.get(k) for k in ("lease_id", "item_id", "priority", "start_delay_seconds")})
(OUT / "reservation.json").write_text(json.dumps({k: reserved.get(k) for k in (
    "lease_id", "item_id", "priority", "role", "start_delay_seconds")}, indent=2), encoding="utf-8")


# --- 6. web console Settings tab --------------------------------------------------
def shoot(name, width):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        page = browser.new_page(viewport={"width": width, "height": 1400})
        page.goto(BASE + "/ca/work/ui" + Q)
        page.get_by_role("tab", name="Settings").click()
        label = page.get_by_text("Work P3 포크 시작 대기 (초)")
        label.first.wait_for(timeout=15000)
        label.first.scroll_into_view_if_needed()
        page.screenshot(path=str(OUT / (name + "-01-settings.png")), full_page=False)
        control = label.first.locator("xpath=ancestor::div[contains(@class,'settings-row')][1]").locator("input, select").first
        before = control.input_value()
        control.fill("240")
        control.press("Enter")
        row = label.first.locator("xpath=ancestor::div[contains(@class,'settings-row')][1]")
        save_button = row.get_by_role("button")
        if save_button.count():
            save_button.first.click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / (name + "-02-saved.png")), full_page=False)
        browser.close()
        return before


before = shoot("web-desktop", 1280)
fact("web Settings shows P3 = 120 and saves 240 through the console",
     before == "120" and CONFIG_VALUES["work_parallel_start_delays"].get("P3") == 240,
     {"shown_before": before, "stored": CONFIG_VALUES.get("work_parallel_start_delays")})

(OUT / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2), encoding="utf-8")
server.shutdown()
print(json.dumps({"passed": sum(f["ok"] for f in facts), "failed": sum(not f["ok"] for f in facts)}))
