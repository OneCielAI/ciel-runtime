"""The Work board records when each fork was dispatched, due and really started.

User requirement 2026-12-10: once a dispatched fork's priority start delay
applies, the board keeps the fork's actual start time for later reference.
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_fork_start_trace as trace
from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_plan_store import WorkPlanStore

from test_work_parallel_mcp import SCOPE, SECRET, _make_env


class HostFactBoard:
    """The fixture board with the real store's host_fact contract."""

    def __init__(self, board):
        self.board = board

    def read(self):
        return self.board

    def transaction(self, mutate, *, expected_version=None, host_fact=False):
        current = copy.deepcopy(self.board)
        if expected_version is not None and expected_version != current["version"]:
            raise Exception("the plan changed; call work_status and retry")
        working = copy.deepcopy(current)
        result = mutate(working)
        if working != current:
            if not host_fact:
                working["version"] = current["version"] + 1
            self.board.clear()
            self.board.update(working)
        return self.board, result


class ForkStartTraceStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fork-start-trace-"))
        self.store = WorkPlanStore(self.tmp / "work-plan.json")
        self.store.transaction(lambda doc: tree.set_plan(doc, {"title": "Goal", "children": [{"title": "Leaf"}]}))
        self.leaf = next(n["id"] for n in self.store.read()["nodes"] if n["parent_id"] is not None)

    def test_dispatch_start_and_release_are_recorded_without_a_plan_version_change(self):
        version = self.store.read()["version"]
        self.assertTrue(trace.record_dispatch(self.store, {"lease_id": "lease-a", "item_id": self.leaf, "priority": "P3",
                                                           "role": "worker", "start_delay_seconds": 300}, now=1000.0))
        self.assertTrue(trace.record_start(self.store, self.leaf, "lease-a", now=1301.0))
        trace.record_dispatch(self.store, {"lease_id": "lease-b", "item_id": self.leaf, "priority": "P3",
                                           "start_delay_seconds": 300}, now=2000.0)
        self.assertTrue(trace.record_release(self.store, self.leaf, "lease-b", now=2100.0))
        doc = WorkPlanStore(self.store.path).read()
        self.assertEqual(version, doc["version"])
        rows = next(n for n in doc["nodes"] if n["id"] == self.leaf)["fork_starts"]
        self.assertEqual([("lease-a", 1000.0, 1300.0, 1301.0, None), ("lease-b", 2000.0, 2300.0, None, 2100.0)],
                         [(r["lease_id"], r["dispatched_at"], r["scheduled_at"], r["started_at"], r["released_at"])
                          for r in rows])
        self.assertIn("started 1970-01-01T00:21:41Z (301 s after dispatch)", trace.describe(rows[0]))
        self.assertIn("released 1970-01-01T00:35:00Z without starting", trace.describe(rows[1]))

    def test_a_replayed_dispatch_and_a_second_start_do_not_rewrite_the_record(self):
        assignment = {"lease_id": "lease-a", "item_id": self.leaf, "priority": "P1", "start_delay_seconds": 60}
        trace.record_dispatch(self.store, assignment, now=10.0)
        self.assertFalse(trace.record_dispatch(self.store, assignment, now=20.0))
        trace.record_start(self.store, self.leaf, "lease-a", now=70.0)
        self.assertFalse(trace.record_start(self.store, self.leaf, "lease-a", now=99.0))
        rows = next(n for n in self.store.read()["nodes"] if n["id"] == self.leaf)["fork_starts"]
        self.assertEqual([(10.0, 70.0)], [(r["dispatched_at"], r["started_at"]) for r in rows])

    def test_only_the_newest_records_are_kept_and_malformed_rows_are_dropped(self):
        for index in range(trace.MAX_RECORDS + 3):
            trace.record_dispatch(self.store, {"lease_id": f"l{index}", "item_id": self.leaf, "priority": "P2",
                                               "start_delay_seconds": 0}, now=100.0 + index)
        rows = next(n for n in self.store.read()["nodes"] if n["id"] == self.leaf)["fork_starts"]
        self.assertEqual([f"l{i}" for i in range(3, trace.MAX_RECORDS + 3)], [r["lease_id"] for r in rows])
        self.assertEqual([], trace.normalize([{"lease_id": ""}, {"lease_id": "x"}, "bad", None]))
        self.assertEqual([], trace.normalize("not a list"))

    def test_a_host_fact_transaction_may_change_nothing_but_fork_start_records(self):
        def edit_title(doc):
            next(n for n in doc["nodes"] if n["id"] == self.leaf)["title"] = "changed"
        with self.assertRaises(tree.WorkPlanError):
            self.store.transaction(edit_title, host_fact=True)
        self.assertEqual("Leaf", next(n for n in self.store.read()["nodes"] if n["id"] == self.leaf)["title"])

    def test_the_session_board_store_the_router_uses_takes_host_facts(self):
        # Real-launcher E2E 2026-12-10: the router hands run() the per-session
        # WorkSessionStore, whose transaction did not pass host_fact on; the
        # record failed with a TypeError and the board stayed empty.
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        state = self.tmp / "state"
        board = session_work_plan_store(state, "claude:trace-session")
        board.transaction(lambda doc: tree.set_plan(doc, {"title": "Goal", "children": [{"title": "Leaf"}]}))
        leaf = next(n["id"] for n in board.read()["nodes"] if n["parent_id"] is not None)
        version = board.read()["version"]
        self.assertTrue(trace.record_dispatch(board, {"lease_id": "lease-s", "item_id": leaf, "priority": "P3",
                                                      "start_delay_seconds": 20}, now=50.0))
        self.assertTrue(trace.record_start(board, leaf, "lease-s", now=71.0))
        doc = session_work_plan_store(state, "claude:trace-session").read()
        self.assertEqual(version, doc["version"])
        [row] = next(n for n in doc["nodes"] if n["id"] == leaf)["fork_starts"]
        self.assertEqual((50.0, 70.0, 71.0), (row["dispatched_at"], row["scheduled_at"], row["started_at"]))

    def test_a_failing_board_never_blocks_the_caller(self):
        class Broken:
            def transaction(self, *_a, **_k):
                raise OSError("disk")
        logs = []
        self.assertFalse(trace.record_dispatch(Broken(), {"lease_id": "l", "item_id": "n1"},
                                               log=lambda level, message: logs.append(message)))
        self.assertTrue(any("work_fork_start_trace_failed" in line for line in logs), logs)


