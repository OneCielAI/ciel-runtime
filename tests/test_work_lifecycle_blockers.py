"""Isolated lifecycle blocker regressions; no native sessions or real credentials."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_workflow as wf
from ciel_runtime_support.work_parallel import WorkParallelError
from test_work_parallel_mcp import _make_env, launch, SCOPE


class RecoveryOutcomeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="lifecycle-recovery-")
        self.addCleanup(temp.cleanup)
        self.store, self.board, self.config, self.call = _make_env(Path(temp.name))
        self.owner = patch.object(m, "_restart_owner_class", return_value="own")
        self.owner.start()
        self.addCleanup(self.owner.stop)

    def attempt(self, uncertain=False):
        call = self.call
        ident = launch((self.store, self.board, self.config, call))
        call("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
             plan_version=7, evidence="first question")
        call("event", {"proof": "native waiting"}, event="wait", lease_id=ident)
        coord = m.coordination(self.store)
        coord.persist_receipt(ident, "question", {"question": "first?", "blocking_todos": ["n1"],
                              "decision_needed": "answer"}, expected_version=coord.read()["version"])
        run = coord.read()["runs"][ident]
        prepared = call("event", {"internal": True}, event="recovery_prepare", lease_id=ident,
                        recovery_request_id="parked:first", generation=run["generation"],
                        detail_digest=run["exit"]["digest"], evidence="answer", recovery_kind="parked")
        slot = call("event", {"internal": True}, event="reacquire", lease_id=ident,
                    attempt_receipt=prepared["attempt_receipt"])
        common = {"lease_id": ident, "recovery_request_id": prepared["request_id"],
                  "attempt_receipt": prepared["attempt_receipt"],
                  "recovery_ledger_after_version": slot["version"], "generation": run["generation"],
                  "detail_digest": run["exit"]["digest"], "agent_id": "agent-1", "native_name": "work-auto-fixture"}
        call("event", {"internal": True}, event="recovery_slot_acquired", **common)
        call("event", {"internal": True}, event="recovery_spawn_consume", **common)
        if uncertain:
            call("event", {"internal": True}, event="recovery_complete", recovery_outcome="uncertain", **common)
        return ident, prepared, common

    def test_sending_and_uncertain_can_be_reconciled_by_exact_host_delivery(self):
        for uncertain in (False, True):
            with self.subTest(uncertain=uncertain):
                self.setUp()
                ident, prepared, common = self.attempt(uncertain)
                # This is the existing private host receipt boundary, not a new send.
                result = self.call("event", {"internal": True}, event="recovery_complete",
                                   recovery_outcome="sent", **common)
                self.assertEqual("delivered", result["state"])
                self.assertIsNone(m.recovery_state(self.store).open_for_lease(SCOPE, ident))

    def test_unknown_outcome_still_denies_blind_resend_and_allows_main_takeover(self):
        ident, prepared, common = self.attempt(True)
        before = m.recovery_state(self.store).read_snapshot()
        with self.assertRaises(WorkParallelError):
            self.call("event", {"internal": True}, event="recovery_spawn_rollback", **common)
        self.assertEqual(before, m.recovery_state(self.store).read_snapshot())
        result = self.call("event", {"internal": True}, event="main_takeover", lease_id=ident,
                           reason="unknown native outcome; main takes exact item without resending")
        self.assertEqual("main_takeover", result["state"])
        self.assertFalse(self.store.read()["leases"][ident]["slot"])
        self.assertEqual(before, m.recovery_state(self.store).read_snapshot())

    def test_report_between_prepare_and_send_cannot_prove_delivery(self):
        journal = m.recovery_state(self.store)
        consume = type(journal).consume
        def raced(side, attempt_id, **kwargs):
            coord = m.coordination(self.store)
            row = next(iter(side.read()['attempts'].values()))
            coord.persist_receipt(row['lease_id'], 'question', {'question':'delayed earlier report?',
                                  'blocking_todos':['n1'], 'decision_needed':'old work'},
                                  expected_version=coord.read()['version'])
            return consume(side, attempt_id, **kwargs)
        with patch.object(type(journal), 'consume', raced):
            ident, _, common = self.attempt(True)
        before = journal.read_snapshot()
        with self.assertRaises(WorkParallelError):
            self.call('event', {'internal':True}, event='recovery_reconcile', lease_id=ident)
        self.assertEqual(before, journal.read_snapshot())
        settled = self.call('event', {'internal':True}, event='recovery_complete', recovery_outcome='sent', **common)
        self.assertEqual('delivered', settled['state'])

    def test_idle_unknown_or_elapsed_cannot_prove_delivery(self):
        ident, _, _ = self.attempt(True)
        before = m.recovery_state(self.store).read_snapshot()
        for native in (None, 'idle'):
            with self.subTest(native=native), patch('time.time', return_value=before['attempts'][next(iter(before['attempts']))]['updated_at'] + 36000):
                coord = m.coordination(self.store)
                if native is not None:
                    coord.update_native(ident, native, expected_version=coord.read()['version'])
                with self.assertRaises(WorkParallelError):
                    self.call('event', {'internal':True}, event='recovery_reconcile', lease_id=ident)
                self.assertEqual(before, m.recovery_state(self.store).read_snapshot())

    def test_new_authenticated_question_alone_does_not_prove_prior_send(self):
        for uncertain in (False, True):
            with self.subTest(uncertain=uncertain):
                self.setUp()
                ident, prepared, common = self.attempt(uncertain)
                self.call("event", {}, event="resume", lease_id=ident, plan_version=7, evidence="host resumed")
                class Board:
                    def read(_self): return self.board
                with patch.object(m, "ledger", return_value=self.store):
                    m.report({"lease_id": ident, "worker_token": self.token_for(ident), "event": "question",
                              "evidence": "new authenticated question", "detail": {
                                  "question": "second?", "blocking_todos": ["n1"], "decision_needed": "second answer"}},
                             Board(), self.config)
                before = m.recovery_state(self.store).read_snapshot()
                with self.assertRaises(WorkParallelError):
                    self.call("event", {"internal": True}, event="recovery_reconcile", lease_id=ident)
                self.assertEqual(before, m.recovery_state(self.store).read_snapshot())

    def test_unusable_artifact_free_worker_takeover_and_redispatch(self):
        ident = launch((self.store, self.board, self.config, self.call))
        original = copy.deepcopy(self.store.read()['leases'][ident])
        takeover = self.call('event', {'internal': True}, event='main_takeover', lease_id=ident,
                             reason='worker started outside assigned worktree; preserve original execution')
        self.assertEqual('main_takeover', takeover['state'])
        self.assertFalse(self.store.read()['leases'][ident]['slot'])
        released = self.call('event', {'internal': True}, event='main_takeover_release', lease_id=ident,
                             reason='dispatch unfinished item in the correct workspace')
        self.assertFalse(released['completed'])
        replacement = self.call('event', {'fork': True}, event='reserve', item_id=original['item_id'], priority='P1')
        self.assertNotEqual(ident, replacement['lease_id'])
        self.assertNotEqual('done', next(n for n in self.board['nodes'] if n['id'] == original['item_id'])['status'])

    def token_for(self, ident):
        # Test-only minted capability; never reads production secrets.
        from ciel_runtime_support.work_parallel import hash_worker_token
        token = "c" * 64
        self.store._change(lambda d: d["leases"][ident].update(report_hash=hash_worker_token(token)),
                           self.store.read()["version"])
        return token


class TerminalWorkflowRecoveryTests(unittest.TestCase):
    def test_explicit_reopen_preserves_history_but_requires_new_approval(self):
        for state in ("completed", "cancelled"):
            with self.subTest(state=state):
                doc = {"version": 8, "nodes": [{"id": "n1", "parent_id": None, "status": "pending"},
                        {"id": "n2", "parent_id": "n1", "status": "pending"}]}
                row = wf.start(doc, "n1", receipt_id="r" * 64)
                row.update(state=state, approval={"decision": "approved"},
                           approval_request={"message_id": "old"}, proposal={"digest": "old", "version": 1})
                saved = copy.deepcopy(row)
                reopened = wf.resolve(doc, "n1", "reopen", {"reason": "newly opened leaf requires fresh review"}, actor="main")
                self.assertEqual("proposal_due", reopened["state"])
                self.assertIsNone(reopened["approval"])
                self.assertIsNone(reopened["approval_request"])
                self.assertEqual(saved["proposal"], reopened["proposal"])
                self.assertEqual(saved["history"], reopened["history"][:-1])
                self.assertTrue(wf.gate(doc, "n1"))
                self.assertEqual(saved["approval"], reopened["reopened_cycles"][-1]["approval"])
                self.assertEqual(saved["approval_request"], reopened["reopened_cycles"][-1]["approval_request"])
                self.assertEqual(saved["source"], reopened["source"])
                self.assertEqual(saved['history'], reopened['reopened_cycles'][-1]['history'])
                self.assertIn("work_workflow_resolve", wf.gate_text("n1", "workflow_" + state))

    def test_reopen_requires_terminal_main_and_rejects_old_approval_version(self):
        from test_work_approval_workflow import proposal
        doc = {"nodes": []}
        row = wf.start(doc, "n1", receipt_id="r" * 64)
        with self.assertRaises(wf.WorkflowError):
            wf.resolve(doc, "n1", "reopen", {}, actor="main")
        wf.submit_proposal(doc, "n1", proposal(), author={"kind": "main"})
        old_proposal = copy.deepcopy(row["proposal"])
        row["state"] = "completed"
        with self.assertRaises(wf.WorkflowError):
            wf.resolve(doc, "n1", "reopen", {}, actor="fork")
        wf.resolve(doc, "n1", "reopen", {}, actor="main")
        row, body, changed = wf.submit_proposal(doc, "n1", proposal(), author={"kind": "main"})
        self.assertTrue(changed)
        self.assertEqual(old_proposal["version"] + 1, row["proposal"]["version"])
        wf.approval_requested(doc, "n1", {"conversation_id": "test", "message_id": "9200",
                              "approvers": ["test-requester"], "proposal_version": row["proposal"]["version"]})
        _, applied = wf.apply_decision(doc, "n1", {"decision": "approved", "event_id": "old",
                                                "proposal_version": old_proposal["version"]})
        self.assertFalse(applied)
        self.assertTrue(wf.gate(doc, "n1"))
        _, applied = wf.apply_decision(doc, "n1", {"decision": "approved", "event_id": "new",
                                                "proposal_version": row["proposal"]["version"]})
        self.assertTrue(applied)
        self.assertFalse(wf.gate(doc, "n1"))


class ParentCompletionTests(unittest.TestCase):
    def test_accepted_parent_result_finalizes_without_completing_open_child(self):
        import test_work_parallel_finalization as final
        case = final.MainReviewTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        reserve, _, _ = case.completed(item_id=case.board.root)
        case.idle(reserve["lease_id"])
        assigned_child = case.call('event', {'fork': True}, event='reserve', item_id=case.board.item, priority='P1')
        # Replay a historically stranded accepted saga, not a new acceptance.
        with patch.object(m, '_board_accept', side_effect=ValueError('parent still has unfinished children')):
            stuck = case.review(reserve['lease_id'], 'approve')
        self.assertEqual('deciding', stuck['state'])
        self.assertEqual('accepted', case.store.read()['leases'][reserve['lease_id']]['state'])
        result = case.review(reserve["lease_id"], "approve")
        self.assertEqual("finalized", result["state"])
        self.assertEqual("done", case.store.read()["leases"][reserve["lease_id"]]["state"])
        board = case.board.read()
        self.assertNotEqual("done", next(n for n in board["nodes"] if n["id"] == case.board.item)["status"])
        self.assertNotEqual("done", next(n for n in board["nodes"] if n["id"] == case.board.root)["status"])
        self.assertEqual('reserved', case.store.read()['leases'][assigned_child['lease_id']]['state'])
        # The assigned child is untouched, and a sibling can also dispatch.
        child = case.call("event", {"fork": True}, event="reserve", item_id=case.board.item2, priority="P1")
        self.assertTrue(child["lease_id"])


if __name__ == "__main__":
    unittest.main()
