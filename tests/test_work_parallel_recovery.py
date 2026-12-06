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

    def _terminal_rows(self, count, answer_chars=1800):
        rows = {}
        for index in range(count):
            attempt_id = _digest(f"old-{index}")
            answer = ("a" * answer_chars) + str(index)
            rows[attempt_id] = {
                "attempt_id": attempt_id, "request_id": f"old-request-{index}", "scope": SCOPE,
                "lease_id": f"old-lease-{index}", "item_id": "n1", "agent_id": "agent-1",
                "native_name": "work-auto-1", "generation": 1, "question_digest": _digest(f"q{index}"),
                "answer_digest": _digest(answer), "answer_text": answer,
                "attempt_receipt": _digest(f"r{index}"), "state": "delivered",
                "ledger_before_version": 1, "ledger_after_version": 2,
                "rollback_receipt_digest": None, "operation_digest": None,
                "outcome": "delivered", "created_at": 10.0 + index, "updated_at": 10.0 + index,
            }
        return rows

    def test_record_written_with_spaces_over_compact_limit_is_still_readable(self):
        # Celly 2026-12-06: durable_json_file.save writes json.dumps with spaces, while the
        # store checked its limit on the compact form, so a file of 263,945 bytes (compact
        # 259,347) was refused as "exceeds its limit" and every parked worker answer failed.
        import json
        from ciel_runtime_support import work_parallel_recovery as module
        state = {"producer": module.PRODUCER, "schema": module.SCHEMA, "version": 376,
                 "attempts": self._terminal_rows(112, answer_chars=1550)}
        compact = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        spaced = json.dumps(state, ensure_ascii=False).encode()
        self.assertLessEqual(len(compact), module.MAX_BYTES)
        self.assertGreater(len(spaced), module.MAX_BYTES)
        self.store.path.write_bytes(spaced)
        self.assertEqual(376, self.store.read()["version"])
        # A write succeeds and leaves a file the next read accepts.
        _, row = self.prepare(expected_version=376)
        self.assertEqual("prepared", row["state"])
        self.assertLessEqual(self.store.path.stat().st_size, module.MAX_BYTES)
        self.assertEqual(377, WorkParallelRecoveryStore(self.store.path.with_name("work-parallel.json")).read()["version"])

    def test_write_over_limit_trims_oldest_finished_history_and_keeps_open_attempts(self):
        import json
        from ciel_runtime_support import work_parallel_recovery as module
        state = {"producer": module.PRODUCER, "schema": module.SCHEMA, "version": 5,
                 "attempts": self._terminal_rows(140)}
        self.store.path.write_text(json.dumps(state, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        self.assertGreater(len(json.dumps(state, sort_keys=True, separators=(",", ":"))), module.MAX_BYTES)
        _, row = self.prepare(expected_version=5)
        after = self.store.read()
        self.assertIn(ATTEMPT_ID, after["attempts"])
        self.assertEqual("prepared", after["attempts"][ATTEMPT_ID]["state"])
        self.assertLess(len(after["attempts"]), 141)
        kept_old = sorted(r["created_at"] for k, r in after["attempts"].items() if k != ATTEMPT_ID)
        self.assertEqual(10.0 + 140 - len(kept_old), kept_old[0])
        self.assertLessEqual(self.store.path.stat().st_size, module.MAX_BYTES)

    def test_corrupt_record_is_left_unchanged(self):
        store = WorkParallelRecoveryStore(Path(self.tmp.name) / "work-parallel.json")
        store.path.write_text("{bad", encoding="utf-8")
        with self.assertRaisesRegex(Exception, "left unchanged"):
            store.read()
        self.assertEqual("{bad", store.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
