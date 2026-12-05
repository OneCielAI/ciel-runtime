"""Isolated bounded-growth and space-reclaim measurement for Work/Side SQLite.

Seeds 250 completed Side receipts (~4 KiB each) plus 10 protected/pending rows,
measures DB/WAL/freelist bytes and elapsed time across maintenance archive,
archive purge, WAL checkpoint and incremental reclaim. Nothing touches the live
runtime.

usage: python measure_growth.py <repo root> <evidence dir>
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
for key in [k for k in os.environ if k.startswith("CIEL_RUNTIME_")]:
    del os.environ[key]
TEMP = Path(tempfile.mkdtemp(prefix="ciel-growth-measure-"))
os.environ["TEMP"] = os.environ["TMP"] = str(TEMP)
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = str(TEMP)
os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
sys.path.insert(0, str(ROOT))

from ciel_runtime_support import side_intake_processing, work_sqlite_store as storage  # noqa: E402
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox  # noqa: E402
from ciel_runtime_support.work_storage_application import WorkStorageApplication  # noqa: E402
from ciel_runtime_support.work_storage_maintenance import run as maintenance_run  # noqa: E402

STATE = TEMP / "ws"
CFG = TEMP / "cfg"
STATE.mkdir()
CFG.mkdir()
SID = "claude:growth-measure"
DB = storage.workspace_db_path(STATE)
inbox = SideIntakeInbox(STATE, SID)
inbox.migrate_storage(writers_quiesced=True)

now = time.time()
old_base = now - 60 * 86400
payload = "A" * 4000
t0 = time.monotonic()
for index in range(250):
    ts = old_base + index
    inbox.receive(f"completed-{index:04d} " + payload, f"evt-done-{index:04d}", route={"source_kind": "external_event"})
    claimed = side_intake_processing.claim(STATE, SID, "owner", now=ts)
    side_intake_processing.finish(STATE, SID, claimed["receipt_id"], claimed["generation"],
                                  {"action": "answer", "kind": "status", "summary": "done", "reply": "",
                                   "item_id": None, "delivery": "not_applicable", "handoff": "not_required"},
                                  now=ts + 0.5)
for index in range(10):
    inbox.receive(f"pending-{index:02d} " + payload, f"evt-open-{index:02d}")
seed_seconds = round(time.monotonic() - t0, 3)

app = WorkStorageApplication(STATE, CFG)
storage.write_policy(DB, {"completed_max_age_days": 30, "completed_max_count_per_store": 50,
                          "archive_max_age_days": 30, "archive_max_count": 100})

def snap(label):
    st = storage.stats(DB)
    return {
        "stage": label,
        "db_bytes": st["db_bytes"],
        "wal_bytes": st["wal_bytes"],
        "total_bytes": st["db_bytes"] + st["wal_bytes"],
        "freelist_bytes": st["freelist_bytes"],
        "auto_vacuum": st["auto_vacuum"],
        "stores": st["stores"],
        "archives": st["archives"],
    }

stages = [snap("after_seed_250_done_10_pending")]

# 1. Archive old completed receipts (all 250 are >30d old).
t1 = time.monotonic()
m1 = maintenance_run(STATE, CFG, dry_run=False, now=now)
m1_seconds = round(time.monotonic() - t1, 3)
stages.append(snap("after_first_maintenance_archive"))

# 2. 31 days later: purge expired archives (now all 250 archives are >30d old), then TRUNCATE + reclaim.
t2 = time.monotonic()
m2 = maintenance_run(STATE, CFG, dry_run=False, now=now + 31 * 86400)
m2_seconds = round(time.monotonic() - t2, 3)
stages.append(snap("after_archive_purge_and_auto_space"))

t3 = time.monotonic()
cp = app.execute("checkpoint", target="workspace", options={"mode": "TRUNCATE"}, confirmed=True)
rc = app.execute("reclaim", target="workspace", confirmed=True)
reclaim_seconds = round(time.monotonic() - t3, 3)
stages.append(snap("after_truncate_checkpoint_and_reclaim"))

pending_after = len(inbox.pending())
replay = inbox.receive("completed-0000 " + payload, "evt-done-0000", route={"source_kind": "external_event"})
integrity = app.execute("integrity", target="workspace")["results"]["workspace"]
peak_bytes = max(row["total_bytes"] for row in stages[:2])
final_bytes = stages[-1]["total_bytes"]

report = {
    "seed_seconds": seed_seconds,
    "archive_maintenance_seconds": m1_seconds,
    "purge_maintenance_seconds": m2_seconds,
    "checkpoint_reclaim_seconds": reclaim_seconds,
    "pending_preserved": pending_after == 10,
    "replay_fenced": bool(replay.get("duplicate") and replay.get("archived")),
    "integrity_ok": bool(integrity.get("ok")),
    "peak_total_bytes": peak_bytes,
    "final_total_bytes": final_bytes,
    "bytes_reclaimed_from_peak": peak_bytes - final_bytes,
    "reclaimed_over_half": final_bytes < peak_bytes * 0.5,
    "m1_side": m1["side"],
    "m2_archives": m2["archives"],
    "stages": stages,
}
(OUT / "growth-measurement.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: report[k] for k in ("seed_seconds", "archive_maintenance_seconds", "purge_maintenance_seconds",
                                         "checkpoint_reclaim_seconds", "pending_preserved", "replay_fenced",
                                         "integrity_ok", "peak_total_bytes", "final_total_bytes",
                                         "bytes_reclaimed_from_peak", "reclaimed_over_half")}, ensure_ascii=False))
if not (report["pending_preserved"] and report["replay_fenced"] and report["integrity_ok"] and report["reclaimed_over_half"]):
    sys.exit(1)