class ForkStartTraceDispatchTests(unittest.TestCase):
    """The router records the trace at reserve, bind and release."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fork-start-dispatch-"))
        self.store, self.board, self.config, _ = _make_env(self.tmp)
        self.host_board = HostFactBoard(self.board)

    def run_event(self, host, **args):
        args.setdefault("expected_version", self.store.read()["version"])
        args["_host"] = {"token": SECRET, **host}
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.run("work_parallel_event", args, self.host_board, SCOPE, self.config, None))

    def starts(self):
        return next(n for n in self.board["nodes"] if n["id"] == "n3").get("fork_starts", [])

    def test_reserve_then_bind_records_the_delay_and_the_real_start(self):
        version = self.board["version"]
        reserved = self.run_event({"fork": True, "dispatch_name": "work-n3"}, event="reserve", item_id="n3")
        self.assertEqual(60, reserved["start_delay_seconds"])
        [row] = self.starts()
        self.assertEqual((reserved["lease_id"], "P1", 60, None), (row["lease_id"], row["priority"],
                                                                  row["start_delay_seconds"], row["started_at"]))
        self.assertAlmostEqual(row["dispatched_at"] + 60, row["scheduled_at"], places=3)
        self.run_event({"host_id": "agent-1", "agent_name": "work-n3"}, event="bind", lease_id=reserved["lease_id"])
        [row] = self.starts()
        self.assertIsNotNone(row["started_at"])
        self.assertGreaterEqual(row["started_at"], row["dispatched_at"])
        self.assertEqual(version, self.board["version"])

    def test_a_released_reservation_is_recorded_as_never_started(self):
        reserved = self.run_event({"fork": True, "dispatch_name": "work-n3"}, event="reserve", item_id="n3")
        self.run_event({"proof": "paused before the start delay ended"}, event="release", lease_id=reserved["lease_id"])
        [row] = self.starts()
        self.assertIsNone(row["started_at"])
        self.assertIsNotNone(row["released_at"])


if __name__ == "__main__":
    unittest.main()
