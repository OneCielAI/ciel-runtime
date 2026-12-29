"""Native fork evidence: only an observed native fork counts as parallel work.

Temporary ledgers only; no runtime session or router is started.
"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support.work_parallel import WorkParallelError, WorkParallelStore
from ciel_runtime_support.work_parallel_native import (FRESH_SECONDS, HEARTBEAT_SECONDS, NativeForkEvidence,
                                                       classify)

SECRET = "native-host-secret-" * 3
SCOPE = "claude:native"
OTHER = "claude:other"


def board():
    nodes = [{"id": f"n{i}", "parent_id": None, "title": f"Item {i}", "ref": f"R-{i}", "status": "pending",
              "updated_at": 1, "priority": "P2", "phase": "executing"} for i in range(1, 6)]
    return {"version": 3, "phase": "executing", "active_root": "n1", "focus_ids": [], "nodes": nodes}


class Env:
    def __init__(self, root: Path):
        self.store = WorkParallelStore(root / "work-parallel.json")
        self.board = board()
        # These fixtures report completions with no review records (work_fork_reviews has its own tests).
        self.config = {"work_parallel_host": {"token": SECRET, "capability_ready": True}, "work_fork_review_min": 0}

    def run(self, name, host=None, scope=SCOPE, **args):
        args.setdefault("expected_version", self.store.read()["version"])
        if host is not None:
            args["_host"] = {"token": SECRET, **host}
        holder = self

        class Board:
            def read(self):
                return holder.board

        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.run("work_parallel_" + name, args, Board(), scope, self.config, None))

    def launch(self, item, host_id, scope=SCOPE):
        r = self.run("event", {"fork": True}, scope=scope, event="reserve", item_id=item, priority="P2")
        self.run("event", {"host_id": host_id, "agent_name": "work-" + item}, scope=scope,
                 event="bind", lease_id=r["lease_id"])
        self.tokens = getattr(self, "tokens", {})
        self.tokens[r["lease_id"]] = r["worker_token"]
        return r["lease_id"]

    def report(self, lease_id, **args):
        holder = self

        class Board:
            def read(self):
                return holder.board

        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.report({"lease_id": lease_id, "worker_token": self.tokens[lease_id], **args},
                                       Board(), self.config))

    def observe(self, rows, scope=SCOPE, complete=True):
        return self.run("event", {}, scope=scope, event="native_observation", rows=rows, complete=complete,
                        expected_evidence_version=m.native_evidence(self.store).read()["version"])

    def project(self, scope=SCOPE):
        return m.project(self.store, scope, self.board)


class NativeEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = Env(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_native_idle_releases_slot_left_on_question(self, _owner):
        ident = self.env.launch("n1", "agent-q1")
        self.env.run("event", {"agent_id": "agent-q1"}, event="question", lease_id=ident,
                     plan_version=3, evidence="waiting for answer")
        coord = m.coordination(self.env.store)
        coord.persist_receipt(ident, "question", {"question": "which branch?", "blocking_todos": ["n1"],
                              "decision_needed": "choose"}, expected_version=coord.read()["version"])
        digest = coord.read()["runs"][ident]["exit"]["digest"]
        row = {"lease_id": ident, "agent_id": "agent-q1", "agent_name": "work-n1"}
        self.env.observe([{**row, "status": "running"}])
        self.assertTrue(self.env.store.read()["leases"][ident]["slot"])
        self.env.observe([])
        self.assertTrue(self.env.store.read()["leases"][ident]["slot"])
        self.env.observe([{**row, "status": "idle"}])
        lease = self.env.store.read()["leases"][ident]
        self.assertFalse(lease["slot"])
        self.assertEqual("waiting_input", lease["state"])
        self.assertEqual("agent-q1", lease["host_id"])
        self.assertEqual(digest, coord.read()["runs"][ident]["exit"]["digest"])

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_late_running_observation_keeps_parked_question_recoverable(self, _owner):
        lease_id = self.env.launch("n1", "agent-q1")
        q = {"question": "which branch?", "blocking_todos": ["n1"], "decision_needed": "choose"}
        reported = self.env.report(lease_id, event="question", detail=q, evidence="waiting for branch")
        coord = m.coordination(self.env.store).read()
        digest = coord["runs"][lease_id]["exit"]["digest"]
        self.assertEqual("waiting", coord["runs"][lease_id]["state"])
        # Fork finishes its question turn a few seconds later while agent.list still reports running.
        self.env.observe([{"lease_id": lease_id, "agent_id": "agent-q1", "agent_name": "work-n1", "status": "running"}])
        coord_after = m.coordination(self.env.store).read()
        self.assertEqual("waiting", coord_after["runs"][lease_id]["state"])
        # Preparing durable recovery against that parked question must succeed.
        prep = self.env.run("event", {"internal": True, "launch_nonce": "nonce-1"}, event="recovery_prepare",
                            lease_id=lease_id, recovery_request_id="req-q1", generation=1,
                            detail_digest=digest, evidence="Main answer: use main branch",
                            recovery_kind="parked")
        self.assertEqual(lease_id, prep["lease_id"])
        self.assertEqual("waiting_input", reported["state"])

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_already_reopened_parked_question_is_recoverable_and_restored(self, _owner):
        lease_id = self.env.launch("n1", "agent-q2")
        q = {"question": "which target?", "blocking_todos": ["n1"], "decision_needed": "pick"}
        self.env.report(lease_id, event="question", detail=q, evidence="waiting")
        coord_store = m.coordination(self.env.store)
        coord = coord_store.read()
        digest = coord["runs"][lease_id]["exit"]["digest"]
        # Simulate an older build having reopened the coordination run to active.
        coord_store.update_native(lease_id, "running", expected_version=coord["version"], parked=False)
        self.assertEqual("active", coord_store.read()["runs"][lease_id]["state"])
        # Recovery still succeeds against the exact parked lease + question receipt.
        prep = self.env.run("event", {"internal": True, "launch_nonce": "nonce-2"}, event="recovery_prepare",
                            lease_id=lease_id, recovery_request_id="req-q2", generation=1,
                            detail_digest=digest, evidence="Main answer: target A",
                            recovery_kind="parked")
        self.assertEqual(lease_id, prep["lease_id"])
        # Next native observation while still parked restores coordination state to waiting.
        self.env.observe([{"lease_id": lease_id, "agent_id": "agent-q2", "agent_name": "work-n1", "status": "running"}])
        self.assertEqual("waiting", coord_store.read()["runs"][lease_id]["state"])

    def test_reads_create_nothing_and_missing_evidence_is_not_observed(self):
        evidence = NativeForkEvidence(Path(self.tmp.name) / "work-parallel-native.json")
        self.assertEqual(0, evidence.read()["version"])
        self.assertFalse(evidence.path.exists())
        lease = self.env.launch("n1", "agent-1")
        forks = self.env.project()["forks"]
        # A bound running lease with no native observation is not a fork.
        self.assertEqual(0, forks["confirmed_count"])
        self.assertEqual([lease], [r["lease_id"] for r in forks["uncertain"]])
        self.assertIsNone(forks["observed_at"])
        self.assertFalse(evidence.path.exists())

    def test_two_observed_running_forks_are_confirmed_and_counted(self):
        a = self.env.launch("n1", "agent-a")
        b = self.env.launch("n2", "agent-b")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "agent_name": "work-n1", "status": "running"},
                          {"lease_id": b, "agent_id": "agent-b", "agent_name": "work-n2", "status": "pending"}])
        forks = self.env.project()["forks"]
        self.assertEqual(2, forks["confirmed_count"])
        self.assertEqual({"n1", "n2"}, {r["item_id"] for r in forks["confirmed"]})
        row = next(r for r in forks["confirmed"] if r["item_id"] == "n1")
        self.assertEqual(("Item 1", "R-1", "running", "agent-a"),
                         (row["item_title"], row["item_ref"], row["native"]["status"], row["agent_id"]))
        # Lifecycle timestamps moved to the coordination sidecar so the shared
        # lease ledger stays readable by old live builds.
        self.assertIsNone(row["bound_at"])
        self.assertIsNotNone(row["reserved_at"])

    def test_fork_projection_includes_root_goal_id_for_nested_child_items(self):
        self.env.board["nodes"].append({
            "id": "n1-child", "parent_id": "n1", "title": "Nested step", "ref": "R-1C",
            "status": "in_progress", "updated_at": 2,
        })
        lease_id = self.env.launch("n1-child", "agent-nested")
        self.env.observe([{"lease_id": lease_id, "agent_id": "agent-nested", "agent_name": "work-nested",
                           "status": "running"}])
        projected = self.env.project()
        public = m.public_projection(projected, SCOPE)
        for view in (projected, public):
            row = next(r for r in view["forks"]["confirmed"] if r["item_id"] == "n1-child")
            self.assertEqual("n1", row.get("goal_id"))
            self.assertEqual("Item 1", row["goal_title"])

    def test_reservation_waiting_and_slot_alone_are_never_confirmed(self):
        r = self.env.run("event", {"fork": True}, event="reserve", item_id="n3", priority="P2")
        forks = self.env.project()["forks"]
        self.assertEqual([r["lease_id"]], [x["lease_id"] for x in forks["reservation"]])
        self.assertEqual(0, forks["confirmed_count"])
        lease = {"id": "L", "state": "waiting_input", "host_id": "h", "slot": True}
        record = {"agent_id": "h", "status": "running", "last_seen_at": 100, "missing_since": None}
        self.assertEqual("waiting", classify(lease, record, 100, now=101))

    def test_rows_must_name_this_conversations_bound_fork(self):
        a = self.env.launch("n1", "agent-a")
        other = self.env.launch("n2", "agent-x", scope=OTHER)
        for rows in ([{"lease_id": a, "agent_id": "main", "status": "running"}],
                     [{"lease_id": other, "agent_id": "agent-x", "status": "running"}],
                     [{"lease_id": a, "agent_id": "agent-a", "status": "busy"}],
                     [{"lease_id": a, "agent_id": "agent-a", "status": "running", "transcript": "x"}]):
            with self.assertRaises(WorkParallelError):
                self.env.observe(rows)
        self.assertFalse((Path(self.tmp.name) / "work-parallel-native.json").exists())

    def test_partial_bad_observation_keeps_healthy_row_and_never_proves_absence(self):
        a = self.env.launch("n1", "agent-a")
        b = self.env.launch("n2", "agent-b")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"},
                          {"lease_id": b, "agent_id": "agent-b", "status": "running"}])
        result = self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "idle"},
                                   {"lease_id": b, "agent_id": "agent-b", "status": "future-status"}])
        records = m.native_evidence(self.env.store).read()["records"]
        self.assertEqual("idle", records[a]["status"])
        self.assertEqual("running", records[b]["status"])
        self.assertIsNone(records[b]["missing_since"])
        self.assertEqual("native status", result["skipped"][0]["reason"])
        self.assertTrue(self.env.store.read()["leases"][b]["slot"])

    def test_other_live_or_unknown_owner_is_not_marked_missing_by_local_complete_list(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        for owner in ("other_live", "unknown"):
            with self.subTest(owner=owner), patch.object(m, "_owner_classes", return_value={a: owner}):
                self.env.observe([], complete=True)
                record = m.native_evidence(self.env.store).read()["records"][a]
                self.assertIsNone(record["missing_since"])
                self.assertTrue(self.env.store.read()["leases"][a]["slot"])

    def test_unchanged_observation_keeps_version_and_heartbeat_is_throttled(self):
        a = self.env.launch("n1", "agent-a")
        evidence = m.native_evidence(self.env.store)
        rows = [{"lease_id": a, "agent_id": "agent-a", "status": "running"}]
        leases = {k: v for k, v in self.env.store.read()["leases"].items() if v["scope"] == SCOPE}
        state, _ = evidence.observe(SCOPE, leases, rows, complete=True, expected_version=0, now=1000)
        state2, changed = evidence.observe(SCOPE, leases, rows, complete=True,
                                           expected_version=state["version"], now=1000 + HEARTBEAT_SECONDS - 1)
        self.assertEqual((state["version"], []), (state2["version"], changed))
        state3, _ = evidence.observe(SCOPE, leases, rows, complete=True,
                                     expected_version=state2["version"], now=1000 + HEARTBEAT_SECONDS)
        self.assertEqual(state["version"] + 1, state3["version"])
        self.assertEqual(1000 + HEARTBEAT_SECONDS, state3["records"][a]["last_seen_at"])

    def test_absent_row_is_missing_not_dead_and_stale_is_uncertain(self):
        a = self.env.launch("n1", "agent-a")
        evidence = m.native_evidence(self.env.store)
        leases = {k: v for k, v in self.env.store.read()["leases"].items() if v["scope"] == SCOPE}
        state, _ = evidence.observe(SCOPE, leases, [{"lease_id": a, "agent_id": "agent-a", "status": "running"}],
                                    complete=True, expected_version=0, now=1000)
        lease = leases[a]
        self.assertEqual("confirmed", classify(lease, state["records"][a], 1000, now=1000 + FRESH_SECONDS))
        self.assertEqual("uncertain", classify(lease, state["records"][a], 1000, now=1001 + FRESH_SECONDS))
        state, changed = evidence.observe(SCOPE, leases, [], complete=True, expected_version=state["version"], now=1005)
        self.assertEqual([a], changed)
        self.assertEqual(1005, state["records"][a]["missing_since"])
        self.assertEqual("uncertain", classify(lease, state["records"][a], 1005, now=1006))
        # The slot is untouched: absence never releases capacity.
        self.assertTrue(self.env.store.read()["leases"][a]["slot"])

    def test_terminal_native_status_is_not_processing(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "killed"}])
        forks = self.env.project()["forks"]
        self.assertEqual(0, forks["confirmed_count"])
        self.assertEqual("killed", forks["uncertain"][0]["native"]["status"])

    def test_projection_is_session_scoped_and_device_is_aggregate_only(self):
        self.env.launch("n1", "agent-a")
        self.env.launch("n2", "agent-x", scope=OTHER)
        projected = self.env.project()
        public = m.public_projection(projected, SCOPE)
        text = json.dumps(public)
        self.assertNotIn("agent-x", text)
        self.assertNotIn(OTHER, text)
        self.assertNotIn("leases", public)
        device = public["device"]
        # Limits are counted per session (kimbob 2026-12-10): the counted slots
        # are this session's; other sessions' slots are listed apart.
        self.assertEqual((1, 1, 1), (device["active_by_priority"]["P2"], device["this_session_by_priority"]["P2"],
                                     device["other_sessions_by_priority"]["P2"]))
        for forbidden in ("owner", "session_pid", "report_hash", "worker_token", "workspace", "idle_proof",
                          "cleanup_proof", "artifact"):
            self.assertNotIn(forbidden, text)
        # `evidence` is only the classification word, never the lease's free-text proof.
        self.assertEqual({"uncertain"}, {row["evidence"] for row in public["forks"]["uncertain"]})

    def test_prune_removes_only_missing_leases_and_reports_changes(self):
        a = self.env.launch("n1", "agent-a")
        b = self.env.launch("n2", "agent-b")
        evidence = m.native_evidence(self.env.store)
        leases = {k: v for k, v in self.env.store.read()["leases"].items() if v["scope"] == SCOPE}
        state, _ = evidence.observe(SCOPE, leases, [
            {"lease_id": a, "agent_id": "agent-a", "status": "running"},
            {"lease_id": b, "agent_id": "agent-b", "status": "running"},
        ], complete=True, expected_version=0, now=1000)
        state, removed = evidence.prune({a}, expected_version=state["version"])
        self.assertEqual([b], removed)
        self.assertEqual({a}, set(state["records"]))
        unchanged, removed = evidence.prune({a}, expected_version=state["version"])
        self.assertEqual((state["version"], []), (unchanged["version"], removed))

    def test_resumed_lease_starts_a_new_native_generation(self):
        a = self.env.launch("n1", "agent-a")
        evidence = m.native_evidence(self.env.store)
        leases = {k: v for k, v in self.env.store.read()["leases"].items() if v["scope"] == SCOPE}
        state, _ = evidence.observe(SCOPE, leases, [{"lease_id": a, "agent_id": "agent-a", "status": "running"}],
                                    complete=True, expected_version=0, now=1000)
        leases[a] = {**leases[a], "host_id": "agent-a2"}
        state, _ = evidence.observe(SCOPE, leases, [{"lease_id": a, "agent_id": "agent-a2", "status": "running"}],
                                    complete=True, expected_version=state["version"], now=1100)
        self.assertEqual(("agent-a2", 1100), (state["records"][a]["agent_id"], state["records"][a]["first_seen_at"]))

    def test_native_observation_requires_evidence_version(self):
        a = self.env.launch("n1", "agent-a")
        with self.assertRaisesRegex(WorkParallelError, "expected_evidence_version required"):
            self.env.run("event", {}, event="native_observation",
                         rows=[{"lease_id": a, "agent_id": "agent-a", "status": "running"}], complete=True)

    def test_workers_cannot_report_native_observations(self):
        a = self.env.launch("n1", "agent-a")
        with self.assertRaises(WorkParallelError):
            self.env.run("event", {"agent_id": "agent-a"}, event="native_observation",
                         rows=[{"lease_id": a, "agent_id": "agent-a", "status": "running"}], complete=True,
                         expected_evidence_version=0)


HANDOFF = {"done": ["parser"], "remaining": ["E2E"], "blockers": [],
           "workspace": {"path": "C:/repo", "branch": "work/l1", "head": "abc", "dirty": False,
                         "changed_files": [], "diff_stat": "none"},
           "next_step": "run E2E"}


class SplitReportTests(unittest.TestCase):
    """Prody 2026-11-22 n1076: a handoff without `evidence` stored its coordination receipt,
    then the ledger refused "handoff proof required". The run read handed_off, the lease
    stayed running with its slot, and the host treated the receipt as the exit and only
    stopped the fork, so the P4 slot stayed held with no fork."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = Env(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def coordination(self):
        return m.coordination(self.env.store).read()

    def test_a_report_missing_its_evidence_is_delivered_without_a_split(self):
        """A report without `evidence` used to be refused (Prody n1076 split, then Test1
        n294 "handoff proof required"). Now it is delivered: the receipt and the ledger
        half are written together, so the run and the lease always agree."""
        completion = {"summary": "s", "coverage": [{"item_id": "n1", "verified": True}], "verification": "v"}
        for item, event, extra, state in (("n1", "handoff", {"detail": {"workspace": None}}, "unreported"),
                                          ("n2", "completion", {"detail": completion, "artifact": "a" * 64},
                                           "submitted")):
            with self.subTest(event):
                a = self.env.launch(item, "agent-" + item)
                self.env.report(a, event=event, **extra)
                lease = self.env.store.read()["leases"][a]
                self.assertEqual((state, False), (lease["state"], lease["slot"]))
                self.assertTrue(lease["evidence"])
                receipt = self.coordination()["runs"][a]["exit"]
                self.assertEqual(event, receipt["kind"])

    def test_handoff_detail_does_not_require_duplicate_evidence(self):
        """Test1 2026-12-18 n294: the fork sent done/remaining/blockers/next_step and no
        `evidence`, was refused "handoff proof required" twice and never told main."""
        a = self.env.launch("n1", "agent-a")
        detail = {"done": "Pallet 100%", "remaining": "BillingItem not started",
                  "blockers": "script stops", "next_step": "main decides: manual run or debug"}
        self.env.report(a, event="handoff", detail=detail)
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("unreported", False), (lease["state"], lease["slot"]))
        self.assertTrue(lease["evidence"].endswith(": main decides: manual run or debug"))
        coord = self.coordination()
        receipt = coord["runs"][a]["exit"]
        self.assertEqual("handoff", receipt["kind"])
        self.assertEqual(["BillingItem not started"], coord["details"][receipt["digest"]]["body"]["remaining"])

    def test_handoff_shape_is_filled_from_the_forks_own_words(self):
        from ciel_runtime_support.work_parallel_report_shape import HANDOFF_PROOF_LIMIT, handoff_report
        lease = {"item_id": "n9", "workspace": None}
        body, proof = handoff_report(lease, {"next_step": "x" * (HANDOFF_PROOF_LIMIT + 50)}, None)
        self.assertEqual(HANDOFF_PROOF_LIMIT, len(proof))
        body, proof = handoff_report(lease, {"remaining": ["a", "b"], "workspace": "C:/repo", "note": "n"}, None)
        self.assertEqual(("a; b", "a; b"), (proof, body["next_step"]))
        self.assertEqual(["C:/repo", "note: n"], body["blockers"])
        self.assertIsNone(body["workspace"])
        body, proof = handoff_report(lease, "plain text handoff", None)
        self.assertEqual((["plain text handoff"], "plain text handoff"), (body["remaining"], proof))
        body, proof = handoff_report(lease, None, None)
        self.assertEqual("handoff n9", proof)
        from ciel_runtime_support.work_parallel_receipts import _validate_detail
        _validate_detail("handoff", body)

    def test_question_body_does_not_require_duplicate_evidence(self):
        a = self.env.launch("n1", "agent-a")
        question = {"question": "which?", "blocking_todos": ["n1"], "decision_needed": "pick"}
        self.env.report(a, event="question", detail=question)
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("waiting_input", False), (lease["state"], lease["slot"]))
        self.assertEqual("which?", lease["evidence"])
        coord = self.coordination()
        receipt = coord["runs"][a]["exit"]
        self.assertEqual("question", receipt["kind"])
        self.assertEqual(question, coord["details"][receipt["digest"]]["body"])

    def split_handoff(self, lease_id):
        """The state an older build left: the receipt landed, the ledger half did not."""
        coord = m.coordination(self.env.store)
        _, digest = coord.persist_receipt(lease_id, "handoff", HANDOFF, expected_version=coord.read()["version"])
        return digest

    def test_a_split_handoff_is_settled_once_the_fork_turn_ended_after_it(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        digest = self.split_handoff(a)
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("running", True), (lease["state"], lease["slot"]))
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "idle"}])
        # The fork is then gone from the list; the settled lease stays settled.
        self.env.observe([])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("unreported", False), (lease["state"], lease["slot"]))
        self.assertEqual("handoff", lease["terminal"]["reason"])
        self.assertIn(digest, lease["evidence"])

    def test_an_idle_seen_before_the_receipt_does_not_settle_it(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "idle"}])
        evidence = m.native_evidence(self.env.store)
        record = evidence.read()["records"][a]
        self.split_handoff(a)
        coord = m.coordination(self.env.store)
        receipt = next(r for r in coord.read()["receipts"].values() if r["lease_id"] == a)
        self.assertLess(record["status_changed_at"], receipt["created_at"])
        self.env.observe([])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("running", True), (lease["state"], lease["slot"]))

    def split_completion(self, lease_id):
        """A completion whose coordination receipt landed while the ledger half failed (e.g. byte limit)."""
        coord = m.coordination(self.env.store)
        body = {
            "summary": "Implemented and verified",
            "coverage": [{"item_id": "n1", "verified": True}],
            "verification": "unit tests pass",
            "workspace": None,
        }
        _, digest = coord.persist_receipt(lease_id, "completion", body, expected_version=coord.read()["version"])
        return digest

    def test_a_split_completion_is_settled_to_submitted_and_releases_slot_once_turn_ended(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        digest = self.split_completion(a)
        # While still running, do not settle prematurely.
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("running", True), (lease["state"], lease["slot"]))
        # Once the fork is observed idle/failed after the receipt, settle to submitted + slot=False
        # and publish the review row so the slot is released without losing the completion work.
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "idle"}])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("submitted", False), (lease["state"], lease["slot"]))
        self.assertEqual(digest, lease["artifact"])
        self.assertIsNone(lease["report_hash"])
        review = m.finalization(self.env.store).read()["reviews"].get(a)
        self.assertIsNotNone(review)
        self.assertEqual("pending", review["state"])

    def test_a_split_completion_whose_fork_disappeared_after_receipt_still_settles_on_absent_observe(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        digest = self.split_completion(a)
        # Reproduces Celly 2026-12-01 (n181/n192/n182): coordination recorded a completion receipt,
        # native_status became terminal ("failed") or disappeared after the receipt, and the ledger
        # remained running+slot=True.
        coord = m.coordination(self.env.store)
        coord.update_native(a, "failed", expected_version=coord.read()["version"])
        self.env.observe([])
        lease = self.env.store.read()["leases"][a]
        self.assertEqual(("submitted", False), (lease["state"], lease["slot"]))
        self.assertEqual(digest, lease["artifact"])
        self.assertIsNone(lease["report_hash"])
        review = m.finalization(self.env.store).read()["reviews"].get(a)
        self.assertIsNotNone(review)
        self.assertEqual("pending", review["state"])

    def test_worker_retry_after_split_completion_succeeds_without_receipt_rejection(self):
        a = self.env.launch("n1", "agent-a")
        self.env.observe([{"lease_id": a, "agent_id": "agent-a", "status": "running"}])
        # Simulate first attempt failing on ledger write after receipt persisted.
        digest = self.split_completion(a)
        token = "worker-token-retry-test-0001"
        import hashlib
        def set_token(doc):
            doc["leases"][a]["report_hash"] = hashlib.sha256(token.encode("utf-8")).hexdigest()
        self.env.store._change(set_token, self.env.store.read()["version"])
        class Board:
            def read(self):
                return board()
        with patch.object(m, "ledger", return_value=self.env.store):
            res = json.loads(m.report({
                "lease_id": a,
                "worker_token": token,
                "event": "completion",
                "artifact": "b" * 64,
                "evidence": "retry after ledger byte limit resolved",
                "detail": {
                    "summary": "Retried completion with slightly different wording",
                    "coverage": [{"item_id": "n1", "verified": True}],
                    "verification": "unit tests pass",
                    "workspace": None,
                },
            }, Board(), self.env.config))
        self.assertEqual(("submitted", True), (res["state"], res["slot_released"]))
        after = self.env.store.read()["leases"][a]
        self.assertEqual(("submitted", False), (after["state"], after["slot"]))
        self.assertEqual(digest, m.coordination(self.env.store).read()["runs"][a]["exit"]["digest"])

    def test_stale_unbound_reservation_without_workspace_is_released_on_observe(self):
        # Andy 2026-12-01 (n3281 a44832cd): router crashed mid-worktree-prepare
        # leaving a reserved+slot=True worker lease with workspace=None and
        # host_id=None. releaseLostReserves skipped workspace_path===null, so
        # the P3 slot stayed wedged permanently.
        reserve = self.env.run("event", {"fork": True, "dispatch_name": "work-auto-stale-ws"},
                               event="reserve", item_id="n1", priority="P3")
        lid = reserve["lease_id"]
        # Age created_at / coord reserved_at past the stale threshold (15 min)
        # without ever binding a host_id or attaching a workspace.
        import time as _time
        old_ts = _time.time() - 1200
        def age_lease(doc):
            doc["leases"][lid]["created_at"] = old_ts
        self.env.store._change(age_lease, self.env.store.read()["version"])
        coord = m.coordination(self.env.store)
        def age_run(doc):
            doc["runs"][lid]["reserved_at"] = old_ts
            doc["runs"][lid]["state_changed_at"] = old_ts
        coord._change(age_run, coord.read()["version"])
        # Fresh unbound reservation (< threshold) must NOT be released.
        fresh = self.env.run("event", {"fork": True, "dispatch_name": "work-auto-fresh-ws"},
                             event="reserve", item_id="n2", priority="P2")
        fresh_id = fresh["lease_id"]
        # Complete native observation with no agent matching the stale reservation.
        self.env.observe([])
        leases = self.env.store.read()["leases"]
        self.assertNotIn(lid, leases)
        self.assertNotIn(lid, coord.read()["runs"])
        self.assertIn(fresh_id, leases)
        self.assertEqual(("reserved", True), (leases[fresh_id]["state"], leases[fresh_id]["slot"]))


if __name__ == "__main__":
    unittest.main()
