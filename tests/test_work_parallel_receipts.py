"""Focused tests for the host-owned Work coordination sidecar."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ciel_runtime_support.work_parallel import WorkParallelConflict, WorkParallelError, WorkParallelStore
from ciel_runtime_support.work_parallel_receipts import WorkCoordinationStore, coordination_store

SCOPE = "claude:test"
FP = "a" * 64
SCOPE_DIGEST = "b" * 64
EVIDENCE = "c" * 64


def manifest(generation=1, role="worker"):
    return {"item_id": "i1", "root_id": "r1", "priority": "P2", "role": role,
            "generation": generation, "approval_generation": 1, "assigned_todos": ["i1"],
            "fingerprint": FP, "workspace": None, "created_at": 10 + generation}


def handoff():
    return {"done": ["implemented parser"], "remaining": ["run E2E"], "blockers": [],
            "workspace": {"path": "C:/repo", "branch": "work/l1", "head": "abc",
                          "dirty": True, "changed_files": ["a.py"], "diff_stat": "1 file changed"},
            "next_step": "run focused E2E"}


class CoordinationStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.store = WorkCoordinationStore(Path(self.tmp.name) / "work-parallel-coordination.json")

    def tearDown(self):
        self.tmp.cleanup()

    def approve(self):
        state = self.store.read()
        return self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                   "scope_digest": SCOPE_DIGEST}],
                                          expected_version=state["version"])[0]

    def assign(self, lease="l1", generation=1, role="worker"):
        state = self.store.read()
        return self.store.record_assignment(SCOPE, lease, manifest(generation, role),
                                            expected_version=state["version"])[0]

    def test_helper_path_read_noncreating_and_independent_cas(self):
        ledger = WorkParallelStore(Path(self.tmp.name) / "work-parallel.json")
        sidecar = coordination_store(ledger)
        self.assertEqual("work-parallel-coordination.json", sidecar.path.name)
        self.assertEqual(0, sidecar.read()["version"])
        self.assertFalse(sidecar.path.exists())
        state = sidecar.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "planning",
                                                "scope_digest": SCOPE_DIGEST}], expected_version=0)[0]
        self.assertEqual(1, state["version"])
        with self.assertRaises(WorkParallelConflict):
            sidecar.reconcile_roots(SCOPE, [], expected_version=0)

    def test_root_generation_only_on_entering_or_changed_executing_scope(self):
        state, generations = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "planning",
                                                                 "scope_digest": SCOPE_DIGEST}], expected_version=0)
        self.assertEqual(0, generations["r1"])
        state, generations = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                                 "scope_digest": SCOPE_DIGEST}],
                                                        expected_version=state["version"])
        self.assertEqual(1, generations["r1"])
        state, generations = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                                 "scope_digest": SCOPE_DIGEST}],
                                                        expected_version=state["version"])
        self.assertEqual(1, generations["r1"])
        state, generations = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                                 "scope_digest": "d" * 64}],
                                                        expected_version=state["version"])
        self.assertEqual(2, generations["r1"])

    def test_workspace_attaches_before_native_bind(self):
        self.approve()
        state = self.assign()
        workspace = {"path": "C:/repo/wt", "branch": "work/l1", "head": "abc"}
        state, run = self.store.attach_workspace("l1", workspace, expected_version=state["version"])
        self.assertEqual(workspace, run["workspace"])
        state, same = self.store.attach_workspace("l1", workspace, expected_version=state["version"])
        self.assertEqual(workspace, same["workspace"])
        state, _ = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        with self.assertRaises(WorkParallelError):
            self.store.attach_workspace("l1", workspace, expected_version=state["version"])

    def test_unbound_reservation_cancel_archives_and_removes_run(self):
        self.approve()
        state = self.assign()
        state, _ = self.store.cancel_reserved("l1", outcome="spawn denied", expected_version=state["version"])
        self.assertNotIn("l1", state["runs"])
        self.assertEqual("spawn denied", state["archive"][-1]["summary"]["outcome"])

    def test_exact_run_contract_native_exit_and_recovery(self):
        self.approve()
        state = self.assign()
        run = state["runs"]["l1"]
        self.assertEqual({"scope", "lease_id", "item_id", "root_id", "priority", "role", "generation",
                          "approval_generation", "fingerprint", "agent_id", "agent_name", "state", "workspace",
                          "reserved_at", "bound_at", "state_changed_at", "native_status", "native_seen_at",
                          "exit", "exit_attempts", "recovery", "replaced_by", "assigned_todos"}, set(run))
        state, run = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        self.assertEqual("bound", run["state"])
        state, run = self.store.update_native("l1", "running", expected_version=state["version"])
        self.assertEqual("active", run["state"])
        state, attempts = self.store.exit_attempt("l1", expected_version=state["version"])
        self.assertEqual(1, attempts)
        state, recovery = self.store.mark_recovery("l1", "resuming", error_code="native_uncertain",
                                                   expected_version=state["version"])
        self.assertEqual(1, recovery["attempts"])

    def completion(self):
        return {"summary": "done", "coverage": [{"item_id": "i1", "verified": True}],
                "verification": "focused test passed"}

    def test_late_native_observation_never_reopens_a_completed_run(self):
        # run-20261111-105012: the completion receipt landed while the fork was
        # still listed running; the first native observation came after it.
        self.approve()
        state = self.assign()
        state, _ = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        state, _ = self.store.persist_receipt("l1", "completion", self.completion(),
                                              expected_version=state["version"])
        self.assertEqual("terminal", state["runs"]["l1"]["state"])
        for status in ("running", "idle", "waiting", "pending"):
            state, run = self.store.update_native("l1", status, expected_version=state["version"])
            self.assertEqual(("terminal", status), (run["state"], run["native_status"]))
        state, _ = self.store.archive_terminal("l1", {"state": "done", "outcome": "main accepted"},
                                               expected_version=state["version"])
        self.assertNotIn("l1", state["runs"])

    def test_receipt_terminal_survives_every_native_order(self):
        import itertools
        statuses = ("pending", "running", "waiting", "idle", "missing")
        self.approve()
        state = self.store.read()
        cases = 0
        for before in ((), ("running",), ("running", "idle")):
            for after in itertools.permutations(statuses, 2):
                lease = "p%d" % cases
                cases += 1
                state, _ = self.store.record_assignment(SCOPE, lease, manifest(), expected_version=state["version"])
                state, _ = self.store.bind_run(lease, "agent-" + lease, "work-" + lease, expected_version=state["version"])
                for status in before:
                    state, _ = self.store.update_native(lease, status, expected_version=state["version"])
                state, _ = self.store.persist_receipt(lease, "completion", dict(self.completion(), summary=lease),
                                                      expected_version=state["version"])
                for status in after:
                    state, run = self.store.update_native(lease, status, expected_version=state["version"])
                    self.assertEqual("terminal", run["state"], (before, after, status))
                state, _ = self.store.archive_terminal(lease, {"state": "done", "outcome": "main accepted"},
                                                       expected_version=state["version"])
        self.assertEqual(60, cases)

    def test_question_native_failure_can_be_followed_by_live_observation(self):
        self.approve()
        state = self.assign()
        state, _ = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        state, _ = self.store.persist_receipt("l1", "question", {
            "question": "Which branch?", "blocking_todos": ["i1"], "decision_needed": "Choose"
        }, expected_version=state["version"])
        state, _ = self.store.update_native("l1", "failed", parked=True, expected_version=state["version"])
        state, run = self.store.update_native("l1", "running", parked=True, expected_version=state["version"])
        self.assertEqual("running", run["native_status"])
        self.assertEqual("waiting", run["state"])
        self.assertEqual("question", run["exit"]["kind"])

    def test_question_release_hint_is_a_strict_optional_release_pair(self):
        from ciel_runtime_support.work_parallel_receipts import _validate_detail

        paired = {"question": "q", "blocking_todos": ["i1"], "decision_needed": "pick one",
                  "waiting_on": "Ticket answer",
                  "release_hint": {"condition": "Answer recorded", "lookup": "Read ticket"}}
        _validate_detail("question", paired)
        # Existing no-wait histories remain readable, but a supplied hint fragment
        # must not silently turn into a malformed question_wait.
        _validate_detail("question", {k: v for k, v in paired.items()
                                      if k not in ("waiting_on", "release_hint")})
        failures = [
            ({k: v for k, v in paired.items() if k != "waiting_on"},
             "question_wait requires waiting_on and a structured release_hint"),
            ({k: v for k, v in paired.items() if k != "release_hint"},
             "question_wait requires waiting_on and a structured release_hint"),
            ({**paired, "waiting_on": "x" * 121}, "121 chars"),
            ({**paired, "release_hint": {"lookup": "only lookup"}},
             "question release_hint needs condition and lookup"),
            ({**paired, "release_hint": {"condition": "yes", "lookup": "read", "approval": True}},
             "question release_hint needs condition and lookup"),
        ]
        for body, expected in failures:
            with self.subTest(body=body), self.assertRaisesRegex(WorkParallelError, expected):
                _validate_detail("question", body)

    def test_completion_receipt_is_final_against_later_receipts(self):
        self.approve()
        state = self.assign()
        state, _ = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        state, first = self.store.persist_receipt("l1", "completion", self.completion(),
                                                  expected_version=state["version"])
        for kind, body in (("host_salvage", handoff()), ("handoff", handoff()),
                           ("question", {"question": "q", "blocking_todos": [], "decision_needed": "d"})):
            with self.subTest(kind=kind), self.assertRaisesRegex(WorkParallelError, "exit receipt is final"):
                self.store.persist_receipt("l1", kind, body, expected_version=state["version"])
        # The identical completion replay stays idempotent.
        state, same = self.store.persist_receipt("l1", "completion", self.completion(),
                                                 expected_version=state["version"])
        self.assertEqual((first, "terminal", {"kind": "completion", "digest": first}),
                         (same, state["runs"]["l1"]["state"], state["runs"]["l1"]["exit"]))

    def test_handoff_stays_handed_off_and_question_still_resumes(self):
        self.approve()
        state = self.assign("h1")
        state = self.assign("q1", 2)
        for lease in ("h1", "q1"):
            state, _ = self.store.bind_run(lease, "agent-" + lease, "work-" + lease,
                                           expected_version=state["version"])
        state, _ = self.store.persist_receipt("h1", "handoff", handoff(), expected_version=state["version"])
        state, run = self.store.update_native("h1", "running", expected_version=state["version"])
        self.assertEqual("handed_off", run["state"])
        question = {"question": "which API?", "blocking_todos": ["i1"], "decision_needed": "pick one"}
        state, _ = self.store.persist_receipt("q1", "question", question, expected_version=state["version"])
        self.assertEqual("waiting", state["runs"]["q1"]["state"])
        # A question is not an exit: the same worker resumes after its answer.
        state, run = self.store.update_native("q1", "running", expected_version=state["version"])
        self.assertEqual("active", run["state"])

    def test_run_reopened_by_an_older_build_is_restored_to_its_receipt_state(self):
        self.approve()
        state = self.assign()
        state, _ = self.store.bind_run("l1", "agent-1", "work-i1", expected_version=state["version"])
        state, _ = self.store.persist_receipt("l1", "completion", self.completion(),
                                              expected_version=state["version"])
        raw = json.loads(self.store.path.read_text(encoding="utf-8"))
        raw["runs"]["l1"].update(state="active", native_status="idle")
        self.store.path.write_text(json.dumps(raw), encoding="utf-8")
        state = self.store.read()
        state, run = self.store.update_native("l1", "missing", expected_version=state["version"])
        self.assertEqual("terminal", run["state"])

    def test_structured_handoff_is_stored_fetchable_and_absent_from_projection(self):
        self.approve()
        state = self.assign()
        state, receipt_digest = self.store.persist_receipt("l1", "handoff", handoff(),
                                                           expected_version=state["version"])
        self.assertEqual(handoff(), self.store.detail(receipt_digest))
        state, same_digest = self.store.persist_receipt("l1", "handoff", detail=handoff(),
                                                        detail_digest=receipt_digest,
                                                        expected_version=state["version"])
        self.assertEqual(receipt_digest, same_digest)
        projection = self.store.projection(SCOPE)
        self.assertEqual(receipt_digest, projection["receipts"][0]["digest"])
        rendered = json.dumps(projection)
        self.assertNotIn("implemented parser", rendered)
        self.assertNotIn("next_step", rendered)
        before = state["version"]
        state, repeated = self.store.persist_receipt("l1", "handoff", handoff(), expected_version=before)
        self.assertEqual(receipt_digest, repeated)
        self.assertEqual(before, state["version"])

    def test_projection_exposes_only_bounded_question_details_to_host(self):
        self.approve()
        state = self.assign("q1")
        state = self.assign("h1")
        for lease in ("q1", "h1"):
            state, _ = self.store.bind_run(lease, "agent-" + lease, "work-" + lease,
                                           expected_version=state["version"])
        question = {"question": "Which API should this use? " + "x" * 1800,
                    "blocking_todos": ["i1"], "decision_needed": "Pick the API"}
        state, question_digest = self.store.persist_receipt(
            "q1", "question", question, expected_version=state["version"])
        state, _ = self.store.persist_receipt("h1", "handoff", handoff(),
                                              expected_version=state["version"])

        host = self.store.projection(SCOPE, host_view=True)
        self.assertEqual(1, len(host["pending_questions"]), host)
        row = host["pending_questions"][0]
        self.assertEqual(("q1", "agent-q1", 1, question_digest, question["question"],
                          question["decision_needed"], ["i1"]),
                         (row["lease_id"], row["agent_id"], row["generation"],
                          row["question_digest"], row["question"], row["decision_needed"],
                          row["blocking_todos"]))
        self.assertRegex(row["parking_episode"], r"^[0-9a-f]{32}$")
        self.assertNotIn("implemented parser", json.dumps(host["pending_questions"]))
        self.assertNotIn("next_step", json.dumps(host["pending_questions"]))

        model = self.store.projection(SCOPE)
        self.assertEqual([], model["pending_questions"])
        self.assertNotIn("Which API should this use?", json.dumps(model))

        first_episode = row["parking_episode"]
        state, _ = self.store.update_native("q1", "running", expected_version=state["version"])
        self.assertEqual([], self.store.projection(SCOPE, host_view=True)["pending_questions"])
        state, _ = self.store.update_native("q1", "waiting", expected_version=state["version"])
        reparking = self.store.projection(SCOPE, host_view=True)["pending_questions"]
        self.assertNotEqual(first_episode, reparking[0]["parking_episode"])

    def test_pending_question_survives_receipt_header_window(self):
        self.approve()
        state = self.store.read()
        first_digest = None
        for index in range(26):
            lease = "q%02d" % index
            state = self.assign(lease)
            state, _ = self.store.bind_run(lease, "agent-" + lease, "work-" + lease,
                                           expected_version=state["version"])
            state, digest_value = self.store.persist_receipt(
                lease, "question",
                {"question": "which API %d?" % index, "blocking_todos": ["i1"],
                 "decision_needed": "pick one"},
                expected_version=state["version"])
            if first_digest is None:
                first_digest = digest_value

        host = self.store.projection(SCOPE, limit=24, host_view=True)
        self.assertNotIn(first_digest, {row["digest"] for row in host["receipts"]})
        self.assertIn(first_digest, {row["question_digest"] for row in host["pending_questions"]})
        self.assertEqual(24, len(host["pending_questions"]))

    def test_strict_receipt_schema_and_forbidden_run_payload(self):
        self.approve()
        state = self.assign()
        bad = handoff()
        bad["transcript"] = "forbidden"
        with self.assertRaises(WorkParallelError):
            self.store.persist_receipt("l1", "handoff", bad, expected_version=state["version"])
        raw = json.loads(self.store.path.read_text(encoding="utf-8"))
        raw["runs"]["l1"]["reasoning"] = "forbidden"
        self.store.path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaisesRegex(WorkParallelError, "corrupt Work coordination"):
            self.store.read()

    def test_supersede_archives_old_generation_and_terminal_archive_is_bounded_shape(self):
        self.approve()
        state = self.assign("old", 1)
        state = self.assign("new", 2, role="resume")
        state, replacement = self.store.supersede("old", "new", expected_version=state["version"])
        self.assertEqual("new", replacement["lease_id"])
        self.assertNotIn("old", state["runs"])
        self.assertEqual("new", state["archive"][-1]["run"]["replaced_by"])
        completion = {"summary": "done", "coverage": [{"item_id": "i1", "verified": True,
                                                          "evidence_digest": EVIDENCE}],
                      "verification": "focused test passed"}
        state, receipt_digest = self.store.persist_receipt("new", "completion", completion,
                                                           expected_version=state["version"])
        state, row = self.store.archive_terminal("new", {"state": "done", "outcome": "accepted",
                                                          "receipt_digest": receipt_digest, "published": True},
                                                  expected_version=state["version"])
        self.assertNotIn("new", state["runs"])
        self.assertEqual("accepted", row["summary"]["outcome"])

    def test_fixed_diagnostic_codes_and_bounded_projection(self):
        self.approve()
        state = self.assign()
        state, row = self.store.diagnostic(SCOPE, "P2", "capacity", expected_version=state["version"])
        self.assertEqual(1, row["count"])
        state, row = self.store.diagnostic(SCOPE, "P2", "capacity", expected_version=state["version"])
        self.assertEqual(2, row["count"])
        with self.assertRaises(WorkParallelError):
            self.store.diagnostic(SCOPE, "P2", "free text", expected_version=state["version"])
        self.assertEqual(1, len(self.store.projection(SCOPE, limit=1)["runs"]))



def _cap_at_legacy_limit(case):
    """These two budget cases fill the file; keep them at the original 2 MiB size."""
    import unittest.mock as mock
    from ciel_runtime_support import work_parallel_receipts as r
    for name, value in (("MAX_BYTES", 2_097_152), ("HISTORY_TRIM_TARGET", 2_097_152 * 3 // 4)):
        patcher = mock.patch.object(r, name, value)
        patcher.start()
        case.addCleanup(patcher.stop)


class CoordinationHistoryBudgetTests(unittest.TestCase):
    """Celly 2026-11-22: the sidecar held 2,097,109 of 2,097,152 bytes, mostly 1000 archive
    rows and the receipt details of runs that had left `runs`. Nothing ever removed those,
    so every reserve and every fork report failed with "coordination byte limit"."""

    def setUp(self):
        _cap_at_legacy_limit(self)
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / "work-parallel-coordination.json"
        self.store = WorkCoordinationStore(self.path)
        state = self.store.read()
        state = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                   "scope_digest": SCOPE_DIGEST}],
                                          expected_version=state["version"])[0]
        state = self.store.record_assignment(SCOPE, "live", manifest(), expected_version=state["version"])[0]
        state, self.live_receipt = self.store.persist_receipt("live", "question", self.question("live"),
                                                              expected_version=state["version"])

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def question(tag, todos=0):
        return {"question": ("q " + tag + " ").ljust(1900, "x"), "decision_needed": "pick one",
                "blocking_todos": [("t" + str(index)).ljust(200, "y") for index in range(todos)]}

    @staticmethod
    def canonical(state):
        return json.dumps(state, ensure_ascii=False, allow_nan=False, sort_keys=True,
                          separators=(",", ":")).encode("utf-8")

    def write(self, state):
        self.path.write_bytes(self.canonical(state))

    def run_row(self, state, lease, *, at, todos=None):
        row = json.loads(json.dumps(state["runs"]["live"]))
        row.update({"lease_id": lease, "state": "terminal", "exit": None, "reserved_at": at,
                    "state_changed_at": at})
        if todos is not None:
            row["assigned_todos"] = todos
        return row

    def add_receipt(self, state, lease, *, at, tag):
        from ciel_runtime_support.work_parallel_receipts import _sha
        body = self.question(tag)
        key = _sha(body)
        state["details"][key] = {"kind": "question", "body": body}
        state["receipts"][key] = {"digest": key, "lease_id": lease, "kind": "question", "created_at": at}
        return key

    def fill_to_limit(self, state, *, old):
        """Grow old history (archive rows, then receipts of archived-away runs) to the byte limit."""
        from ciel_runtime_support.work_parallel_receipts import MAX_ARCHIVE, MAX_BYTES
        index = 0
        while len(state["archive"]) < MAX_ARCHIVE and len(self.canonical(state)) < MAX_BYTES - 40_000:
            state["archive"].append({"run": self.run_row(state, "arch-%04d" % index, at=old + index),
                                     "summary": {"state": "done", "outcome": "main accepted"},
                                     "archived_at": old + index})
            index += 1
        while True:
            key = self.add_receipt(state, "gone-%04d" % index, at=old + index, tag="gone-%04d" % index)
            if len(self.canonical(state)) > MAX_BYTES - 1_500:
                state["receipts"].pop(key)
                state["details"].pop(key)
                return
            index += 1

    def test_full_history_yields_to_a_new_reservation_and_keeps_live_and_recent_rows(self):
        import time
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        now = time.time()
        state = json.loads(self.path.read_bytes())
        state["archive"].append({"run": self.run_row(state, "recent-arch", at=now - 60),
                                 "summary": {"state": "done", "outcome": "main accepted"},
                                 "archived_at": now - 60})
        recent = self.add_receipt(state, "recent-gone", at=now - 60, tag="recent")
        self.fill_to_limit(state, old=now - 5 * 86400)
        state["archive"].sort(key=lambda row: row["archived_at"])
        self.write(state)
        before = self.store.read()
        todos = [("todo-%03d-" % index).ljust(200, "z") for index in range(100)]
        self.assertGreater(len(self.canonical(before)) + 20_000, MAX_BYTES)

        after = self.store.record_assignment(SCOPE, "next", dict(manifest(2), assigned_todos=todos),
                                             expected_version=before["version"])[0]

        self.assertIn("next", after["runs"])
        self.assertIn("live", after["runs"])
        self.assertIn(self.live_receipt, after["receipts"])
        self.assertIn(self.live_receipt, after["details"])
        self.assertIn(recent, after["receipts"])
        self.assertIn("recent-arch", [row["run"]["lease_id"] for row in after["archive"]])
        size = self.path.stat().st_size
        self.assertLessEqual(size, MAX_BYTES * 3 // 4)
        evicted = len(before["archive"]) - len(after["archive"])
        self.assertGreater(evicted, 0)
        self.assertEqual(before["archive_dropped"] + evicted, after["archive_dropped"])
        # Oldest first: what remains of the old archive is its newest tail.
        kept = [row["run"]["lease_id"] for row in after["archive"]]
        old = [row["run"]["lease_id"] for row in before["archive"]]
        self.assertEqual(old[-len(kept):], kept)
        self.assertEqual(set(after["receipts"]), set(after["details"]))

    def test_live_runs_alone_over_the_limit_still_refuse_and_change_nothing(self):
        import time
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        now = time.time()
        state = json.loads(self.path.read_bytes())
        todos = [("todo-%03d-" % index).ljust(200, "z") for index in range(100)]
        index = 0
        while len(self.canonical(state)) < MAX_BYTES - 25_000:
            row = self.run_row(state, "busy-%04d" % index, at=now - 5 * 86400, todos=todos)
            row["state"] = "active"
            state["runs"][row["lease_id"]] = row
            index += 1
        self.write(state)
        raw = self.path.read_bytes()
        before = self.store.read()
        with self.assertRaisesRegex(WorkParallelError, "coordination byte limit"):
            self.store.record_assignment(SCOPE, "next", dict(manifest(2), assigned_todos=todos[:100]),
                                         expected_version=before["version"])
        self.assertEqual(raw, self.path.read_bytes())


class EndedLeaseRunRetentionTests(unittest.TestCase):
    """Celly 2026-12-02: the sidecar held 2,097,073 of 2,097,152 bytes. Of 638 runs about 600
    belonged to leases the ledger had already ended (331 handed_off+unreported, 264 +orphaned),
    yet `_trim_history` treated every key of `runs` as live, so neither those runs nor their
    receipts were ever evicted and every fork report failed with "coordination byte limit"."""

    TODOS = [("todo-%03d-" % index).ljust(200, "z") for index in range(40)]

    def setUp(self):
        import time
        _cap_at_legacy_limit(self)
        self.now = time.time()
        self.old = self.now - 5 * 86400
        self.tmp = TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "work-parallel-coordination.json"
        self.store = WorkCoordinationStore(self.path)
        self.leases = {}
        state = self.store.read()
        state = self.store.reconcile_roots(SCOPE, [{"root_id": "r1", "phase": "executing",
                                                   "scope_digest": SCOPE_DIGEST}],
                                          expected_version=state["version"])[0]
        self.store.record_assignment(SCOPE, "live", manifest(), expected_version=state["version"])

    def tearDown(self):
        self.tmp.cleanup()

    canonical = staticmethod(CoordinationHistoryBudgetTests.canonical)

    def lease(self, lease_id, state, *, slot=False, observed_at=None, item_id=None):
        row = {"id": lease_id, "scope": SCOPE, "item_id": item_id or "item-" + lease_id, "state": state,
               "slot": slot}
        if state in ("unreported", "orphaned"):
            # The ledger records when it observed the end (terminate_unreported/orphan).
            row["terminal"] = {"reason": state, "proof": "test",
                               "observed_at": self.old if observed_at is None else observed_at}
        self.leases[lease_id] = row

    def write_ledger(self):
        (self.dir / "work-parallel.json").write_text(json.dumps(
            {"schema": 1, "version": 7, "policy": {}, "leases": self.leases, "launches": []}),
            encoding="utf-8")

    def add_run(self, state, lease_id, *, run_state, at, receipt_at=None, kind="handoff"):
        from ciel_runtime_support.work_parallel_receipts import _sha
        row = json.loads(json.dumps(state["runs"]["live"]))
        row.update({"lease_id": lease_id, "state": run_state, "reserved_at": at, "state_changed_at": at,
                    "assigned_todos": self.TODOS, "agent_id": "agent-" + lease_id,
                    "agent_name": "work-" + lease_id})
        body = (dict(handoff(), next_step="resume " + lease_id) if kind == "handoff" else
                {"question": ("q " + lease_id + " ").ljust(1900, "x"), "decision_needed": "pick",
                 "blocking_todos": []})
        key = _sha(body)
        state["details"][key] = {"kind": kind, "body": body}
        state["receipts"][key] = {"digest": key, "lease_id": lease_id, "kind": kind,
                                  "created_at": at if receipt_at is None else receipt_at}
        row["exit"] = {"kind": kind, "digest": key}
        state["runs"][lease_id] = row
        return key

    def fill_with_ended_runs(self, state, *, ledger_state="unreported"):
        """Grow old runs of ended leases (each with its own receipt) up to the byte limit."""
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        index = 0
        while len(self.canonical(state)) < MAX_BYTES - 12_000:
            lease_id = "ended-%04d" % index
            self.add_run(state, lease_id, run_state="handed_off", at=self.old + index)
            self.lease(lease_id, ledger_state)
            index += 1
        return index

    def write(self, state):
        self.path.write_bytes(self.canonical(state))
        self.write_ledger()

    def test_periodic_retention_prunes_old_ended_runs_below_byte_limit(self):
        state = self.store.read()
        self.old = self.now - 40 * 86400
        digest = self.add_run(state, "expired", run_state="handed_off", at=self.old)
        self.lease("expired", "unreported")
        self.add_run(state, "recent", run_state="handed_off", at=self.now - 2 * 86400)
        self.lease("recent", "unreported")
        self.add_run(state, "running", run_state="active", at=self.old)
        self.lease("running", "running", slot=True)
        self.write(state)

        self.assertEqual(1, self.store.expire_history(now=self.now, expected_version=state["version"]))
        after = self.store.read()
        self.assertEqual({"live", "recent", "running"}, set(after["runs"]))
        self.assertNotIn(digest, after["receipts"])
        self.assertNotIn(digest, after["details"])
        snapshot = self.store.path.parent / 'work-coordination-history' / f"{state['version']}.json"
        archived = json.loads(snapshot.read_bytes())
        self.assertEqual(state['runs']['expired'], archived['runs']['expired'])
        self.assertEqual(state['details'][digest], archived['details'][digest])

    def next_assignment(self, before):
        todos = [("todo-%03d-" % index).ljust(200, "z") for index in range(100)]
        return self.store.record_assignment(SCOPE, "next", dict(manifest(2), assigned_todos=todos),
                                            expected_version=before["version"])[0]

    def test_ended_lease_runs_yield_to_a_new_write_and_keep_live_young_and_referenced_runs(self):
        from ciel_runtime_support.work_parallel_receipts import HISTORY_TRIM_TARGET, MAX_BYTES
        state = json.loads(self.path.read_bytes())
        self.lease("live", "running", slot=True)
        # Kept: a lease the ledger has not ended, a slot holder, a young ended run, an ended run
        # whose receipt is young, and ended runs still named by unfinished sidecar rows.
        kept = {}
        for lease_id, ledger_state, slot, at, receipt_at in (
                ("waiting-input", "waiting_input", False, self.old, None),
                ("slot-held", "unreported", True, self.old, None),
                ("young-run", "orphaned", False, self.now - 60, None),
                ("young-receipt", "orphaned", False, self.old, self.now - 60),
                ("stranded-open", "unreported", False, self.old, None),
                ("final-open", "done", False, self.old, None),
                ("p0-open", "orphaned", False, self.old, None),
                ("send-open", "orphaned", False, self.old, None),
                ("recovery-open", "orphaned", False, self.old, None),
                ("boost-row", "orphaned", False, self.old, None),
                ("boost-parked", "unreported", False, self.old, None),
                ("boost-saga", "orphaned", False, self.old, None),
                ("boost-workspace", "orphaned", False, self.old, None),
                ("boost-cleanup", "orphaned", False, self.old, None),
                ("replacement-open", "orphaned", False, self.old, None),
                ("predecessor-open", "unreported", False, self.old, None),
                ("same-item", "orphaned", False, self.old, None),
                ("just-ended", "orphaned", False, self.old, None)):
            kept[lease_id] = self.add_run(state, lease_id, run_state="handed_off", at=at, receipt_at=receipt_at)
            self.lease(lease_id, ledger_state, slot=slot)
        # An old run whose lease the ledger only now observed ended keeps its 24 h.
        self.lease("just-ended", "orphaned", observed_at=self.now - 60)
        # An unfinished review of the same item keeps the item's other runs (lineage evidence).
        self.lease("same-item", "orphaned", item_id="item-shared")
        (self.dir / "work-parallel-stranded-v1.json").write_text(json.dumps({"rows": {
            "stranded-open": {"lease_id": "stranded-open", "replacement_lease_id": None, "state": "pending"},
            "stranded-done": {"lease_id": "ended-0000", "replacement_lease_id": None, "state": "done"}}}),
            encoding="utf-8")
        (self.dir / "work-parallel-finalization.json").write_text(json.dumps({"reviews": {
            "r1": {"lease_id": "final-open", "replacement_lease_id": None, "state": "rework_ready",
                   "scope": SCOPE, "item_id": "item-final-open"},
            "r2": {"lease_id": "ended-0001", "replacement_lease_id": None, "state": "finalized",
                   "scope": SCOPE, "item_id": "item-ended-0001"},
            "r3": {"lease_id": "elsewhere", "replacement_lease_id": "replacement-open", "state": "deciding",
                   "scope": SCOPE, "item_id": "item-shared"}}}), encoding="utf-8")
        (self.dir / "work-parallel-p0.json").write_text(json.dumps({
            "intents": {"i1": {"lease_id": "p0-open", "predecessor_lease_id": None, "state": "bound"},
                        "i2": {"lease_id": "p0-new", "predecessor_lease_id": "predecessor-open",
                               "state": "intent"},
                        "i3": {"lease_id": "ended-0005", "predecessor_lease_id": None, "state": "terminal"}},
            "sends": {"s1": {"lease_id": "send-open", "state": "slot_acquired"},
                      "s2": {"lease_id": "ended-0002", "state": "delivered"}}}), encoding="utf-8")
        (self.dir / "work-parallel-recovery-v1.json").write_text(json.dumps({"attempts": {
            "a1": {"lease_id": "recovery-open", "state": "prepared"},
            "a2": {"lease_id": "ended-0003", "state": "rolled_back"}}}), encoding="utf-8")
        (self.dir / "work-parallel-wait-boost-v1.json").write_text(json.dumps({
            "rows": {"b1": {"lease_id": "boost-row", "state": "boosted"},
                     "b2": {"lease_id": None, "parked_lease_id": "boost-parked", "state": "consuming"},
                     "b3": {"lease_id": "ended-0004", "parked_lease_id": None, "state": "consumed"}},
            "bind_sagas": {"g1": {"lease_id": "boost-saga", "state": "done"}},
            "workspaces": {"w1": {"lease_id": "boost-workspace", "state": "coord_attached"}},
            "cleanups": {"c1": {"lease_id": "boost-cleanup", "state": "done"}}}), encoding="utf-8")
        ended = self.fill_with_ended_runs(state)
        self.write(state)
        before = self.store.read()
        self.assertGreater(len(self.canonical(before)) + 20_000, MAX_BYTES)

        after = self.next_assignment(before)

        self.assertIn("next", after["runs"])
        self.assertIn("live", after["runs"])
        for lease_id, receipt in kept.items():
            self.assertIn(lease_id, after["runs"], lease_id)
            self.assertIn(receipt, after["receipts"], lease_id)
            self.assertIn(receipt, after["details"], lease_id)
        self.assertLessEqual(self.path.stat().st_size, HISTORY_TRIM_TARGET)
        evicted = sorted(key for key in before["runs"] if key not in after["runs"])
        self.assertTrue(evicted and all(key.startswith("ended-") for key in evicted))
        # Oldest first: what remains of the ended runs is their newest tail.
        survivors = sorted(key for key in after["runs"] if key.startswith("ended-"))
        self.assertEqual(["ended-%04d" % index for index in range(ended - len(survivors), ended)], survivors)
        # An evicted run takes every receipt/detail it owned; nothing else is orphaned.
        self.assertFalse(any(row["lease_id"] in evicted for row in after["receipts"].values()))
        self.assertEqual(set(after["receipts"]), set(after["details"]))
        self.assertEqual(before["archive_dropped"] + len(evicted), after["archive_dropped"])

    def test_ledger_unreadable_keeps_every_run_and_still_refuses(self):
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state)
        self.write(state)
        (self.dir / "work-parallel.json").write_text("{not json", encoding="utf-8")
        raw = self.path.read_bytes()
        before = self.store.read()
        self.assertGreater(len(raw) + 20_000, MAX_BYTES)
        with self.assertRaisesRegex(WorkParallelError, "coordination byte limit"):
            self.next_assignment(before)
        self.assertEqual(raw, self.path.read_bytes())

    def test_unreadable_sidecar_keeps_every_run_and_still_refuses(self):
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state)
        self.write(state)
        (self.dir / "work-parallel-stranded-v1.json").write_text("{broken", encoding="utf-8")
        raw = self.path.read_bytes()
        before = self.store.read()
        with self.assertRaisesRegex(WorkParallelError, "coordination byte limit"):
            self.next_assignment(before)
        self.assertEqual(raw, self.path.read_bytes())

    def test_a_lease_the_ledger_has_not_ended_is_never_evicted(self):
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state, ledger_state="waiting_input")
        self.write(state)
        raw = self.path.read_bytes()
        before = self.store.read()
        with self.assertRaisesRegex(WorkParallelError, "coordination byte limit"):
            self.next_assignment(before)
        self.assertEqual(raw, self.path.read_bytes())

    def test_ledger_can_trim_the_terminal_lease_once_its_run_is_gone(self):
        from ciel_runtime_support.work_parallel import _protected_terminal_leases
        state = json.loads(self.path.read_bytes())
        self.lease("live", "running", slot=True)
        self.fill_with_ended_runs(state)
        self.write(state)
        after = self.next_assignment(self.store.read())
        evicted = [key for key in self.leases if key.startswith("ended-") and key not in after["runs"]]
        protected = _protected_terminal_leases(self.dir / "work-parallel.json")
        self.assertTrue(evicted)
        self.assertFalse(set(evicted) & protected)
        self.assertIn("live", protected)

    def assert_refused_unchanged(self):
        raw = self.path.read_bytes()
        before = self.store.read()
        with self.assertRaisesRegex(WorkParallelError, "coordination byte limit"):
            self.next_assignment(before)
        self.assertEqual(raw, self.path.read_bytes())

    def test_runs_missing_from_the_ledger_are_kept(self):
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state)
        self.write(state)
        self.leases = {}
        self.write_ledger()
        self.assert_refused_unchanged()

    def test_no_ledger_file_evicts_no_run(self):
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state)
        self.write(state)
        (self.dir / "work-parallel.json").unlink()
        self.assert_refused_unchanged()

    def test_legacy_wait_boost_shape_and_reserved_done_runs(self):
        state = json.loads(self.path.read_bytes())
        self.lease("live", "running", slot=True)
        self.add_run(state, "reserved-done", run_state="reserved", at=self.old - 10)
        self.lease("reserved-done", "done")
        self.fill_with_ended_runs(state)
        self.write(state)
        # A legacy wait-boost file has only rows/history: absent containers are skipped.
        (self.dir / "work-parallel-wait-boost-v1.json").write_text(json.dumps(
            {"schema": 1, "version": 3, "rows": {}, "history": []}), encoding="utf-8")
        after = self.next_assignment(self.store.read())
        self.assertNotIn("reserved-done", after["runs"])
        self.assertIn("next", after["runs"])

    def test_bad_sidecar_does_not_block_a_write_that_archive_trimming_already_fits(self):
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        state = json.loads(self.path.read_bytes())
        index = 0
        while len(self.canonical(state)) < MAX_BYTES - 12_000:
            state["archive"].append({"run": dict(state["runs"]["live"], lease_id="arch-%04d" % index,
                                                 state="terminal", assigned_todos=self.TODOS),
                                     "summary": {"state": "done", "outcome": "main accepted"},
                                     "archived_at": self.old + index})
            index += 1
        self.write(state)
        for raw in (b"\xff{", b"[" * 100_000):
            (self.dir / "work-parallel-stranded-v1.json").write_bytes(raw)
            before = self.store.read()
            after = self.next_assignment(before)
            self.assertIn("next", after["runs"])
            state = json.loads(self.path.read_bytes())
            state["runs"].pop("next")
            while len(self.canonical(state)) < MAX_BYTES - 12_000:
                state["archive"].append({"run": dict(state["runs"]["live"], lease_id="more-%04d" % index,
                                                     state="terminal", assigned_todos=self.TODOS),
                                         "summary": {"state": "done", "outcome": "main accepted"},
                                         "archived_at": self.old + index})
                index += 1
            self.write(state)

    def test_bad_sidecar_bytes_refuse_when_runs_must_go(self):
        state = json.loads(self.path.read_bytes())
        self.fill_with_ended_runs(state)
        self.write(state)
        for raw in (b"\xff{", b"[" * 100_000):
            (self.dir / "work-parallel-p0.json").write_bytes(raw)
            self.assert_refused_unchanged()

    def pad_to(self, state, size):
        """Pad the protected live run's todo list until the canonical file is exactly ``size`` bytes."""
        todos = state["runs"]["live"]["assigned_todos"]
        while True:
            deficit = size - len(self.canonical(state))
            if deficit == 0:
                return
            if todos and 0 < len(todos[-1]) + deficit <= 200:
                todos[-1] = "p" * (len(todos[-1]) + deficit)  # changes the size by exactly `deficit`
            elif deficit > 0:
                todos.append("p" * min(200, max(1, deficit - 3)))
            else:
                self.fail("cannot pad to an exact size")

    def test_a_run_this_write_changes_is_never_evicted(self):
        from ciel_runtime_support.work_parallel_receipts import MAX_BYTES
        state = json.loads(self.path.read_bytes())
        self.lease("live", "running", slot=True)
        self.fill_with_ended_runs(state)
        # exit_attempt changes only a counter (no time field); 9 -> 10 adds one byte.
        state["runs"]["ended-0000"]["exit_attempts"] = 9
        state["runs"]["live"]["assigned_todos"] = []
        self.pad_to(state, MAX_BYTES)
        self.write(state)
        before = self.store.read()
        after, attempts = self.store.exit_attempt("ended-0000", expected_version=before["version"])
        self.assertEqual(10, attempts)
        self.assertIn("ended-0000", after["runs"])
        self.assertNotIn("ended-0001", after["runs"])

    def test_celly_shape_completion_receipt_on_a_running_lease_succeeds(self):
        from ciel_runtime_support.work_parallel_receipts import HISTORY_TRIM_TARGET, MAX_BYTES
        state = json.loads(self.path.read_bytes())
        self.lease("live", "running", slot=True)
        self.fill_with_ended_runs(state)
        state["runs"]["live"]["assigned_todos"] = []
        self.pad_to(state, MAX_BYTES - 79)  # Celly: 2,097,073 bytes
        self.write(state)
        before = self.store.read()
        detail = {"summary": "done ".ljust(1500, "s"), "verification": "checked ".ljust(1500, "v"),
                  "coverage": [{"item_id": "i1", "verified": True}]}
        after, receipt = self.store.persist_receipt("live", "completion", detail,
                                                    expected_version=before["version"])
        self.assertIn(receipt, after["receipts"])
        self.assertEqual("terminal", after["runs"]["live"]["state"])
        self.assertLessEqual(self.path.stat().st_size, HISTORY_TRIM_TARGET)


if __name__ == "__main__":
    unittest.main()
