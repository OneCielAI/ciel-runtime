"""A prose handoff is a report, not a claim of verified completion."""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ciel_runtime_support.work_parallel_receipts import (
    WorkCoordinationStore, normalize_worker_handoff,
)


class ProseHandoffTests(unittest.TestCase):
    def test_scalar_fields_and_bare_path_are_preserved_in_durable_receipt(self):
        original = {"done": "Read the journal; no code written", "remaining": "Implement the adapter",
                    "blockers": "Need current CI result", "workspace": "G:/fixture/worktree",
                    "next_step": "Main continues from the journal"}
        before = copy.deepcopy(original)
        normalized = normalize_worker_handoff(original)
        self.assertEqual(before, original)
        self.assertEqual([original["done"]], normalized["done"])
        self.assertEqual([original["remaining"]], normalized["remaining"])
        self.assertEqual([original["blockers"], original["workspace"]], normalized["blockers"])
        self.assertIsNone(normalized["workspace"])
        with TemporaryDirectory() as folder:
            store = WorkCoordinationStore(Path(folder) / "work-parallel-coordination.json")
            state, _ = store.reconcile_roots("claude:fixture", [
                {"root_id": "r1", "phase": "executing", "scope_digest": "b" * 64}], expected_version=0)
            state, _ = store.record_assignment("claude:fixture", "lease1", {
                "item_id": "i1", "root_id": "r1", "priority": "P2", "role": "worker",
                "generation": 1, "approval_generation": 1, "assigned_todos": ["i1"],
                "fingerprint": "a" * 64, "workspace": None, "created_at": 1,
            }, expected_version=state["version"])
            state, digest = store.persist_receipt("lease1", "handoff", normalized,
                                                  expected_version=state["version"])
            self.assertEqual(normalized, store.detail(digest))
            self.assertEqual("handed_off", state["runs"]["lease1"]["state"])

    def test_structured_reports_are_unchanged(self):
        report = {"done": [], "remaining": ["test"], "blockers": [], "workspace": None,
                  "next_step": "Run the test"}
        self.assertEqual(report, normalize_worker_handoff(report))

    def test_empty_optional_collections_do_not_invent_completed_work(self):
        normalized = normalize_worker_handoff({"done": "", "next_step": "Continue"})
        self.assertEqual([], normalized["done"])
        self.assertEqual([], normalized["remaining"])
        self.assertEqual([], normalized["blockers"])
        self.assertIsNone(normalized["workspace"])


if __name__ == "__main__":
    unittest.main()
