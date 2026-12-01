"""Durable parked-worker recovery attempts: one open attempt per lease."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.work_parallel import WorkParallelConflict, WorkParallelError
from ciel_runtime_support.work_parallel_recovery import WorkParallelRecoveryStore


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


SCOPE = "claude:conversation"
ATTEMPT_ID = _digest("attempt")
ATTEMPT_RECEIPT = _digest("receipt")


def facts(**changes):
    row = {
        "scope": SCOPE, "lease_id": "lease-1", "item_id": "n1",
        "agent_id": "agent-1", "native_name": "work-auto-1",
        "generation": 1, "question_digest": _digest("question"),
    }
    row.update(changes)
    return row


class RecoveryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkParallelRecoveryStore(Path(self.tmp.name) / "work-parallel.json")

    def tearDown(self):
        self.tmp.cleanup()

    def prepare(self, **changes):
        args = dict(
            facts=facts(), attempt_id=ATTEMPT_ID, request_id="request-1",
            answer="main answer", attempt_receipt=ATTEMPT_RECEIPT,
            ledger_before_version=7, expected_version=self.store.read()["version"],
            now=100.0)
        args.update(changes)
        return self.store.prepare(**args)

    def test_attempt_is_durable_and_request_replays_exactly(self):
        state, row = self.prepare()
        self.assertEqual((1, "prepared", None),
                         (state["version"], row["state"], row["ledger_after_version"]))
        self.assertEqual(row, self.store.read()["attempts"][ATTEMPT_ID])
        replay_state, replay = self.prepare()
        self.assertEqual((state, row), (replay_state, replay))

    def test_request_cannot_change_identity_or_answer(self):
        self.prepare()
        with self.assertRaisesRegex(WorkParallelError, "request changed"):
            self.prepare(answer="changed")
        with self.assertRaisesRegex(WorkParallelError, "request changed"):
            self.prepare(facts=facts(agent_id="agent-2"))

    def test_slot_acquired_records_later_version_and_pins_replay(self):
        self.prepare()
        with self.assertRaisesRegex(WorkParallelError, "slot ledger"):
            self.store.mark_slot_acquired(ATTEMPT_ID, 7,
                                          expected_version=self.store.read()["version"], now=101.0)
        _, row = self.store.mark_slot_acquired(
            ATTEMPT_ID, 9, expected_version=self.store.read()["version"], now=101.0)
        self.assertEqual(("slot_acquired", 9), (row["state"], row["ledger_after_version"]))
        with self.assertRaisesRegex(WorkParallelError, "slot replay changed"):
            self.store.mark_slot_acquired(ATTEMPT_ID, 10,
                                          expected_version=self.store.read()["version"], now=102.0)

    def test_uncertain_can_complete_by_exact_slot_and_receipt(self):
        self.prepare()
        _, row = self.store.complete(ATTEMPT_ID, outcome="uncertain", ledger_after_version=8,
                                     expected_version=self.store.read()["version"],
                                     attempt_receipt=ATTEMPT_RECEIPT, now=101.0)
        self.assertEqual(("uncertain", None), (row["state"], row["outcome"]))
        _, row = self.store.complete(ATTEMPT_ID, outcome="sent",
                                     expected_version=self.store.read()["version"],
                                     attempt_receipt=ATTEMPT_RECEIPT, now=102.0)
        self.assertEqual(("delivered", "delivered"), (row["state"], row["outcome"]))
        with self.assertRaisesRegex(WorkParallelError, "no longer completable"):
            self.store.complete(ATTEMPT_ID, outcome="failed",
                                rollback_receipt_digest=_digest("rollback"),
                                operation_digest=_digest("operation"),
                                expected_version=self.store.read()["version"],
                                attempt_receipt=ATTEMPT_RECEIPT, now=103.0)

    def test_failed_attempt_requires_rollback_proof_and_is_final(self):
        self.prepare()
        with self.assertRaisesRegex(WorkParallelError, "rollback proof"):
            self.store.complete(ATTEMPT_ID, outcome="failed", ledger_after_version=8,
                                expected_version=self.store.read()["version"], now=101.0)
        _, row = self.store.complete(ATTEMPT_ID, outcome="failed", ledger_after_version=8,
                                     rollback_receipt_digest=_digest("rollback"),
                                     operation_digest=_digest("operation"),
                                     expected_version=self.store.read()["version"],
                                     attempt_receipt=ATTEMPT_RECEIPT, now=101.0)
        self.assertEqual("rolled_back", row["state"])

    def test_cas_and_unique_open_attempt_per_lease(self):
        self.prepare()
        with self.assertRaises(WorkParallelConflict):
            self.prepare(expected_version=0, request_id="request-2")
        _, same_open = self.prepare(request_id="request-2")
        self.assertEqual(ATTEMPT_ID, same_open["attempt_id"])
        self.assertEqual(ATTEMPT_ID,
                         self.store.open_for_lease(SCOPE, "lease-1")["attempt_id"])

    def test_capacity_denial_can_cancel_before_slot_without_fabricating_a_version(self):
        self.prepare()
        _, row = self.store.cancel_prepared(ATTEMPT_ID, expected_version=self.store.read()["version"])
        self.assertEqual("rolled_back", row["state"])
        self.assertIsNone(row["ledger_after_version"])
        self.assertIsNone(self.store.open_for_lease(SCOPE, "lease-1"))

    def test_native_send_claim_survives_reload_and_is_consumed_once(self):
        self.prepare()
        self.store.mark_slot_acquired(ATTEMPT_ID, 8, expected_version=self.store.read()["version"])
        reopened = WorkParallelRecoveryStore(Path(self.tmp.name) / "work-parallel.json")
        _, row = reopened.consume(ATTEMPT_ID, expected_version=reopened.read()["version"])
        self.assertEqual("sending", row["state"])
        before = reopened.read()
        with self.assertRaisesRegex(WorkParallelError, "already claimed"):
            reopened.consume(ATTEMPT_ID, expected_version=before["version"])
        self.assertEqual(before, reopened.read())
        reopened.complete(ATTEMPT_ID, outcome="sent", attempt_receipt=ATTEMPT_RECEIPT,
                          expected_version=before["version"])
        self.assertEqual("delivered", reopened.read()["attempts"][ATTEMPT_ID]["state"])

    def test_corrupt_record_is_left_unchanged(self):
        store = WorkParallelRecoveryStore(Path(self.tmp.name) / "work-parallel.json")
        store.path.write_text("{bad", encoding="utf-8")
        with self.assertRaisesRegex(Exception, "left unchanged"):
            store.read()
        self.assertEqual("{bad", store.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
