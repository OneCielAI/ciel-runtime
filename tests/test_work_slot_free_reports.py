"""Authenticated reports are evidence, not execution-slot admissions."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_parallel import WorkParallelError
from test_work_parallel_mcp import _make_env


class SlotFreeReportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="slot-free-report-")
        self.addCleanup(temp.cleanup)
        self.store, self.board, self.config, self.call = _make_env(Path(temp.name))
        self.call("configure", {}, changes={"enabled": True, "priority_limits": {"P1": 1}})
        self.worker = self.call("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
        self.ident = self.worker["lease_id"]
        self.call("event", {"host_id": "agent-1", "agent_name": "work-fixture"}, event="bind", lease_id=self.ident)
        self.call("event", {"agent_id": "agent-1"}, event="question", lease_id=self.ident,
                  plan_version=7, evidence="original question")
        self.call("event", {"proof": "native waiting"}, event="wait", lease_id=self.ident)
        other = self.call("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        self.other_id = other["lease_id"]
        self.other = copy.deepcopy(self.store.read()["leases"][self.other_id])
        self.board["phase"] = "planning"
        self.board["nodes"][0].update(phase="planning", waiting_on="recorded dependency")

    def report(self, event, **changes):
        board = self.board
        class Board:
            def read(self):
                return board
        args = {"lease_id": self.ident, "worker_token": self.worker["worker_token"],
                "event": event, "evidence": "observed work evidence", **changes}
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.report(args, Board(), self.config))

    def assert_no_admission(self):
        self.assertEqual(self.other, self.store.read()["leases"][self.other_id])
        self.assertFalse(self.store.read()["leases"][self.ident]["slot"])
        self.assertEqual("recorded dependency", self.board["nodes"][0]["waiting_on"])
        self.assertEqual("planning", self.board["nodes"][0]["phase"])

    def test_question_from_parked_worker_records_new_evidence_without_slot(self):
        self.report("question", detail={"question": "follow-up after manual message",
                    "blocking_todos": ["n1"], "decision_needed": "choose next action"})
        self.assertEqual("waiting_input", self.store.read()["leases"][self.ident]["state"])
        coord = m.coordination(self.store).read()
        detail = coord["details"][coord["runs"][self.ident]["exit"]["digest"]]["body"]
        self.assertEqual("follow-up after manual message", detail["question"])
        self.assert_no_admission()

    def test_completion_from_parked_worker_submits_actual_evidence_without_slot(self):
        self.report("completion", artifact="a" * 64,
                    detail={"summary": "completed work", "coverage": [{"item_id": "n1", "verified": True}],
                            "verification": "checked actual output"})
        lease = self.store.read()["leases"][self.ident]
        self.assertEqual(("submitted", "a" * 64, "observed work evidence", None),
                         (lease["state"], lease["artifact"], lease["evidence"], lease["report_hash"]))
        coord = m.coordination(self.store).read()
        self.assertEqual("completion", coord["runs"][self.ident]["exit"]["kind"])
        self.assert_no_admission()
        with self.assertRaisesRegex(WorkParallelError, "invalid or revoked worker capability"):
            self.report("completion", artifact="a" * 64)

    def test_bad_token_writes_no_ledger_or_receipt(self):
        before = self.store.read()
        coordination_before = m.coordination(self.store).read()
        with self.assertRaises(WorkParallelError):
            self.report("completion", artifact="a" * 64, worker_token="wrong")
        self.assertEqual(before, self.store.read())
        self.assertEqual(coordination_before, m.coordination(self.store).read())

    def test_empty_evidence_and_a_path_artifact_are_delivered(self):
        # User 2026-12-18 ("차단하지말라고"): a report's shape never refuses it.
        result = self.report("completion", artifact="not-a-digest", evidence="")
        lease = self.store.read()["leases"][self.ident]
        self.assertEqual("submitted", lease["state"])
        self.assertRegex(lease["artifact"], "^[0-9a-f]{64}$")
        self.assertIn("artifact as sent: not-a-digest", lease["evidence"])
        self.assertTrue(result["notes"])
        self.assert_no_admission()

    def test_completion_workflow_verification_remains_required_before_writes(self):
        before = self.store.read()
        coordination_before = m.coordination(self.store).read()
        with patch("ciel_runtime_support.work_workflow_parallel.report_check",
                   side_effect=tree.WorkPlanError("workflow report refused: evidence hash mismatch")) as check:
            with self.assertRaisesRegex(WorkParallelError, "evidence hash mismatch"):
                self.report("completion", artifact="a" * 64)
        check.assert_called_once()
        self.assertEqual(before, self.store.read())
        self.assertEqual(coordination_before, m.coordination(self.store).read())

    def test_ledger_reports_accept_parked_state_without_running_transition(self):
        self.store.report_question(self.ident, plan_version=7, evidence="direct follow-up",
                                   expected_version=self.store.read()["version"])
        self.assertEqual("waiting_input", self.store.read()["leases"][self.ident]["state"])
        self.store.report_completion(self.ident, plan_version=7, artifact="b" * 64,
                                     evidence="direct completion", expected_version=self.store.read()["version"])
        self.assertEqual("submitted", self.store.read()["leases"][self.ident]["state"])
        self.assert_no_admission()


if __name__ == "__main__":
    unittest.main()
