"""Terminal lease rows are trimmed before work-parallel.json hits its byte cap.

Celly 2026-12-01: work-parallel.json reached 2,096,787 of 2,097,152 bytes with
1,064 terminal rows (done/unreported/orphaned) and no retention, so fork reports
and reserve calls failed with "byte limit". Temp directory only; no live runtime.
"""
import copy
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ciel_runtime_support import work_parallel as wp
from ciel_runtime_support.work_parallel import WorkParallelError, WorkParallelStore

DAY = 24 * 60 * 60


def lease_row(ident, *, state="done", item_id="n1", created_at, observed_at=None, filler=0):
    terminal = None
    cleanup = "verified cleanup " + ("x" * filler) if state == "done" else None
    evidence = ("e" * filler) or "recorded"
    if state in ("unreported", "orphaned"):
        terminal = {"reason": state, "observed_at": observed_at if observed_at is not None else created_at,
                    "proof": evidence[:500]}
    return {
        "id": ident, "scope": "claude:retention", "item_id": item_id, "priority": "P1",
        "created_at": created_at, "role": "worker", "mode": "fork", "plan_version": 1,
        "state": state, "host_id": "agent-" + ident, "slot": state == "running",
        "usage": 0.05 if state == "running" else 0,
        "artifact": ("a" * 64) if state in ("submitted", "done") else None,
        "rework": 0, "evidence": evidence[:500],
        "idle_proof": None if state == "running" else "idle",
        "cleanup_proof": cleanup[:500] if cleanup else None,
        "dispatch_name": None, "owner": None, "report_hash": None, "terminal": terminal,
    }


def candidate(item_id):
    return {"item_id": item_id, "priority": "P1", "created_at": 1000, "approved": True,
            "focused": False, "dependencies_done": True, "plan_version": 1,
            "usage": 0.05, "role": "worker", "mode": "fork"}


class LedgerRetentionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        self.path = self.dir / "work-parallel.json"
        self.now = time.time()

    def seed(self, leases, *, version=7):
        doc = {"schema": 1, "version": version, "policy": wp.default_policy(),
               "leases": {row["id"]: row for row in leases}, "launches": []}
        doc["policy"]["enabled"] = True
        wp.validate(doc)
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return WorkParallelStore(self.path)

    def near_cap_leases(self, *, count_recent=0, extra=(), cap=120_000):
        rows, index = list(extra), 0
        while True:
            ident = "old%05d" % index
            state = ("done", "orphaned", "unreported")[index % 3]
            row = lease_row(ident, state=state, item_id="item-" + ident,
                            created_at=self.now - 3 * DAY + index, filler=400)
            cand = rows + [row]
            doc = {"schema": 1, "version": 7, "policy": wp.default_policy(),
                   "leases": {r["id"]: r for r in cand}, "launches": []}
            if len(json.dumps(doc, ensure_ascii=False).encode("utf-8")) > cap - 1500:
                break
            rows, index = cand, index + 1
        for offset in range(count_recent):
            old = copy.deepcopy(rows[-1 - offset])
            old["created_at"] = self.now - 60 - offset
            if old["terminal"]:
                old["terminal"]["observed_at"] = self.now - 60 - offset
            rows[-1 - offset] = old
        return rows

    def test_write_near_byte_limit_trims_oldest_terminal_leases_to_target(self):
        rows = self.near_cap_leases(cap=120_000)
        store = self.seed(rows)
        cap = self.path.stat().st_size + 50
        with patch.object(wp, "MAX_BYTES", cap):
            doc, ident = store.reserve([candidate("fresh-item")], scope="claude:retention",
                                       expected_version=7, now=self.now)
        self.assertIn(ident, doc["leases"])
        self.assertLessEqual(self.path.stat().st_size, cap * 3 // 4)
        self.assertNotIn("old00000", doc["leases"])
        self.assertEqual(8, doc["version"])

    def test_recent_active_and_sidecar_referenced_leases_are_never_trimmed(self):
        active = lease_row("active01", state="waiting_input", item_id="open-1", created_at=self.now - 10 * DAY)
        protected_fin = lease_row("protfin1", state="done", item_id="fin-1", created_at=self.now - 10 * DAY, filler=400)
        protected_str = lease_row("protstr1", state="unreported", item_id="str-1", created_at=self.now - 10 * DAY, filler=400)
        protected_run = lease_row("protrun1", state="done", item_id="run-1", created_at=self.now - 10 * DAY, filler=400)
        protected_p0 = lease_row("protp001", state="done", item_id="p0-1", created_at=self.now - 10 * DAY, filler=400)
        rows = self.near_cap_leases(count_recent=2, extra=(active, protected_fin, protected_str, protected_run, protected_p0), cap=120_000)
        recent_ids = {rows[-1]["id"], rows[-2]["id"]}
        (self.dir / "work-parallel-finalization.json").write_text(json.dumps({
            "reviews": {"r1": {"lease_id": "protfin1", "state": "rework_ready", "replacement_lease_id": None}}
        }), encoding="utf-8")
        (self.dir / "work-parallel-stranded-v1.json").write_text(json.dumps({
            "rows": {"s1": {"lease_id": "protstr1", "state": "pending", "replacement_lease_id": None}}
        }), encoding="utf-8")
        (self.dir / "work-parallel-coordination.json").write_text(json.dumps({
            "runs": {"protrun1": {"lease_id": "protrun1"}}
        }), encoding="utf-8")
        (self.dir / "work-parallel-p0.json").write_text(json.dumps({
            "intents": {"i1": {"state": "reserved", "lease_id": "protp001", "predecessor_lease_id": None}}
        }), encoding="utf-8")
        store = self.seed(rows)
        cap = self.path.stat().st_size + 50
        with patch.object(wp, "MAX_BYTES", cap):
            doc, ident = store.reserve([candidate("fresh-item")], scope="claude:retention",
                                       expected_version=7, now=self.now)
        for keep in {"active01", "protfin1", "protstr1", "protrun1", "protp001", ident} | recent_ids:
            self.assertIn(keep, doc["leases"])
        self.assertLessEqual(self.path.stat().st_size, cap * 3 // 4)

    def test_unreadable_sidecar_refuses_trim_and_fails_closed(self):
        rows = self.near_cap_leases(cap=120_000)
        (self.dir / "work-parallel-finalization.json").write_text("{corrupt", encoding="utf-8")
        store = self.seed(rows)
        cap = self.path.stat().st_size + 50
        before = self.path.read_bytes()
        with patch.object(wp, "MAX_BYTES", cap):
            with self.assertRaisesRegex(WorkParallelError, "byte limit"):
                store.reserve([candidate("fresh-item")], scope="claude:retention",
                              expected_version=7, now=self.now)
        self.assertEqual(before, self.path.read_bytes())

    def test_all_recent_terminal_leases_still_fail_closed_with_byte_limit(self):
        rows = self.near_cap_leases(cap=40_000)
        for row in rows:
            row["created_at"] = self.now - 30
            if row["terminal"]:
                row["terminal"]["observed_at"] = self.now - 30
        store = self.seed(rows)
        cap = self.path.stat().st_size + 50
        before = self.path.read_bytes()
        with patch.object(wp, "MAX_BYTES", cap):
            with self.assertRaisesRegex(WorkParallelError, "byte limit"):
                store.reserve([candidate("fresh-item")], scope="claude:retention",
                              expected_version=7, now=self.now)
        self.assertEqual(before, self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
