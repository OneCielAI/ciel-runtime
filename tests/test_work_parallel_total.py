"""The session's P1–P5 forks together (work_parallel_total, user 2026-12-11).

P0 is never limited; P1–P5 keep their own limits and a Work setting caps them
together (default 2); where fewer slots are free than items wait, the higher
priority runs first.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_parallel_total as total
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_parallel import WorkParallelError, WorkParallelStore, rework_admission
from ciel_runtime_support.work_parallel_diagnosis import diagnose
from ciel_runtime_support.work_wait_schedule import held_out


def candidate(name, priority="P2"):
    return dict(item_id=name, priority=priority, created_at=10, approved=True, focused=False,
                dependencies_done=True, plan_version=7, usage=.05, role="worker", mode="fork")


class TotalSettingTests(unittest.TestCase):
    def test_default_is_two_and_values_are_bounded(self):
        self.assertEqual(2, total.limit(None))
        self.assertEqual(2, total.limit({}))
        self.assertEqual(5, total.limit({total.KEY: 5}))
        for bad in (0, 81, "3", True, 2.5):
            self.assertEqual(2, total.limit({total.KEY: bad}), bad)
        config = {}
        total.set_value(config, total.KEY, "4")
        self.assertEqual({total.KEY: 4}, config)
        total.set_value(config, total.KEY, "default")
        self.assertEqual({}, config)
        for bad in ("0", "81", "two"):
            with self.assertRaisesRegex(ValueError, "whole number from 1 to 80"):
                total.set_value({}, total.KEY, bad)

    def test_refusal_names_the_use(self):
        self.assertEqual("", total.refusal(dict(P1=1, P2=0, P3=0, P4=0, P5=0), 2))
        self.assertEqual("total P1-P5 fork capacity reached (2/2)",
                         total.refusal(dict(P1=1, P2=0, P3=1, P4=0, P5=0), 2))
        self.assertEqual("", total.refusal(dict(P1=5, P2=0, P3=0, P4=0, P5=0), None))


class TotalAdmissionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "parallel.json"
        seed = WorkParallelStore(self.path)
        seed.configure(dict(launches_per_minute=60), capability_ready=True, expected_version=0)

    def store(self, total_limit):
        return WorkParallelStore(self.path, total_limit=total_limit)

    def reserve(self, store, rows, scope="claude:A"):
        return store.reserve(rows, scope=scope, now=100, expected_version=store.read()["version"])

    def test_total_caps_every_priority_together_and_each_limit_still_applies(self):
        store = self.store(2)
        self.reserve(store, [candidate("a", "P1")])
        self.reserve(store, [candidate("b", "P3")])
        # P2 has 3 own slots free, but the session's P1–P5 total is in use.
        with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(2/2\)"):
            self.reserve(store, [candidate("c", "P2")])
        # Another session has its own total.
        self.reserve(store, [candidate("d", "P2")], scope="claude:B")
        # Without the router's setting (ledger tools) no total applies.
        self.reserve(self.store(None), [candidate("e", "P2")])
        with self.assertRaisesRegex(WorkParallelError, r"capacity reached for P3 \(1/1\)"):
            self.reserve(self.store(10), [candidate("f", "P3")])

    def test_one_free_slot_goes_to_the_higher_priority_queued_later(self):
        # A P5 goal was queued first, a P1 goal later; one slot of the total is free.
        nodes = [{"id": "g5", "parent_id": None, "title": "P5 goal", "phase": "executing", "status": "pending",
                  "updated_at": 1, "created_at": 1.0, "priority": "P5", "note": ""},
                 {"id": "a5", "parent_id": "g5", "title": "p5 step", "status": "pending",
                  "updated_at": 2, "created_at": 2.0},
                 {"id": "g1", "parent_id": None, "title": "P1 goal", "phase": "executing", "status": "pending",
                  "updated_at": 3, "created_at": 3.0, "priority": "P1", "note": ""},
                 {"id": "a1", "parent_id": "g1", "title": "p1 step", "status": "pending",
                  "updated_at": 4, "created_at": 4.0}]
        board = {"version": 3, "phase": "executing", "active_root": "g5", "focus_ids": [], "nodes": nodes,
                 "queue": ["g5", "g1"]}
        rows = tree.runnable_leaves(board)
        self.assertEqual(["P1", "P5"], [row["priority"] for row in rows])
        store = self.store(2)
        self.reserve(store, [candidate("running", "P2")])
        d, ident = self.reserve(store, [candidate(row["item_id"], row["priority"]) for row in rows])
        self.assertEqual("P1", d["leases"][ident]["priority"])
        with self.assertRaisesRegex(WorkParallelError, "total P1-P5"):
            self.reserve(store, [candidate(row["item_id"], row["priority"]) for row in rows[1:]])

    def test_p0_leases_are_not_counted_toward_the_total(self):
        store = self.store(1)
        d, p0_lease = self.reserve(self.store(None), [candidate("p0-item", "P1")])
        with patch("ciel_runtime_support.work_parallel._p0_active_lease_ids", return_value={p0_lease}):
            d, ident = self.reserve(store, [candidate("normal", "P2")])
            self.assertIn(ident, d["leases"])
            with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(1/1\)"):
                self.reserve(store, [candidate("next", "P2")])

    def test_rework_admission_waits_for_the_total(self):
        store = self.store(None)
        d, done = self.reserve(store, [candidate("old", "P2")])
        lease = store.read()["leases"][done]
        lease_doc = store.read()
        lease_doc["leases"][done].update(state="submitted", slot=False, host_id="agent-1", artifact="a" * 64)
        self.reserve(store, [candidate("x", "P1")])
        self.reserve(store, [candidate("y", "P3")])
        lease_doc["leases"].update({k: v for k, v in store.read()["leases"].items() if k != done})
        code, message = rework_admission(lease_doc, done, now=200, total_limit=2)
        self.assertEqual(("capacity", "total P1-P5 fork capacity reached (2/2); rework waits for admission"),
                         (code, message))
        self.assertEqual("", rework_admission(lease_doc, done, now=200, total_limit=3)[0], lease)

    def test_holds_keep_a_slot_of_the_total(self):
        rows = [{"item_id": "n9", "priority": "P3"}]
        counts = dict(P1=1, P2=0, P3=0, P4=0, P5=0)
        limits = dict(P1=5, P2=3, P3=1, P4=1, P5=1)
        self.assertEqual(([], ["P2"]), held_out(rows, {"P2": 1}, counts, limits, 2))
        self.assertEqual((rows, []), held_out(rows, {"P2": 1}, counts, limits, 3))
        self.assertEqual((rows, []), held_out(rows, {}, counts, limits, 2))

    def test_priority_blocked_hold_does_not_waste_another_priority_total_slot(self):
        rows = [{"item_id": "n9", "priority": "P3"}]
        counts = dict(P1=1, P2=0, P3=0, P4=0, P5=0)
        limits = dict(P1=1, P2=0, P3=1, P4=1, P5=1)
        # Neither parked worker can reacquire its own priority's slot. Their
        # holds must not monopolize the free global slot usable by P3.
        self.assertEqual((rows, []), held_out(rows, {"P1": 1, "P2": 1}, counts, limits, 2))

    def test_diagnosis_names_the_total(self):
        store = self.store(2)
        self.reserve(store, [candidate("a", "P1")])
        self.reserve(store, [candidate("b", "P1")])
        result = diagnose(store.read(), None, "claude:A", now=100, max_leases=100, bounded_open=2, total_limit=2)
        self.assertEqual({"limit": 2, "active": 2, "held_for_parked": 0, "free": 0}, result["total"])
        self.assertTrue(result["summary"].startswith("P1-P5 total 2/2 · "), result["summary"])
        p1 = next(row for row in result["rows"] if row["priority"] == "P1")
        self.assertEqual(0, p1["free"])
        self.assertTrue(p1["total_full"])




class DelayedSlotPreemptionTests(unittest.TestCase):
    """User 2026-12-11: a higher priority that comes later takes the slot of a
    lower-priority reservation whose fork still waits out its start delay."""

    OWNER = {"session_pid": 41, "identity": "claude:A"}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "parallel.json"
        seed = WorkParallelStore(self.path)
        seed.configure(dict(launches_per_minute=60, priority_limits={k: 5 for k in ("P1", "P2", "P3", "P4", "P5")}),
                       capability_ready=True, expected_version=0)
        self.store = WorkParallelStore(self.path, total_limit=2)

    def reserve(self, rows, *, offered=None, owner=OWNER, out=None, scope="claude:A"):
        return self.store.reserve(rows, scope=scope, now=100, owner=owner, preemptible=offered,
                                  preempted=out, expected_version=self.store.read()["version"])

    def test_a_later_p1_takes_the_delayed_p5_slot_and_the_p5_item_stays_queued(self):
        _, p3 = self.reserve([candidate("p3", "P3")])
        _, p5 = self.reserve([candidate("p5", "P5")])
        out = []
        d, p1 = self.reserve([candidate("p1", "P1")], offered=[p5], out=out)
        self.assertEqual([{"id": p5, "item_id": "p5", "priority": "P5", "scope": "claude:A"}], out)
        self.assertNotIn(p5, d["leases"])
        self.assertEqual({p3, p1}, set(d["leases"]))
        self.assertEqual("P1", d["leases"][p1]["priority"])

    def test_without_an_offer_or_a_lower_priority_nothing_is_taken(self):
        _, p3 = self.reserve([candidate("p3", "P3")])
        _, p5 = self.reserve([candidate("p5", "P5")])
        # The host did not offer it (started or starting): the total holds.
        with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(2/2\)"):
            self.reserve([candidate("p1", "P1")], offered=[])
        # Equal priority never takes a slot.
        with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(2/2\)"):
            self.reserve([candidate("p5b", "P5")], offered=[p5])
        # Another process's reservation is not this host's to give.
        with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(2/2\)"):
            self.reserve([candidate("p1", "P1")], offered=[p5], owner={"session_pid": 77, "identity": "claude:A"})
        # A started fork (bound) is never taken.
        self.store.bind(p5, "agent-5", expected_version=self.store.read()["version"])
        with self.assertRaisesRegex(WorkParallelError, r"total P1-P5 fork capacity reached \(2/2\)"):
            self.reserve([candidate("p1", "P1")], offered=[p5])
        self.assertEqual({p3, p5}, set(self.store.read()["leases"]))

    def test_the_lowest_offered_priority_yields_and_other_sessions_are_untouched(self):
        _, p3 = self.reserve([candidate("p3", "P3")])
        _, p4 = self.reserve([candidate("p4", "P4")])
        _, other = self.reserve([candidate("x5", "P5")], scope="claude:B",
                                owner={"session_pid": 41, "identity": "claude:B"})
        out = []
        d, p2 = self.reserve([candidate("p2", "P2")], offered=[p3, p4, other], out=out)
        self.assertEqual([p4], [row["id"] for row in out])
        self.assertEqual({p3, p2, other}, set(d["leases"]))


if __name__ == "__main__":
    unittest.main()
