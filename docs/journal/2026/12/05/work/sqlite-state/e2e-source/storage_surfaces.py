"""Owned five-surface check of the Work/Side SQLite storage management.

Real code paths in a fresh isolated CIEL_RUNTIME_CONFIG_DIR (config, state and
instance all under one temp root, as CIEL_RUNTIME_TEST_ISOLATED does): the Work
HTTP routes and web console over a socket (Chromium desktop and 390 px), REST,
ciel-runtimectl ``work`` in-process, the router MCP tool and the prelaunch menu.
Nothing touches the live runtime and no provider is called.

usage: python storage_surfaces.py <repo root> <evidence dir>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
for key in [k for k in os.environ if k.startswith("CIEL_RUNTIME_")]:
    del os.environ[key]
CONFIG = Path(tempfile.mkdtemp(prefix="ciel-storage-e2e-"))
os.environ["TEMP"] = os.environ["TMP"] = str(CONFIG)
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG)
os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
sys.path.insert(0, str(ROOT))

from ciel_runtime_support import work_plan_tree as tree  # noqa: E402
from ciel_runtime_support.work_http_runtime import build_work_http  # noqa: E402
from ciel_runtime_support.work_plan_store import session_work_plan_store  # noqa: E402

SESSION = str(uuid.uuid4())
IDENTITY = "claude:" + SESSION
CONFIG_VALUES = {"work_mode": True, "language": "ko", "current_provider": "cielairouter",
                 "providers": {"cielairouter": {"current_model": "_Walkie_Opus55", "custom_models": []}}}
# With TEST_ISOLATED runtime_paths treats CONFIG_DIR as the workspace state dir,
# so the router, ctl, MCP and menu all resolve the same workspace DB.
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


# --- seed: a Work board and two Side receipts (one completed 100 days ago) ------
board_store = session_work_plan_store(STATE, IDENTITY)
_, ROOT_ID = board_store.transaction(lambda d: tree.set_plan(d, {"title": "SQLite storage cutover", "priority": "P2",
                                                                  "children": [{"title": "verify surfaces"}]}, None))
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox  # noqa: E402
from ciel_runtime_support import side_intake_processing  # noqa: E402
inbox = SideIntakeInbox(STATE, IDENTITY)
OLD_TS = time.time() - 100 * 86400
inbox.receive('old completed event', 'evt-old', route={'source_kind': 'external_event'})
claimed = side_intake_processing.claim(STATE, IDENTITY, 'owner', now=OLD_TS)
side_intake_processing.finish(STATE, IDENTITY, claimed['receipt_id'], claimed['generation'],
                              {'action': 'answer', 'kind': 'status', 'summary': 's', 'reply': '',
                               'item_id': None, 'delivery': 'not_applicable', 'handoff': 'not_required'},
                              now=OLD_TS + 1)
OLD_RECEIPT = claimed['receipt_id']
PENDING_RECEIPT = inbox.receive('still pending message', 'evt-pending')['receipt_id']

# --- HTTP surface (REST + web console), as the router serves it -----------------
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


def manage(action, target="workspace", options=None, confirmed=False, key=None):
    body = {"action": action, "target": target, "options": options or {}}
    if confirmed:
        body["confirmed"] = True
    return rest("commands/storage-manage", body, key=key or ("e2e-" + uuid.uuid4().hex))


# --- 1. migration is fenced by any other live router ---------------------------
blocker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
try:
    folder = CONFIG / "router-instances" / "other-router"
    folder.mkdir(parents=True)
    (folder / "router.pid").write_text(str(blocker.pid), encoding="utf-8")
    status, preview = rest("storage", action="migration-preview")
    blocked = (preview.get("results") or {}).get("blocked_by_live_routers") or []
    fact("migration preview names the other live router", status == 200 and any(r.get("pid") == blocker.pid for r in blocked),
         blocked)
    status, refused = manage("migration-apply", confirmed=True)
    message = refused.get("message") or ""
    tools = [tool.get("tool") for tool in ((refused.get("diagnostic") or {}).get("recovery_tools") or [])]
    fact("migration apply is refused while another router runs, with recovery tools",
         status == 422 and message.startswith("migration_blocked:") and tools == ["work_storage", "work_storage"],
         {"status": status, "message": message[:120], "tools": tools})
    (folder / "router.pid").unlink()
    folder.rmdir()
finally:
    blocker.terminate()
    blocker.wait(timeout=10)
fact("refused migration created no database", not (STATE / "work-state.db").exists() and not (CONFIG / "work-parallel.db").exists(),
     sorted(p.name for p in CONFIG.glob("*.db")))

# --- 2. ciel-runtimectl work: apply the cutover, then read it -------------------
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


code, lines = ctl("storage-manage", "checkpoint", "workspace", session=IDENTITY)
fact("ctl refuses a write without --confirm and says how to confirm", code == 3
     and any("--confirm" in line for line in lines), lines[-1:])
code, lines = ctl("storage-manage", "migration-apply", None, confirm=True, session=IDENTITY)
fact("ctl migration-apply imports the board and the Side mailbox", code == 0
     and any("side_inbox:" + IDENTITY in line or "board:" in line for line in lines), lines[:3])
(OUT / "ctl-migration.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
code, lines = ctl("storage", None, session=IDENTITY)
fact("ctl storage status lists the SQLite stores", code == 0 and any("boards" in line for line in lines)
     and any("side_receipts" in line for line in lines), lines[:3])
(OUT / "ctl-status.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
code, lines = ctl("storage", "integrity", session=IDENTITY)
fact("ctl integrity reports ok", code == 0 and any('"ok": true' in line for line in lines), lines[:3])

# --- 3. REST reads, refusals and one confirmed write ---------------------------
status, status_view = rest("storage", action="status", target="all")
results = status_view.get("results") or {}
fact("REST status reports both databases as SQLite WAL files",
     status == 200 and results["workspace"]["exists"] and results["device"]["exists"]
     and results["workspace"]["journal_mode"].lower() == "wal", {k: (v.get("exists"), v.get("journal_mode"))
                                                                  for k, v in results.items()})
(OUT / "rest-status.json").write_text(json.dumps(status_view, ensure_ascii=False, indent=2), encoding="utf-8")
status, integrity = rest("storage", action="integrity", target="all")
fact("REST integrity passes on both databases", status == 200
     and all(v.get("ok") for v in (integrity.get("results") or {}).values()), integrity.get("results"))
status, rejected = rest("storage", action="backup")
fact("REST GET refuses a write action and names the write route",
     status == 422 and "storage-manage" in (rejected.get("message") or ""), rejected.get("message"))
status, refused = manage("checkpoint")
fact("REST write without confirmed is refused with the preview-then-confirm guidance",
     status == 422 and "confirmed=true" in (refused.get("message") or ""), refused.get("message"))
status, updated = manage("policy-update", target="all", options={"patch": {"completed_max_age_days": 14}},
                         confirmed=True)
fact("REST policy-update stores the patched retention window",
     status == 200 and updated["result"]["results"]["workspace"]["completed_max_age_days"] == 14,
     (updated.get("result") or {}).get("results", {}).get("workspace"))
status, bad = manage("policy-update", options={"patch": {"completed_max_age_days": 0}}, confirmed=True)
fact("a bad policy value is refused with its allowed range", status == 422 and "between 1 and 3650" in (bad.get("message") or ""),
     bad.get("message"))
status, maintenance = rest("storage", action="maintenance-preview")
side_rows = ((maintenance.get("results") or {}).get("side") or [{}])[0]
fact("maintenance preview counts the one old completed receipt and keeps the pending one",
     status == 200 and maintenance["results"]["dry_run"] is True and side_rows.get("candidates") == 1
     and (maintenance["results"].get("archives") or {}), side_rows)

# --- 4. router MCP tool (work_storage) -----------------------------------------
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool  # noqa: E402


def mcp(**args):
    result = dispatch_work_tool(1, "work_storage", {**args, "session_id": IDENTITY}, load_config=load,
                                state_dir=STATE, save_config=save,
                                respond=lambda _id, text, error=False: {"text": text, "error": error})
    return result


reply = mcp(action="status", target="all")
fact("MCP work_storage status reads the stores", not reply["error"] and "side_receipts" in reply["text"], reply["text"][:150])
reply = mcp(action="reclaim", target="workspace")
fact("MCP write without confirmed is refused with a recovery tool line",
     reply["error"] and "confirmed=true" in reply["text"] and "Recovery tool: work_storage" in reply["text"],
     reply["text"][:300])
reply = mcp(action="reclaim", target="workspace", confirmed=True)
fact("MCP confirmed reclaim answers with the reclaim facts", not reply["error"] and '"reclaimed_bytes"' in reply["text"],
     reply["text"][:200])
(OUT / "mcp-storage.txt").write_text(reply["text"], encoding="utf-8")

# --- 5. prelaunch menu rows apply through the same application -----------------
from ciel_runtime_support.work_settings_menu import apply as menu_apply, choices  # noqa: E402
labels, values = choices(load(), "__storage__")
fact("menu exposes every read and confirmed write", {"migration-preview", "confirm:migration-apply",
                                                     "confirm:maintenance-apply", "confirm:backup"} <= set(values),
     values)
shown = menu_apply(load(), "__storage__", "migration-preview", save)
fact("menu migration-preview runs the same application", '"dry_run": true' in shown, shown[:160])
shown = menu_apply(load(), "__storage__", "confirm:checkpoint", save)
fact("menu confirmed checkpoint runs", '"checkpointed_frames"' in shown, shown[:160])


# --- 6. web console in Chromium (desktop and 390 px) ---------------------------
def shoot(name, width):
    from playwright.sync_api import sync_playwright
    shots = []

    def snap(page, suffix):
        path = OUT / (name + "-" + suffix + ".png")
        page.screenshot(path=str(path), full_page=False)
        shots.append(path.name)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        page = browser.new_page(viewport={"width": width, "height": 1100})
        page.goto(BASE + "/ca/work/ui" + Q)
        page.get_by_role("tab", name="Storage").click()
        page.get_by_text("Work / Side SQLite storage").wait_for(timeout=15000)
        panel = page.locator("#panel-storage")
        panel.locator('dd[data-key="stores.boards.rows"]').first.wait_for(timeout=15000)
        snap(page, "01-status")
        page.get_by_role("button", name="Integrity check").click()
        panel.locator('dd[data-key="messages.1"]', has_text="ok").first.wait_for(timeout=15000)
        snap(page, "02-integrity")
        page.get_by_role("button", name="Preview cleanup").click()
        panel.locator('dd[data-key="dry_run"]', has_text="true").wait_for(timeout=15000)
        snap(page, "03-cleanup-preview")
        if name == "web-desktop":
            page.get_by_role("button", name="Apply cleanup").click()
            page.get_by_role("dialog").wait_for(timeout=5000)
            snap(page, "04-confirm")
            page.locator("#confirm-accept").click()
            panel.locator('dd[data-key="side.1.archived"]', has_text="1").wait_for(timeout=20000)
            snap(page, "05-applied")
            page.get_by_role("button", name="Back up now").click()
            page.get_by_role("dialog").wait_for(timeout=5000)
            page.locator("#confirm-accept").click()
            panel.locator('dd[data-key="backup_dir"]', has_text="work-storage-backups").first.wait_for(timeout=20000)
            snap(page, "06-backup")
        page.get_by_role("button", name="Backups").click()
        panel.locator('dd[data-key="1.name"]', has_text="work-sqlite-").first.wait_for(timeout=15000)
        snap(page, "07-backups")
        if name == "web-desktop":
            page.get_by_role("button", name="Archived records").click()
            panel.locator('dd[data-key="count"]').first.wait_for(timeout=15000)
            panel.locator('dd[data-key="items.1.record_key"]', has_text=OLD_RECEIPT).wait_for(timeout=15000)
            archive_id = panel.locator('dd[data-key="items.1.archive_id"]').first.inner_text().strip()
            snap(page, "08-archives")
            page.locator("#storage-archive-id").fill(archive_id)
            page.locator("#storage-archive-target").select_option("workspace")
            page.get_by_role("button", name="Open archived record").click()
            panel.locator('dd[data-key="body.text"]', has_text="old completed event").wait_for(timeout=15000)
            snap(page, "09-archive-record")
            # A refused read shows the unchanged message plus the managed recovery steps.
            page.locator("#storage-archive-target").select_option("workspace")
            page.locator("#storage-archive-id").fill("999999")
            page.get_by_role("button", name="Open archived record").click()
            toast = page.locator("#toasts .toast.error").last
            toast.wait_for(timeout=15000)
            refusal = toast.inner_text()
            snap(page, "10-refusal-guidance")
        else:
            refusal = ""
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
        text = page.locator("#panel-storage").inner_text()
        browser.close()
    return shots, overflow, text, refusal


shots, overflow, text, refusal = shoot("web-desktop", 1280)
fact("web Storage tab drives status, integrity, cleanup, confirmation, backup and archives",
     len(shots) == 10 and "Work / Side SQLite storage" in text and not overflow, shots)
fact("web opens the archived receipt with its original text", "old completed event" in text, text[:200])
fact("web refusal toast shows the message and the managed recovery steps",
     refusal.startswith("archive_id 999999 not found in workspace") and "confirmed=true" in refusal, refusal[:300])
shots390, overflow390, _, _ = shoot("web-390", 390)
fact("web 390px shows the Storage tab without horizontal scroll", len(shots390) == 4 and not overflow390,
     {"shots": len(shots390), "overflow": overflow390})

# --- 6b. archives over REST, MCP and the menu ------------------------------------
status, listed = rest("storage", action="archives", target="workspace")
items = ((listed.get("results") or {}).get("workspace") or {}).get("items") or []
fact("REST archives lists this conversation's archived receipt without bodies",
     status == 200 and [row["record_key"] for row in items] == [OLD_RECEIPT] and "body" not in items[0], items)
ARCHIVE_ID = items[0]["archive_id"] if items else 0
status, opened = rest("storage", action="archive-get", target="workspace", archive_id=str(ARCHIVE_ID))
body = ((opened.get("results") or {}).get("workspace") or {}).get("body") or {}
fact("REST archive-get returns the redacted archived receipt", status == 200 and body.get("text") == "old completed event"
     and "route" not in body, sorted(body)[:12])
status, refused = rest("storage", action="archive-get", target="workspace", archive_id="999999")
fact("REST refused archive-get carries diagnostic recovery tools",
     status == 422 and [t["tool"] for t in (refused.get("diagnostic") or {}).get("recovery_tools", [])]
     == ["work_storage", "work_storage"], refused.get("diagnostic"))
reply = mcp(action="archives", target="workspace")
fact("MCP archives lists the same record", not reply["error"] and OLD_RECEIPT in reply["text"], reply["text"][:160])
other = dispatch_work_tool(1, "work_storage", {"action": "archive-get", "target": "workspace",
                                               "options": {"archive_id": ARCHIVE_ID},
                                               "session_id": "claude:" + str(uuid.uuid4())},
                           load_config=load, state_dir=STATE, save_config=save,
                           respond=lambda _id, text, error=False: {"text": text, "error": error})
fact("another conversation cannot read this archive and is told why",
     other["error"] and "another conversation" in other["text"] and "Recovery tool: work_storage" in other["text"],
     other["text"][:300])
shown = menu_apply(load(), "__storage__", "archive-get:workspace:" + str(ARCHIVE_ID), save)
fact("menu opens the archived record as workspace operator", "old completed event" in shown, shown[:160])
(OUT / "rest-archive-get.json").write_text(json.dumps(opened, ensure_ascii=False, indent=2), encoding="utf-8")

# --- 7. the archived receipt is fenced and the open one is kept -----------------
fact("the completed receipt left the mailbox", inbox._load(OLD_RECEIPT) is None, OLD_RECEIPT)
fact("the pending receipt is still pending", [row['receipt_id'] for row in inbox.pending()] == [PENDING_RECEIPT],
     PENDING_RECEIPT)
replay = inbox.receive('old completed event', 'evt-old', route={'source_kind': 'external_event'})
fact("a replayed old event is detected as an archived duplicate", replay['duplicate'] and replay['archived'], replay)
status, after = rest("storage", action="status", target="workspace")
archives = (after.get("results") or {}).get("workspace", {}).get("archives") or {}
fact("the archive table holds the retained receipt", archives.get("count", 0) >= 1, archives)

server.shutdown()
(OUT / "surfaces-result.json").write_text(json.dumps({"facts": facts, "passed": all(f["ok"] for f in facts)},
                                                     ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"passed": all(f["ok"] for f in facts), "failed": [f["fact"] for f in facts if not f["ok"]]},
                 ensure_ascii=False))
