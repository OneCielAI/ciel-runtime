"""Focused temporary-ledger/router/host tests; never start runtime sessions."""

import json
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support.work_parallel import WorkParallelStore, WorkParallelError

SECRET = "test-host-secret-" * 3
SCOPE = "claude:test"


def _make_env(tmp_path):
    store = WorkParallelStore(tmp_path / "ledger.json")
    board = {
        "version": 7,
        "phase": "executing",
        "active_root": "n1",
        "focus_ids": [],
        "nodes": [
            {
                "id": "n1",
                "parent_id": None,
                "title": "Product goal",
                "ref": "PRD",
                "phase": "executing",
                "status": "pending",
                "updated_at": 1,
                "priority": "P1",
                "note": "Ship the exact approved checkout behavior.",
            },
            {
                "id": "n2",
                "parent_id": "n1",
                "title": "Checkout phase",
                "status": "pending",
                "updated_at": 1,
            },
            {
                "id": "n3",
                "parent_id": "n2",
                "title": "Fix payment retry",
                "ref": "PAY-227",
                "status": "pending",
                "updated_at": 1,
            },
        ],
    }

    class Board:
        def read(self):
            return board

        def transaction(self, mutate, *, expected_version=None):
            import copy

            current = copy.deepcopy(board)
            if expected_version is not None and expected_version != current["version"]:
                raise Exception(
                    f"the plan changed (stored version {current['version']}, expected {expected_version}); "
                    "call work_status and retry"
                )
            working = copy.deepcopy(current)
            result = mutate(working)
            if working != current:
                working["version"] = current["version"] + 1
                board.clear()
                board.update(working)
                return board, result
            return current, result

    # These fixtures report completions with no review records (work_fork_reviews has its own tests).
    config = {"work_parallel_host": {"token": SECRET, "capability_ready": True}, "work_fork_review_min": 0}

    def run(name, host=None, **args):
        args.setdefault("expected_version", store.read()["version"])
        if host is not None:
            args["_host"] = {"token": SECRET, **host}
        with patch.object(m, "ledger", return_value=store):
            return json.loads(
                m.run("work_parallel_" + name, args, Board(), SCOPE, config, None)
            )

    return store, board, config, run


def launch(env):
    s, b, c, run = env
    run("configure", {}, changes={"enabled": True})
    r = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
    run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=r["lease_id"])
    return r["lease_id"]












def _git(cwd, *args):
    import subprocess

    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _write_doc(store, doc):
    """Replace a fixture ledger; a migrated store writes through its backend."""
    backend = getattr(store, "_sqlite", None)
    if backend is None:
        store.path.write_text(json.dumps(doc), encoding="utf-8")
        return
    def apply(d):
        current = d["version"]
        d.clear()
        d.update(doc)
        d["version"] = current
    backend.change(apply, backend.read()["version"])


def _read_doc(store):
    if getattr(store, "_sqlite", None) is not None:
        return store.read()
    return json.loads(store.path.read_text(encoding="utf-8"))

def _legacy_reviewer(store, item_id, host_id, *, plan_version=7, ident="legacy-reviewer"):
    """A submitted reviewer row exactly as 4eebfdc/5c91ea8 builds persisted it.

    New reviewer reservations are retired; legacy rows must still be readable
    and consumable by acceptance.
    """
    doc = store.read()
    doc["leases"][ident] = {
        "id": ident, "scope": SCOPE, "item_id": item_id, "priority": "P1", "created_at": 1,
        "role": "reviewer", "mode": "fork", "plan_version": plan_version, "state": "submitted",
        "host_id": host_id, "slot": False, "usage": 0, "artifact": "b" * 64, "rework": 0,
        "evidence": "independent findings", "idle_proof": "independent findings",
        "cleanup_proof": None, "report_hash": None,
    }
    # Fixtures keep a JSON ledger on disk; a migrated one writes through SQLite.
    if getattr(store, "_sqlite", None) is not None:
        store._sqlite.change(lambda d: d["leases"].__setitem__(ident, doc["leases"][ident]), doc["version"])
    else:
        store.path.write_text(json.dumps(doc), encoding="utf-8")
    return ident


def _accepted_worker(env, tmp_path):
    s, b, c, run = env
    repo = tmp_path / "repo"
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", str(remote))
    _git(tmp_path, "init", str(repo))
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.invalid")
    (repo / "f").write_text("x")
    _git(repo, "add", "f")
    _git(repo, "commit", "-m", "fixture")
    _git(repo, "remote", "add", "origin", str(remote))
    target = repo / ".claude" / "worktrees" / "w1"
    _git(repo, "worktree", "add", "-b", "w1", str(target))
    ident = launch(env)
    run(
        "event",
        {"agent_id": "agent-1"},
        event="result",
        lease_id=ident,
        plan_version=7,
        artifact="a" * 64,
        evidence="r",
    )
    for event in ("verify", "review"):
        run(
            "event",
            {},
            event=event,
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="checked",
        )
    reviewer = _legacy_reviewer(s, "n1", "reviewer-1")
    run(
        "event",
        {},
        event="accept",
        lease_id=ident,
        reviewer_lease_id=reviewer,
        plan_version=7,
        artifact="a" * 64,
        evidence="ok",
    )
    run(
        "event",
        {"state": "idle", "proof": "terminal"},
        event="reconcile",
        lease_id=ident,
    )
    return ident, repo, target








def _workspace_host(ident, target):
    return {
        "workspace_binding": {
            "host_id": "agent-1",
            "lease_id": ident,
            "idle": True,
            "path": str(target),
        }
    }






class WorkParallelMCPTests(unittest.TestCase):
    def test_worker_report_schema_requires_identity_capability_and_event(self):
        row = next(row for row in m.schemas() if row["name"] == "work_parallel_report")
        schema = row["inputSchema"]
        self.assertEqual(["lease_id", "worker_token", "event"], schema["required"])
        self.assertIn("detail", schema["properties"])
        for phrase in ("detail.waiting_on", "detail.release_hint", "condition", "lookup",
                       "Pairless or malformed", "never pass item_id, answer, approval",
                       "plain question may omit"):
            self.assertIn(phrase, row["description"])

    def test_worker_report_schema_states_event_artifact_and_detail_contracts(self):
        # ciel-kimbob 2026-12-09: 154 of 211 fork reports sent a file path as
        # artifact and 22 sent event "complete"; the schema said neither.
        props = next(row for row in m.schemas() if row["name"] == "work_parallel_report")["inputSchema"]["properties"]
        self.assertEqual(["question", "completion", "handoff"], props["event"]["enum"])
        self.assertEqual("^[0-9a-f]{64}$", props["artifact"]["pattern"])
        self.assertIn("SHA-256 hex digest", props["artifact"]["description"])
        self.assertIn("file paths in evidence", props["artifact"]["description"])
        for phrase in ("actual result-file bytes", "git rev-parse HEAD", "40-character",
                       "same lease and event", "Do not hash or pad"):
            self.assertIn(phrase, props["artifact"]["description"])
        for phrase in ("summary, coverage: [{item_id, verified}], verification",
                       "done, remaining, blockers, next_step, workspace",
                       "question, blocking_todos, decision_needed"):
            self.assertIn(phrase, props["detail"]["description"])
        # The shared definitions stay plain for the coordinator's event tool.
        event_props = next(row for row in m.schemas() if row["name"] == "work_parallel_event")["inputSchema"]["properties"]
        self.assertEqual({"type": "string"}, event_props["event"])
        self.assertEqual({"type": "string"}, event_props["artifact"])

    def test_event_schema_keeps_host_fork_attribution_names_out(self):
        # names/ids are the host's rework_fork_attribution/fork_identity
        # arguments; the host passes them outside the model schema.
        schema = next(row for row in m.schemas() if row["name"] == "work_parallel_event")["inputSchema"]
        self.assertNotIn("names", schema["properties"])
        self.assertNotIn("ids", schema["properties"])

    def test_each_tool_schema_lists_only_its_own_arguments(self):
        # 2026-12-09: six tools carried one shared ~60-argument schema (29.5 % of
        # a session's router tool bytes); each now declares only what a model
        # call of that tool uses.
        from ciel_runtime_support.work_parallel_schemas import TOOL_FIELDS
        tools = {row["name"]: row["inputSchema"] for row in m.schemas()}
        self.assertEqual({}, tools["work_parallel_status"]["properties"])
        self.assertEqual({"changes", "expected_version"}, set(tools["work_parallel_configure"]["properties"]))
        self.assertEqual({"item_id", "priority", "role", "review_min", "expected_version"},
                         set(tools["work_parallel_run"]["properties"]))
        self.assertEqual({"lease_id", "worker_token", "event", "evidence", "artifact", "detail", "detail_digest"},
                         set(tools["work_parallel_report"]["properties"]))
        self.assertEqual({"lease_id", "decision", "decision_id", "evidence", "expected_finalization_version",
                          "expected_review_pin", "findings", "rework_instructions", "sow_addendum",
                          "qa_verdicts", "evidence_checked", "rework"},
                         set(tools["work_parallel_item_review"]["properties"]))
        for name, fields in TOOL_FIELDS.items():
            with self.subTest(tool=name):
                self.assertEqual(set(fields), set(tools[name]["properties"]))
        host_only = {"projection", "host_id", "models_only", "for_model", "attempt_id", "dispatch_name",
                     "agent_id", "state", "proof", "names", "ids", "rows", "complete", "recovery_outcome",
                     "recovery_ledger_after_version", "attempt_receipt", "recovery_kind", "message_text",
                     "native_name", "rollback_receipt_digest", "operation_digest", "related_lease_id",
                     "expected_evidence_version", "source", "scope", "results", "operation", "preview_digest",
                     "observation"}
        for name, schema in tools.items():
            if name == "work_discovery_pickup":
                continue
            with self.subTest(tool=name):
                self.assertFalse(host_only & set(schema["properties"]))
        main_events = set(tools["work_parallel_event"]["properties"])
        for field in ("event", "lease_id", "expected_version", "reason", "evidence", "generation", "detail_digest",
                      "clear_wait", "expected_board_version", "add_refs", "remove_refs", "workspace", "remote_ref"):
            self.assertIn(field, main_events)
        size = sum(len(json.dumps(row, ensure_ascii=False).encode()) for row in m.schemas())
        # Headroom for work_parallel_report detail.reviews/review_skip_reason/completion fields.
        self.assertLess(size, 12600)

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name)
        self.env = _make_env(self.tmp_path)

    def test_managed_workspace_launch_binding_and_idle_evidence(self):
        store, board, config, run = self.env
        repo = self.tmp_path / "owned"
        _git(self.tmp_path, "init", str(repo))
        _git(repo, "config", "user.name", "fixture")
        _git(repo, "config", "user.email", "fixture@example.invalid")
        (repo / "f").write_text("fixture")
        _git(repo, "add", "f")
        _git(repo, "commit", "-m", "fixture")
        from ciel_runtime_support import runtime_paths
        from ciel_runtime_support.work_parallel_workspace import observe
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            run("configure", {}, changes={"enabled": True})
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            ident = reserved["lease_id"]
            self.assertTrue(Path(reserved["workspace"]["path"]).is_dir())
            coordinated = m.coordination(store).read()["runs"][ident]["workspace"]
            self.assertEqual({key: reserved["workspace"][key] for key in ("path", "branch", "head")}, coordinated)
            run("event", {"host_id": "native-worker", "agent_name": "owned-name"}, event="bind", lease_id=ident)
            self.assertEqual(store.read()["leases"][ident]["agent_name"], "owned-name")
            run("event", {"state": "idle", "proof": "native terminal"}, event="reconcile", lease_id=ident)
            record = observe(repo, ident)
            self.assertTrue(record["idle"])
            self.assertEqual(record["host_id"], "native-worker")

    def test_host_salvage_persists_structured_receipt_before_unreported(self):
        store, board, config, run = self.env
        repo = self.tmp_path / "salvage-repo"
        _git(self.tmp_path, "init", str(repo))
        _git(repo, "config", "user.name", "fixture")
        _git(repo, "config", "user.email", "fixture@example.invalid")
        (repo / "f").write_text("fixture")
        _git(repo, "add", "f")
        _git(repo, "commit", "-m", "fixture")
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=reserved["lease_id"])
            Path(reserved["workspace"]["path"], "partial.txt").write_text("partial")
            salvaged = run("event", {"proof": "native terminal"}, event="host_salvage",
                           lease_id=reserved["lease_id"], reason="missing exit report")
            self.assertTrue(salvaged["salvaged"])
            detail = m.coordination(store).detail(salvaged["receipt_digest"])
            self.assertEqual(["n1"], detail["remaining"])
            self.assertIn("partial.txt", detail["workspace"]["changed_files"])
            run("event", {"proof": "salvage " + salvaged["receipt_digest"]},
                event="unreported", lease_id=reserved["lease_id"])
            self.assertEqual("unreported", store.read()["leases"][reserved["lease_id"]]["state"])

    def test_fork_diagnosis_is_read_only_and_exposes_only_error_summary(self):
        store, _, _, run = self.env
        ident = launch(self.env)
        before = store.read()
        coord_before = m.coordination(store).read()
        diagnostic = {'status_code': 402, 'reason': 'upstream_payment_required', 'private': 'omit'}
        with patch('ciel_runtime_support.work_fork_api_retry.inspect_running_forks',
                   return_value={ident: diagnostic}):
            result = run('event', {'internal': True}, event='fork_diagnose', lease_id=ident)
        self.assertEqual('running', result['state'])
        self.assertEqual(402, result['api_error']['status_code'])
        self.assertNotIn('private', result['api_error'])
        self.assertEqual(before, store.read())
        self.assertEqual(coord_before, m.coordination(store).read())

    def test_fork_diagnosis_reports_a_stale_running_observation_as_unknown(self):
        # Betty 2026-12-15: native_status "running" last observed 20 min earlier
        # was read by main as a live fork; the fork ended 5 min later.
        store, _, _, run = self.env
        ident = launch(self.env)
        coord = m.coordination(store)
        state = coord.read()
        state["runs"][ident].update(native_status="running", native_seen_at=time.time() - 1200)
        with patch.object(m, "coordination", return_value=SimpleNamespace(read=lambda: state)):
            stale = run('event', {'internal': True}, event='fork_diagnose', lease_id=ident)
        self.assertEqual("unknown_stale", stale["native_status"])
        self.assertEqual("running", stale["native_status_observed"])
        self.assertFalse(stale["native_observation_fresh"])
        self.assertGreaterEqual(stale["native_seen_age_seconds"], 1199)
        state["runs"][ident].update(native_seen_at=time.time() - 5)
        with patch.object(m, "coordination", return_value=SimpleNamespace(read=lambda: state)):
            fresh = run('event', {'internal': True}, event='fork_diagnose', lease_id=ident)
        self.assertEqual("running", fresh["native_status"])
        self.assertTrue(fresh["native_observation_fresh"])
        state["runs"][ident].update(native_status="completed", native_seen_at=time.time() - 1200)
        with patch.object(m, "coordination", return_value=SimpleNamespace(read=lambda: state)):
            ended = run('event', {'internal': True}, event='fork_diagnose', lease_id=ident)
        # An ended observation stays an end however old it is, but it is
        # marked as old: it does not show the fork is stopped now.
        self.assertEqual("completed", ended["native_status"])
        self.assertFalse(ended["native_observation_fresh"])

    def test_failed_native_running_lease_names_main_takeover_instead_of_diagnostic_loop(self):
        store, board, _, run = self.env
        ident = launch(self.env)
        coord = m.coordination(store)
        coord.update_native(ident, "failed", expected_version=coord.read()["version"])
        action = run("event", {"internal": True}, event="fork_diagnose", lease_id=ident)["recovery"]
        self.assertEqual("main_takeover", action["event"])
        self.assertEqual("available", action["state"])
        self.assertEqual("SendMessage", action["resume"]["tool"])
        taken = run("event", {"internal": True}, event="main_takeover", lease_id=ident,
                    reason="continue failed item")
        self.assertEqual("main_takeover", taken["state"])
        self.assertFalse(store.read()["leases"][ident]["slot"])

    def test_agent_recovers_ended_lease_with_pinned_sqlite_version(self):
        store, board, _, run = self.env
        store.migrate_storage()
        ident = launch(self.env)
        host = {"internal": True}
        def diagnose():
            return run("event", host, event="fork_diagnose", lease_id=ident)["recovery"]
        def recover(version):
            return run("event", host, event="recover_ended_fork", lease_id=ident,
                       reason="resume unfinished work", expected_version=version)
        self.assertEqual("unavailable", diagnose()["state"])
        with self.assertRaisesRegex(WorkParallelError, "cannot be recovered"):
            recover(store.read()["version"])
        coord = m.coordination(store)
        coord.update_native(ident, "idle", expected_version=coord.read()["version"])
        salvage = run("event", host, event="host_salvage", lease_id=ident, reason="ended")
        run("event", {"proof": "salvage " + salvage["receipt_digest"]}, event="unreported", lease_id=ident)
        import copy
        before = copy.deepcopy(board)
        action = diagnose()
        self.assertEqual("recover_ended_fork", action["event"])
        self.assertTrue(next(r for r in run("status")["forks"]["ended"] if r["lease_id"] == ident)["recovery_candidate"])
        from ciel_runtime_support.work_lease_takeover import take_over
        with self.assertRaisesRegex(WorkParallelError, "not this conversation"):
            take_over(store, coord, "claude:other", ident, "fixture",
                      expected_version=action["expected_version"], recovery=True)
        before_receipts = coord.read()
        with self.assertRaisesRegex(WorkParallelError, "ledger changed"):
            recover(action["expected_version"] - 1)
        self.assertEqual(before_receipts, coord.read())
        result = recover(action["expected_version"])
        self.assertEqual("main_takeover", result["state"])
        self.assertEqual(before, board)
        self.assertTrue(recover(action["expected_version"])["replayed"])
        reopened = WorkParallelStore(store.path)
        self.assertEqual("main_takeover", reopened.read()["leases"][ident]["terminal"]["reason"])

    def test_ledger_takeover_fences_exact_unbound_reservation(self):
        store, _, _, run = self.env
        store.migrate_storage()
        reserved = run('event', {'fork': True}, event='reserve', item_id='n1', priority='P1')
        ident = reserved['lease_id']
        for host in ({}, {'internal': True, 'agent_id': 'worker'}):
            with self.assertRaisesRegex(WorkParallelError, 'main session ledger takeover'):
                run('event', host, event='ledger_takeover', lease_id=ident, reason='fixture')
        with patch.object(m, 'ledger', return_value=store):
            with self.assertRaisesRegex(WorkParallelError, "not this conversation's"):
                m.run('work_parallel_event', {'event': 'ledger_takeover', 'lease_id': ident,
                      'reason': 'fixture', '_host': {'token': SECRET, 'internal': True}},
                      None, 'claude:other', self.env[2], None)
        self.assertIn(ident, store.read()['leases'])
        with patch.object(m.p0_state(store).__class__, 'approval_intent', return_value={'state': 'spawning'}):
            with self.assertRaisesRegex(WorkParallelError, 'P0 launch in progress'):
                run('event', {'internal': True}, event='ledger_takeover', lease_id=ident, reason='fixture')
        self.assertIn(ident, store.read()['leases'])
        taken = run('event', {'internal': True}, event='ledger_takeover', lease_id=ident, reason='fixture')
        self.assertEqual(('main_takeover', 'active', True, []),
                         (taken['state'], taken['takeover'], taken['released'], taken['pending']))
        lease = store.read()['leases'][ident]
        self.assertEqual(('unreported', None, False, 'main_takeover'),
                         (lease['state'], lease['host_id'], lease['slot'], lease['terminal']['reason']))
        self.assertNotIn(ident, m.coordination(store).read()['runs'])
        with self.assertRaisesRegex(WorkParallelError, 'main_takeover_release'):
            run('event', {'fork': True}, event='reserve', item_id='n1', priority='P1')
        status = run('status', {'internal': True})
        self.assertEqual(0, status['active_by_priority']['P1'])
        self.assertIn(ident, [row['lease_id'] for row in status['takeovers']])
        diagnosis = run('event', {'internal': True}, event='fork_diagnose', lease_id=ident)
        self.assertIsNone(diagnosis['agent_id'])
        self.assertEqual('already_taken_over', diagnosis['recovery']['state'])
        run('event', {'internal': True}, event='main_takeover_release', lease_id=ident,
            reason='return unfinished work')
        self.assertEqual('main_takeover_released', store.read()['leases'][ident]['terminal']['reason'])
        next_lease = run('event', {'fork': True}, event='reserve', item_id='n1', priority='P1')['lease_id']
        run('event', {'internal': True}, event='ledger_takeover', lease_id=next_lease, reason='main finishes')
        run('event', {'internal': True}, event='main_takeover_done', lease_id=next_lease, reason='main finished')
        self.assertEqual('main_takeover_done', store.read()['leases'][next_lease]['terminal']['reason'])

    def test_main_takeover_retires_the_fork_and_keeps_its_workspace(self):
        # 2026-12-02: a fork that cannot proceed must not stop the item. Main
        # takes the item over, keeps the observed workspace, and resumes the
        # delegation gate only when it records the takeover finished.
        store, board, config, run = self.env
        repo = self.tmp_path / "takeover-repo"
        _git(self.tmp_path, "init", str(repo))
        _git(repo, "config", "user.name", "fixture")
        _git(repo, "config", "user.email", "fixture@example.invalid")
        (repo / "f").write_text("fixture")
        _git(repo, "add", "f")
        _git(repo, "commit", "-m", "fixture")
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            lease_id = reserved["lease_id"]
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=lease_id)
            Path(reserved["workspace"]["path"], "partial.txt").write_text("partial")
            with self.assertRaisesRegex(WorkParallelError, "main session takeover"):
                run("event", {"agent_id": "native-worker"}, event="main_takeover",
                    lease_id=lease_id, reason="fork blocked")
            from ciel_runtime_support import work_parallel_workspace
            original_observe = work_parallel_workspace.salvage_observe
            def large_diff(*args, **kwargs):
                return {**original_observe(*args, **kwargs), "diff_stat": "x" * 4709}
            with patch.object(work_parallel_workspace, "salvage_observe", side_effect=large_diff):
                taken = run("event", {"internal": True}, event="main_takeover",
                            lease_id=lease_id, reason="fork blocked on its workspace")
            self.assertEqual("active", taken["takeover"])
            self.assertEqual(reserved["workspace"]["path"], taken["workspace"]["path"])
            self.assertIn("partial.txt", taken["workspace"]["changed_files"])
            lease = store.read()["leases"][lease_id]
            self.assertEqual(("unreported", False, "main_takeover"),
                             (lease["state"], lease["slot"], lease["terminal"]["reason"]))
            detail = m.coordination(store).detail(taken["receipt_digest"])
            self.assertEqual(["n1"], detail["remaining"])
            path = reserved["workspace"]["path"]
            for step in (taken["next_step"], detail["next_step"]):
                # The path as recorded, not a repr() with doubled backslashes.
                self.assertIn(f'"{path}"', step)
                self.assertIn("work_status(item_id='n1')", step)
            self.assertIn(lease_id, detail["next_step"])
            self.assertEqual({"tool": "work_status", "item_id": "n1"}, taken["read_item"])
            self.assertEqual(path, taken["workspace_path"])
            self.assertNotIn("workspace_recorded", taken)
            projection = run("status", {"internal": True})
            self.assertEqual([{"lease_id": lease_id, "item_id": "n1",
                               "workspace": reserved["workspace"]["path"]}],
                             [{key: row[key] for key in ("lease_id", "item_id", "workspace")}
                              for row in projection["takeovers"]])
            run("event", {"internal": True}, event="main_takeover_done",
                lease_id=lease_id, reason="main finished the item")
            self.assertEqual([], run("status", {"internal": True})["takeovers"])
            # An item whose fork already ended without a result (handoff) stays
            # unfinished; main can take that lease over and keep working.
            again = run("event", {"internal": True}, event="main_takeover",
                        lease_id=lease_id, reason="fork handed off, item unfinished")
            self.assertEqual("active", again["takeover"])
            self.assertEqual("main_takeover", store.read()["leases"][lease_id]["terminal"]["reason"])

    def _takeover_repo(self):
        repo = self.tmp_path / "recovery-repo"
        _git(self.tmp_path, "init", str(repo))
        _git(repo, "config", "user.name", "fixture")
        _git(repo, "config", "user.email", "fixture@example.invalid")
        (repo / "f").write_text("fixture")
        _git(repo, "add", "f")
        _git(repo, "commit", "-m", "fixture")
        return repo

    def test_takeover_without_an_observation_keeps_the_path_and_claims_no_clean_state(self):
        # Barcode n194: main must get the exact worktree even when it cannot be
        # observed, and never a made-up dirty=False/changed_files=[].
        store, _, _, run = self.env
        repo = self._takeover_repo()
        from ciel_runtime_support import runtime_paths, work_parallel_workspace
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            lease_id, path = reserved["lease_id"], reserved["workspace"]["path"]
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=lease_id)
            broken = work_parallel_workspace.WorkspaceError("observe broke")
            with patch.object(work_parallel_workspace, "salvage_observe", side_effect=broken):
                taken = run("event", {"internal": True}, event="main_takeover",
                            lease_id=lease_id, reason="fork blocked")
            self.assertIsNone(taken["workspace"])
            recorded = taken["workspace_recorded"]
            self.assertEqual((path, True, False, "observe broke"), (
                recorded["path"], recorded["exists"], recorded["observed"], recorded["observation_error"]))
            self.assertIn(f'"{path}"', taken["next_step"])
            self.assertIn("not observed (observe broke)", taken["next_step"])
            self.assertIsNone(m.coordination(store).detail(taken["receipt_digest"])["workspace"])
            replay = run("event", {"internal": True}, event="recover_ended_fork", lease_id=lease_id,
                         reason="again", expected_version=store.read()["version"])
            self.assertTrue(replay["replayed"])
            self.assertEqual(path, replay["workspace_path"])
            self.assertFalse(replay["workspace_recorded"]["observed"])
            self.assertIn(f'"{path}"', replay["next_step"])
            diagnosis = run("event", {"internal": True}, event="fork_diagnose", lease_id=lease_id)
            self.assertEqual(path, diagnosis["workspace"]["path"])
            self.assertEqual({"tool": "work_status", "item_id": "n1"}, diagnosis["read_item"])
            self.assertEqual({"tool": "work_status", "item_id": "n1"}, diagnosis["recovery"]["read_item"])

    def test_takeover_survives_an_observation_the_system_refuses(self):
        store, _, _, run = self.env
        repo = self._takeover_repo()
        from ciel_runtime_support import runtime_paths, work_parallel_workspace
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            lease_id, path = reserved["lease_id"], reserved["workspace"]["path"]
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=lease_id)
            with patch.object(work_parallel_workspace, "salvage_observe",
                              side_effect=PermissionError("Access is denied")), \
                    patch("ciel_runtime_support.work_lease_takeover.os.path.isdir", return_value=False):
                taken = run("event", {"internal": True}, event="main_takeover",
                            lease_id=lease_id, reason="fork blocked")
        self.assertEqual("main_takeover", taken["state"])
        self.assertEqual(path, taken["workspace_path"])
        self.assertIn("Access is denied", taken["next_step"])
        # An unreadable folder is not reported as deleted.
        self.assertIn("not found or could not be read", taken["next_step"])
        self.assertNotIn("does not exist", taken["next_step"])

    def test_operator_recovery_response_carries_no_local_workspace_path(self):
        from ciel_runtime_support.work_http_controller import WorkHttpController, WorkHttpServices
        store, _, _, run = self.env
        store.migrate_storage()
        repo = self._takeover_repo()
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            lease_id, path = reserved["lease_id"], reserved["workspace"]["path"]
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=lease_id)
            coord = m.coordination(store)
            coord.update_native(lease_id, "idle", expected_version=coord.read()["version"])
            salvage = run("event", {"internal": True}, event="host_salvage", lease_id=lease_id, reason="ended")
            run("event", {"proof": "salvage " + salvage["receipt_digest"]}, event="unreported", lease_id=lease_id)
            replies = []
            controller = WorkHttpController(WorkHttpServices(
                self.tmp_path, lambda: {"work_mode": True}, lambda: SCOPE, lambda identity: {},
                lambda handler, body, status=200: replies.append((status, body)), "test",
                parallel_store=lambda: store))
            route = "/ca/work/api/v1/commands/parallel-recover-ended"
            handler = SimpleNamespace(headers={}, path=route)
            controller.post(handler, route, {"session_id": SCOPE, "lease_id": lease_id, "reason": "continue",
                                             "expected_version": store.read()["version"], "confirmed": True})
        status, body = replies[-1]
        self.assertEqual(200, status, body)
        text = json.dumps(body)
        self.assertIn("main_takeover", text)
        for secret in (path, json.dumps(path)[1:-1], "next_step", "workspace_path"):
            self.assertNotIn(secret, text)
        self.assertIn("read_item", text)

    def test_unbound_takeover_names_the_workspace_prepared_at_reservation(self):
        store, _, _, run = self.env
        repo = self._takeover_repo()
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True, "workspace_repo": str(repo)},
                           event="reserve", item_id="n1", priority="P1")
            path = reserved["workspace"]["path"]
            taken = run("event", {"internal": True}, event="ledger_takeover",
                        lease_id=reserved["lease_id"], reason="stranded reservation")
        self.assertEqual(path, taken["workspace_path"])
        self.assertIn(f'"{path}"', taken["next_step"])
        self.assertNotIn("no workspace recorded", taken["next_step"])
        self.assertFalse(taken["workspace_recorded"]["observed"])

    def test_host_salvage_without_a_workspace_releases_the_slot(self):
        # KOBE 2026-11-20 n964: the session folder is not a git repository, so
        # the fork had no workspace. Its native turn ended failed with no report
        # (every exit-contract prompt hit an upstream refusal) and host_salvage
        # was refused "unknown salvage workspace": the lease kept its slot.
        store, board, config, run = self.env
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            self.assertIsNone(store.read()["leases"][reserved["lease_id"]].get("workspace"))
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=reserved["lease_id"])
            salvaged = run("event", {"proof": "native terminal"}, event="host_salvage",
                           lease_id=reserved["lease_id"], reason="native failed without report")
            self.assertTrue(salvaged["salvaged"])
            self.assertNotIn("workspace_unavailable", salvaged)
            detail = m.coordination(store).detail(salvaged["receipt_digest"])
            self.assertEqual(["n1"], detail["remaining"])
            self.assertIsNone(detail["workspace"])
            replay = run("event", {"proof": "native terminal"}, event="host_salvage",
                         lease_id=reserved["lease_id"], reason="native failed without report")
            self.assertEqual(salvaged, replay)
            run("event", {"proof": "salvage " + salvaged["receipt_digest"]},
                event="unreported", lease_id=reserved["lease_id"])
            lease = store.read()["leases"][reserved["lease_id"]]
            self.assertEqual(("unreported", False), (lease["state"], lease["slot"]))

    def test_host_salvage_and_main_takeover_with_identical_bodies_across_leases(self):
        # Test1 2026-12-19 n427: two workspace-less leases of one item salvaged
        # with the same reason built byte-identical receipt bodies and collided
        # on the first lease's body-only receipt digest, blocking unreported and
        # leaking the slot forever.
        store, board, config, run = self.env
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            first = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-1"}, event="bind", lease_id=first["lease_id"])
            s1 = run("event", {"proof": "native terminal"}, event="host_salvage",
                     lease_id=first["lease_id"], reason="native agent absent")
            run("event", {"proof": "salvage " + s1["receipt_digest"]},
                event="unreported", lease_id=first["lease_id"])

            second = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-2"}, event="bind", lease_id=second["lease_id"])
            s2 = run("event", {"proof": "native terminal"}, event="host_salvage",
                     lease_id=second["lease_id"], reason="native agent absent")
            self.assertNotEqual(s1["receipt_digest"], s2["receipt_digest"])
            self.assertEqual(s2, run("event", {"proof": "native terminal"}, event="host_salvage",
                                     lease_id=second["lease_id"], reason="native agent absent"))
            run("event", {"proof": "salvage " + s2["receipt_digest"]},
                event="unreported", lease_id=second["lease_id"])
            lease2 = store.read()["leases"][second["lease_id"]]
            self.assertEqual(("unreported", False), (lease2["state"], lease2["slot"]))

            # Same guarantee for main_takeover across consecutive workspace-less leases.
            third = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-3"}, event="bind", lease_id=third["lease_id"])
            t1 = run("event", {"internal": True}, event="main_takeover",
                     lease_id=third["lease_id"], reason="take over item directly")
            run("event", {"internal": True}, event="main_takeover_release",
                lease_id=third["lease_id"], expected_version=store.read()["version"],
                reason="return to dispatch")
            fourth = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-4"}, event="bind", lease_id=fourth["lease_id"])
            t2 = run("event", {"internal": True}, event="main_takeover",
                     lease_id=fourth["lease_id"], reason="take over item directly")
            self.assertNotEqual(t1["receipt_digest"], t2["receipt_digest"])
            self.assertEqual("active", t2["takeover"])

    def test_host_salvage_refuses_parked_waiting_input_and_preserves_question_receipt(self):
        # Andy 2026-11-26 n2728 (521a8d85): worker parked via question at 12:22:41Z,
        # then a late host_salvage at 12:24:22Z succeeded on waiting_input,
        # overwriting run.exit with host_salvage while unreported failed; after
        # main resumed the worker, parallelHasReceipt saw host_salvage and killed
        # the running fork while leaking the slot.
        store, board, config, run = self.env
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            reserved = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            lease_id = reserved["lease_id"]
            run("event", {"host_id": "native-worker"}, event="bind", lease_id=lease_id)
            class Board:
                def read(_self):
                    return board
            with patch.object(m, "ledger", return_value=store):
                m.report({"lease_id": lease_id, "worker_token": reserved["worker_token"],
                          "event": "question", "plan_version": 7, "evidence": "need input",
                          "detail": {"question": "clarify?", "blocking_todos": ["n1"],
                                     "decision_needed": "choose option"}}, Board(), config)
            self.assertEqual("waiting_input", store.read()["leases"][lease_id]["state"])
            run_before = m.coordination(store).read()["runs"][lease_id]
            self.assertEqual(("waiting", "question"), (run_before["state"], run_before["exit"]["kind"]))
            recovery = run("event", {"internal": True}, event="fork_diagnose", lease_id=lease_id)["recovery"]
            self.assertEqual("recover_parked_worker", recovery["event"])
            self.assertEqual(run_before["exit"]["digest"], recovery["detail_digest"])
            board["nodes"][0]["waiting_on"] = "fixture conversation blocker"
            recovery = run("event", {"internal": True}, event="fork_diagnose", lease_id=lease_id)["recovery"]
            self.assertEqual("waiting", recovery["state"])
            self.assertEqual({"tool": "work_node_update", "id": "n1", "clear_wait": True,
                              "expected_version": board["version"]}, recovery["clear_verified_wait"])
            self.assertEqual("fixture conversation blocker", board["nodes"][0]["waiting_on"])
            board["nodes"][0]["status"] = "blocked"
            recovery = run("event", {"internal": True}, event="fork_diagnose", lease_id=lease_id)["recovery"]
            self.assertNotIn("clear_verified_wait", recovery)

            with self.assertRaisesRegex(WorkParallelError, "worker is not running"):
                run("event", {"proof": "stale turn end"}, event="host_salvage",
                    lease_id=lease_id, reason="answer")
            run_after = m.coordination(store).read()["runs"][lease_id]
            self.assertEqual(("waiting", "question"), (run_after["state"], run_after["exit"]["kind"]))
            self.assertEqual(run_before["exit"]["digest"], run_after["exit"]["digest"])
            # Idempotent replay on already-unreported lease remains valid after a real salvage.
            run("event", {}, event="reacquire", lease_id=lease_id)
            run("event", {}, event="resume", lease_id=lease_id, plan_version=7, evidence="input received")
            salvaged = run("event", {"proof": "native terminal"}, event="host_salvage",
                           lease_id=lease_id, reason="native ended without report")
            run("event", {"proof": "salvage " + salvaged["receipt_digest"]},
                event="unreported", lease_id=lease_id)
            self.assertEqual(salvaged, run("event", {"proof": "native terminal"}, event="host_salvage",
                                           lease_id=lease_id, reason="native ended without report"))

    def test_failed_workspace_preparation_releases_its_reservation(self):
        store, board, config, run = self.env
        not_root = self.tmp_path / "plain"
        not_root.mkdir()
        from ciel_runtime_support import runtime_paths
        from ciel_runtime_support import work_parallel_workspace
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            run("configure", {}, changes={"enabled": True, "priority_limits": {"P2": 1}})
            # Owned runs 2026-11-09: "repo must be exact worktree root" and a git
            # timeout each left a reserved lease that held the only slot.
            with self.assertRaisesRegex(Exception, "reservation released"):
                run("event", {"fork": True, "workspace_repo": str(not_root)}, event="reserve", item_id="n1", priority="P2")
            self.assertEqual({}, store.read()["leases"])
            def hang(*args, **kwargs):
                raise subprocess.TimeoutExpired(args[0], 30)
            with patch.object(work_parallel_workspace, "_run_git_subprocess", hang):
                with self.assertRaisesRegex(Exception, "timed out after"):
                    run("event", {"fork": True, "workspace_repo": str(not_root)}, event="reserve", item_id="n1", priority="P2")
            self.assertEqual({}, store.read()["leases"])
            # The slot is free again: a plain reservation is admitted.
            self.assertIn("lease_id", run("event", {"fork": True}, event="reserve", item_id="n1", priority="P2"))

    def test_status_enriches_leases_with_item_assignment_metadata(self):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        self.assertEqual(reserved["item_title"], "Fix payment retry")
        self.assertEqual(reserved["item_ref"], "PAY-227")
        self.assertEqual(reserved["goal_title"], "Product goal")
        self.assertEqual(reserved["item_path"], ["Product goal", "Checkout phase", "Fix payment retry"])
        run("event", {"host_id": "agent-1", "agent_name": "work-alpha"}, event="bind", lease_id=reserved["lease_id"])
        lease = run("status")["leases"][reserved["lease_id"]]
        self.assertEqual(lease["item_id"], "n3")
        self.assertEqual(lease["item_title"], "Fix payment retry")
        self.assertEqual(lease["agent_name"], "work-alpha")
        self.assertEqual(lease["host_id"], "agent-1")
        self.assertNotIn("item_note", lease)

    def test_reserve_uses_root_priority_and_returns_worker_token_and_note(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P5")
        self.assertEqual(reserved["priority"], "P1")
        self.assertEqual(reserved["item_note"], "")
        self.assertEqual(len(reserved["worker_token"]), 64)
        row = store.read()["leases"][reserved["lease_id"]]
        self.assertNotIn(reserved["worker_token"], json.dumps(row))
        self.assertEqual(row["dispatch_name"], "work-n3")

    def test_reservation_names_its_priority_start_delay(self):
        # User requirement 2026-12-10: P1 waits 60 s by default; the workspace
        # setting changes it for the next reservation.
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P5")
        self.assertEqual(("P1", 60), (reserved["priority"], reserved["start_delay_seconds"]))
        run("event", {"proof": "test release"}, event="release", lease_id=reserved["lease_id"])
        config["work_parallel_start_delays"] = {"P1": 15}
        again = run("event", {"fork": True, "dispatch_name": "work-n3b"},
                    event="reserve", item_id="n3", priority="P1")
        self.assertEqual(15, again["start_delay_seconds"])

    def test_worker_report_token_needs_no_host_identity_and_revokes_on_result(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        run("event", {"host_id": "agent-1", "agent_name": "work-n3"},
            event="bind", lease_id=reserved["lease_id"])
        with patch.object(m, "ledger", return_value=store):
            class Board:
                def read(_self):
                    return board
            result = json.loads(m.report({"lease_id": reserved["lease_id"],
                "worker_token": reserved["worker_token"], "event": "result",
                "plan_version": 7, "artifact": "a" * 64, "evidence": "tested"},
                Board(), config))
            self.assertEqual(result["state"], "submitted")
            with self.assertRaises(WorkParallelError):
                m.report({"lease_id": reserved["lease_id"],
                    "worker_token": reserved["worker_token"], "event": "result",
                    "plan_version": 7, "artifact": "a" * 64, "evidence": "replay"},
                    Board(), config)

    def _bind_race_report(self, reserved, **options):
        store, board, config, _ = self.env
        class Board:
            def read(_self):
                return board
        with patch.object(m, "ledger", return_value=store):
            return m.report({"lease_id": reserved["lease_id"], "worker_token": reserved["worker_token"],
                             "event": "result", "plan_version": 7, "artifact": "a" * 64, "evidence": "tested"},
                            Board(), config, **options)

    def test_a_report_before_the_host_bind_waits_for_the_bind_and_is_accepted(self):
        # Real-CLI run 2026-12-09: a fork reported 1.4 s after dispatch, before
        # parallelDirectSpawn's bind, and was refused "worker lease is not active".
        import threading
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        class Board:
            def read(_self):
                return board
        def bind_later():
            # The host's bind arrives on its own router thread while the report waits.
            time.sleep(0.4)
            m.run("work_parallel_event", {
                "event": "bind", "lease_id": reserved["lease_id"], "expected_version": store.read()["version"],
                "_host": {"token": SECRET, "host_id": "agent-1", "agent_name": "work-n3"}},
                Board(), SCOPE, config, None)
        binder = threading.Thread(target=bind_later)
        waits = []
        # One patch for both threads: a per-thread patch.object would restore out of order.
        with patch.object(m, "ledger", return_value=store):
            binder.start()
            try:
                result = json.loads(self._bind_race_report(
                    reserved, on_bind_wait=lambda *row: waits.append(row)))
            finally:
                binder.join()
        self.assertEqual("submitted", result["state"])
        self.assertEqual(1, len(waits))
        lease_id, seconds, bound = waits[0]
        self.assertEqual((reserved["lease_id"], True), (lease_id, bound))
        self.assertGreaterEqual(seconds, 0.3)
        lease = store.read()["leases"][reserved["lease_id"]]
        self.assertEqual(("submitted", "agent-1"), (lease["state"], lease["host_id"]))

    def test_a_report_whose_bind_never_lands_is_refused_and_changes_nothing(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        ledger_before = store.read()
        coordination_before = m.coordination(store).read()
        ticks = iter(range(1000))
        waits = []
        with self.assertRaisesRegex(WorkParallelError, "^worker lease is not bound yet: .*Nothing was reported"):
            self._bind_race_report(reserved, bind_wait=5, clock=lambda: next(ticks), sleep=lambda _s: None,
                                   on_bind_wait=lambda *row: waits.append(row))
        self.assertEqual([(reserved["lease_id"], False)], [(row[0], row[2]) for row in waits])
        self.assertGreaterEqual(waits[0][1], 5)
        self.assertEqual(ledger_before, store.read())
        self.assertEqual(coordination_before, m.coordination(store).read())
        # The same report is accepted once the bind lands.
        run("event", {"host_id": "agent-1", "agent_name": "work-n3"}, event="bind", lease_id=reserved["lease_id"])
        self.assertEqual("submitted", json.loads(self._bind_race_report(reserved, bind_wait=0))["state"])

    def test_a_reservation_released_during_the_bind_wait_revokes_the_report(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        def release(_seconds):
            run("event", {"proof": "native launch denied"}, event="release", lease_id=reserved["lease_id"],
                expected_version=store.read()["version"])
        with self.assertRaisesRegex(WorkParallelError, "invalid or revoked worker capability"):
            self._bind_race_report(reserved, bind_wait=30, sleep=release)

    def test_a_bound_lease_reports_without_waiting(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        run("event", {"host_id": "agent-1", "agent_name": "work-n3"}, event="bind", lease_id=reserved["lease_id"])
        waits = []
        def no_sleep(_seconds):
            raise AssertionError("a bound lease must not wait")
        result = json.loads(self._bind_race_report(reserved, sleep=no_sleep, on_bind_wait=lambda *row: waits.append(row)))
        self.assertEqual(("submitted", []), (result["state"], waits))

    def test_a_parked_worker_can_handoff_right_after_its_own_question(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        class Board:
            def read(_self): return board
        with patch.object(m, "ledger", return_value=store):
            m.report({"lease_id": ident, "worker_token": reserved["worker_token"], "event": "question",
                      "plan_version": 7, "evidence": "need input",
                      "detail": {"question": "clarify?", "blocking_todos": ["n1"],
                                 "decision_needed": "choose option"}}, Board(), config)
        self.assertEqual("waiting_input", store.read()["leases"][ident]["state"])
        detail = {"done": ["read the exact lease"], "remaining": ["n1"], "blockers": ["no git worktree"],
                  "workspace": None, "next_step": "host re-queues into a repository worktree"}
        with patch.object(m, "ledger", return_value=store):
            result = json.loads(m.report({"lease_id": ident, "worker_token": reserved["worker_token"],
                "event": "handoff", "evidence": "Do not ask again: zero-write handoff",
                "detail": detail}, Board(), config))
        self.assertEqual("unreported", result["state"])
        lease = store.read()["leases"][ident]
        self.assertEqual(("unreported", False, "handoff"),
                         (lease["state"], lease["slot"], lease["terminal"]["reason"]))
        self.assertEqual("handoff", m.coordination(store).read()["runs"][ident]["exit"]["kind"])

    def test_unconfined_worker_can_handoff_without_a_workspace(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        class Board:
            def read(_self): return board
        detail = {"done": [], "remaining": ["n1"], "blockers": ["No repository workspace was assigned"],
                  "workspace": None, "next_step": "Requeue in the corrected repository"}
        with patch.object(m, "ledger", return_value=store):
            result = json.loads(m.report({"lease_id": ident, "worker_token": reserved["worker_token"],
                "event": "handoff", "evidence": "Zero-write handoff for repository reassignment",
                "detail": detail}, Board(), config))
        self.assertEqual("unreported", result["state"])
        self.assertTrue(result["slot_released"])
        self.assertEqual("handoff", m.coordination(store).read()["runs"][ident]["exit"]["kind"])

    def test_bound_handoff_accepts_prose_without_claiming_a_workspace_snapshot(self):
        import copy
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        class Board:
            def read(_self): return board
        # An unbound lease that names a worktree snapshot is still delivered
        # (user 2026-12-18): the claim becomes a note, not a refusal.
        reserved = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        snapshot = {"path": "C:/not-assigned", "branch": "work/other", "head": "abc",
                    "dirty": False, "changed_files": [], "diff_stat": "clean"}
        detail = {"done": [], "remaining": ["n1"], "blockers": [],
                  "workspace": snapshot, "next_step": "Requeue"}
        result = m._worker_event(store, Board(), store.read()["leases"][ident],
                                 {"lease_id": ident, "event": "handoff", "evidence": "No writes", "detail": detail})
        self.assertTrue(result["slot_released"])
        coord = m.coordination(store)
        stored = coord.detail(coord.read()["runs"][ident]["exit"]["digest"])
        self.assertIsNone(stored["workspace"])
        self.assertTrue(any("C:/not-assigned" in note for note in stored["blockers"]))
        # A bound lease's path string stays a note: no snapshot is manufactured.
        reserved = run("event", {"fork": True}, event="reserve", item_id="n2", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-2", "agent_name": "work-auto-fixture-2"}, event="bind", lease_id=ident)
        bound = copy.deepcopy(store.read()["leases"][ident])
        bound["workspace"] = {"path": "C:/assigned", "repo": "C:/repo"}
        args = {"lease_id": ident, "event": "handoff", "evidence": "No writes",
                "detail": {**detail, "done": "Inspected source, no code written",
                           "remaining": "n1", "blockers": "Need fixture", "workspace": "C:/assigned"}}
        result = m._worker_event(store, Board(), bound, args)
        self.assertTrue(result["slot_released"])
        exit_row = coord.read()["runs"][ident]["exit"]
        self.assertEqual("handoff", exit_row["kind"])
        stored = coord.detail(exit_row["digest"])
        self.assertEqual(["Inspected source, no code written"], stored["done"])
        self.assertEqual(["n1"], stored["remaining"])
        self.assertEqual(["Need fixture", "C:/assigned"], stored["blockers"])
        self.assertIsNone(stored["workspace"])
        self.assertEqual("pending", board["nodes"][0]["status"])

    def test_unrelated_board_change_does_not_invalidate_scoped_assignment(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "dispatch_name": "work-n3"},
                       event="reserve", item_id="n3", priority="P1")
        run("event", {"host_id": "agent-1", "agent_name": "work-n3"},
            event="bind", lease_id=reserved["lease_id"])
        board["version"] += 1
        board["nodes"].append({"id": "other", "parent_id": None, "title": "Other root",
                               "note": "unrelated", "status": "pending", "updated_at": 2,
                               "priority": "P5", "phase": "planning"})
        with patch.object(m, "ledger", return_value=store):
            class Board:
                def read(_self): return board
            result = json.loads(m.report({"lease_id": reserved["lease_id"],
                "worker_token": reserved["worker_token"], "event": "result",
                "plan_version": 7, "artifact": "a" * 64, "evidence": "tested"}, Board(), config))
        self.assertEqual("submitted", result["state"])
        self.assertTrue(result["slot_released"])

    def test_a_path_artifact_is_recorded_under_a_router_digest(self):
        # ciel-kimbob 2026-12-09: forks retried "mockups/R10-mobile-first.html" and
        # "... sha256:<hex>" 154 times under a refusal. User 2026-12-18: never refuse
        # a report for its shape. The router records the digest of the report and
        # keeps what was sent in the evidence; main reviews the result.
        store, board, config, run = self.env
        class Board:
            def read(_self): return board
        for item, artifact in (("n3", "mockups/R10-mobile-first.html"),
                               ("n2", "mockups/R10-mobile-first.html sha256:" + "c" * 64)):
            with self.subTest(artifact=artifact):
                reserved = run("event", {"fork": True}, event="reserve", item_id=item, priority="P1")
                run("event", {"host_id": "agent-" + item}, event="bind", lease_id=reserved["lease_id"])
                with patch.object(m, "ledger", return_value=store):
                    result = json.loads(m.report({"lease_id": reserved["lease_id"],
                                                  "worker_token": reserved["worker_token"], "event": "completion",
                                                  "artifact": artifact, "evidence": "mockup done"}, Board(), config))
                self.assertEqual("submitted", result["state"])
                lease = store.read()["leases"][reserved["lease_id"]]
                self.assertRegex(lease["artifact"], "^[0-9a-f]{64}$")
                self.assertIn("artifact as sent: " + artifact[:40], lease["evidence"])
                self.assertTrue(any("not a SHA-256" in note for note in result["notes"]))

    def test_git_sha1_artifact_is_delivered_and_a_file_sha256_is_kept(self):
        import hashlib
        store, board, config, run = self.env
        class Board:
            def read(_self): return board
        sha1 = "350eccc802ed68dc3f57ed387f69c95541e5507a"
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        run("event", {"host_id": "agent-1"}, event="bind", lease_id=reserved["lease_id"])
        args = {"lease_id": reserved["lease_id"], "worker_token": reserved["worker_token"],
                "event": "completion", "artifact": sha1,
                "evidence": "Fixture report verified; commit recorded as identifier, not content proof"}
        with patch.object(m, "ledger", return_value=store):
            result = json.loads(m.report(args, Board(), config))
        self.assertEqual("submitted", result["state"])
        lease = store.read()["leases"][reserved["lease_id"]]
        self.assertNotEqual(sha1, lease["artifact"])
        self.assertIn(sha1, lease["evidence"])
        # A real file digest is kept exactly as sent.
        report_file = self.tmp_path / "verified-result.txt"
        report_file.write_bytes(b"Fixture: checked actual result bytes.\n")
        digest = hashlib.sha256(report_file.read_bytes()).hexdigest()
        reserved = run("event", {"fork": True}, event="reserve", item_id="n2", priority="P1")
        run("event", {"host_id": "agent-2"}, event="bind", lease_id=reserved["lease_id"])
        with patch.object(m, "ledger", return_value=store):
            result = json.loads(m.report({**args, "lease_id": reserved["lease_id"],
                                          "worker_token": reserved["worker_token"], "artifact": digest},
                                         Board(), config))
        self.assertEqual("submitted", result["state"])
        self.assertNotIn("notes", result)
        self.assertEqual(digest, store.read()["leases"][reserved["lease_id"]]["artifact"])

    def test_assigned_scope_change_keeps_the_result_for_main_review(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        run("event", {"host_id": "agent-1"}, event="bind", lease_id=reserved["lease_id"])
        board["version"] += 1
        board["nodes"][2]["note"] = "changed approved requirement"
        with patch.object(m, "ledger", return_value=store):
            class Board:
                def read(_self): return board
            result = json.loads(m.report({"lease_id": reserved["lease_id"],
                "worker_token": reserved["worker_token"], "event": "result",
                "artifact": "a" * 64, "evidence": "tested"}, Board(), config))
        self.assertEqual("submitted", result["state"])
        self.assertTrue(result["slot_released"])
        self.assertTrue(m._approval_changed(m.coordination(store).read(), board, reserved["lease_id"]))

    def test_unreadable_review_store_is_not_reported_as_an_empty_queue(self):
        store, board, config, run = self.env
        with patch.object(m, "finalization", side_effect=ValueError("fixture invalid review row")):
            projected = m.project(store, SCOPE, board)
        self.assertIs(True, projected["review"]["unavailable"])
        self.assertEqual("ValueError", projected["review"]["error"])
        self.assertTrue(projected["review"]["recovery_tools"])
        self.assertIn("forks", projected)

    def test_pending_review_projection_never_marks_rework_exhaustion(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-n3"}, event="bind", lease_id=ident)
        with patch.object(m, "ledger", return_value=store):
            class Board:
                def read(_self): return board
            m.report({"lease_id": ident, "worker_token": reserved["worker_token"], "event": "result",
                      "artifact": "b" * 64, "evidence": "gen2",
                      "detail": {"summary": "gen2", "coverage": [{"item_id": "n3", "verified": False}],
                                 "verification": "failed Q14"}}, Board(), config)
        # Mark lease rework=1 (at max_rework=1) and observe idle so the real pending review is published.
        def bump_rework(doc):
            doc["leases"][ident]["rework"] = 1
        store._change(bump_rework, store.read()["version"])
        run("event", {}, event="native_observation",
            rows=[{"lease_id": ident, "agent_id": "agent-1", "agent_name": "work-n3", "status": "idle"}],
            complete=True, expected_evidence_version=m.native_evidence(store).read()["version"])
        projected = m.project(store, SCOPE, board)
        rows = projected["review"]["pending"]
        self.assertEqual(1, len(rows))
        self.assertEqual("pending", rows[0]["state"])
        self.assertNotIn("rework_limit_reached", rows[0])
        self.assertRegex(rows[0].get("review_pin") or "", r"^rp1:[0-9a-f]{64}$")
        self.assertNotIn("max_rework", projected["policy"])

    def test_reserve_next_skips_waiting_leaf_and_returns_next_runnable(self):
        store, board, config, run = self.env
        board["nodes"][2]["waiting_on"] = "review"
        board["nodes"].append({"id": "n4", "parent_id": "n2", "title": "Second item",
                               "note": "Do second", "status": "pending", "updated_at": 2})
        reserved = run("event", {"fork": True, "dispatch_name": "auto-one"}, event="reserve_next")
        self.assertEqual(reserved["item_id"], "n4")
        self.assertEqual(reserved["priority"], "P1")
        self.assertEqual(reserved["item_note"], "Do second")

    def test_reserve_next_takes_a_delayed_lower_priority_slot_the_host_offers(self):
        # User 2026-12-11: with the P1-P5 total full, a later higher-priority item
        # takes the slot of a lower-priority reservation still in its start delay.
        store, board, config, run = self.env
        board["nodes"][:] = [
            {"id": "g5", "parent_id": None, "title": "P5 goal", "phase": "executing", "status": "pending",
             "updated_at": 1, "created_at": 1.0, "priority": "P5", "note": ""},
            {"id": "a5", "parent_id": "g5", "title": "p5 step", "status": "pending", "updated_at": 2, "created_at": 2.0},
            {"id": "g1", "parent_id": None, "title": "P1 goal", "phase": "executing", "status": "pending",
             "updated_at": 3, "created_at": 3.0, "priority": "P1", "note": ""},
            {"id": "a1", "parent_id": "g1", "title": "p1 step", "status": "pending", "updated_at": 4, "created_at": 4.0}]
        board.update(active_root="g5", queue=["g5", "g1"])
        store.total_limit = 1
        host = {"fork": True, "session_pid": 4242, "session_process_identity": None}
        board["nodes"][2]["status"] = "blocked"
        board["nodes"][3]["waiting_on"] = "later"
        first = run("event", {**host, "dispatch_name": "auto-p5"}, event="reserve_next")
        self.assertEqual(("a5", "P5"), (first["item_id"], first["priority"]))
        board["nodes"][2]["status"] = "pending"
        board["nodes"][3].pop("waiting_on")
        # Not offered (its fork started or is starting): the total holds.
        with self.assertRaisesRegex(m.WorkParallelError, "total P1-P5"):
            run("event", {**host, "dispatch_name": "auto-p1"}, event="reserve_next")
        taken = run("event", {**host, "dispatch_name": "auto-p1", "preemptible": [first["lease_id"]]},
                    event="reserve_next")
        self.assertEqual(("a1", "P1"), (taken["item_id"], taken["priority"]))
        self.assertEqual([{"lease_id": first["lease_id"], "item_id": "a5", "priority": "P5"}], taken["preempted"])
        self.assertNotIn(first["lease_id"], store.read()["leases"])
        self.assertNotIn(first["lease_id"], m.coordination(store).read()["runs"])
        self.assertIn("a5", [row["item_id"] for row in m.tree.runnable_leaves(board)])

    def test_reserve_raises_work_parallel_error_if_lease_disappears_before_return(self):
        # KOBE 2026-11-24 (08:05:38/49): concurrent orphan sweep deleted a reserved
        # lease right as _reserve_assignment returned, causing an uncaught KeyError
        # at work_parallel_mcp.run instead of a clean WorkParallelError.
        store, _board, _config, run = self.env
        orig = m._reserve_assignment

        def swept(*args, **kwargs):
            assignment = orig(*args, **kwargs)
            store.release_unbound(assignment["lease_id"], proof="concurrent sweep",
                                  expected_version=store.read()["version"])
            return assignment

        with patch.object(m, "_reserve_assignment", side_effect=swept):
            with self.assertRaisesRegex(m.WorkParallelError, "reserved lease"):
                run("event", {"fork": True, "dispatch_name": "auto-race"}, event="reserve_next")

    def test_owner_without_birth_identity_is_never_classified_dead(self):
        store, board, config, run = self.env
        reserved = run("event", {"fork": True, "session_pid": 4242,
                                  "session_process_identity": None},
                       event="reserve", item_id="n3", priority="P1")
        with patch.object(m, "process_identity", return_value="different-birth"):
            preview = m._orphan_preview(store)
        row = next(item for item in preview["leases"] if item["lease_id"] == reserved["lease_id"])
        self.assertEqual("unknown", row["owner_state"])

    def test_owner_comes_only_from_this_conversations_bound_scope(self):
        from ciel_runtime_support import runtime_paths
        instance = self.tmp_path / "instance"
        instance.mkdir()
        scope = instance / "compaction-scope.json"
        scope.write_text(json.dumps({"runtime": "claude", "session_id": "other", "launcher_pid": 4242}), encoding="utf-8")
        with patch.object(runtime_paths, "ROUTER_INSTANCE_DIR", instance), \
             patch.object(m, "process_identity", return_value="birth-4242"):
            self.assertIsNone(m._owner_from_host({}, SCOPE))
            scope.write_text(json.dumps({"runtime": "claude", "session_id": "test", "launcher_pid": 4242}), encoding="utf-8")
            self.assertEqual({"session_pid": 4242, "identity": "birth-4242"}, m._owner_from_host({}, SCOPE))

    def test_orphan_preview_is_read_only_and_apply_requires_observation(self):
        store, board, config, run = self.env
        # No provable owner: this models a lease written by an older build.
        with patch.object(m, "_owner_from_host", return_value=None):
            reserved = run("event", {"fork": True, "dispatch_name": "old"}, event="reserve", item_id="n3")
        run("event", {"host_id": "old-agent", "agent_name": "old"}, event="bind", lease_id=reserved["lease_id"])
        before = store.read()
        with patch.object(m, "process_identity", return_value=""):
            preview = run("event", {}, event="reconcile_orphans", operation="preview")
        self.assertEqual(store.read(), before)
        row = next(item for item in preview["leases"] if item["lease_id"] == reserved["lease_id"])
        self.assertEqual(row["owner_state"], "legacy_no_owner")
        with self.assertRaises(WorkParallelError):
            run("event", {}, event="reconcile_orphans", operation="apply",
                lease_id=reserved["lease_id"], preview_digest=preview["digest"],
                observation={"owner_state": "legacy_no_owner"})

    def test_legacy_unbound_orphan_apply_releases_invalid_reservation_shape(self):
        store, board, config, run = self.env
        with patch.object(m, "_owner_from_host", return_value=None):
            reserved = run("event", {"fork": True}, event="reserve", item_id="n3")
        with patch.object(m, "process_identity", return_value=""):
            preview = run("event", {}, event="reconcile_orphans", operation="preview")
        result = run("event", {"proof": "operator verified legacy owner absent"},
                     event="reconcile_orphans", operation="apply", lease_id=reserved["lease_id"],
                     preview_digest=preview["digest"], observation={"owner_state": "legacy_no_owner",
                         "host_dead": True, "scope_board_missing": True, "pid_absent": True})
        self.assertTrue(result["released"])
        self.assertEqual("released", result["state"])
        self.assertNotIn(reserved["lease_id"], store.read()["leases"])

    def test_unbound_reserve_release_keeps_item_dispatchable(self):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"proof": "native spawn denied before launch"}, event="release", lease_id=ident)
        assert ident not in s.read()["leases"]
        assert b["nodes"][2]["status"] == "pending"
        retry = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        assert retry["lease_id"] != ident

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_durable_recovery_prepare_survives_replay_without_native_send(self, _owner):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        ident = launch(env)
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        run("event", {"proof": "native host status: waiting"}, event="wait", lease_id=ident)
        coord = m.coordination(s)
        coord.persist_receipt(ident, "question", {"question": "choose?", "blocking_todos": ["n1"],
                              "decision_needed": "main answer"}, expected_version=coord.read()["version"])
        run_row = coord.read()["runs"][ident]
        parked = s.read()["leases"][ident]
        self.assertEqual(("waiting_input", False), (parked["state"], parked["slot"]))
        prepared_args = {
            "event": "recovery_prepare", "lease_id": ident,
            "recovery_request_id": "parked:fixture-1", "generation": run_row["generation"],
            "detail_digest": run_row["exit"]["digest"], "evidence": "main answer",
            "recovery_kind": "parked",
        }
        host = {"internal": True}
        prepared = run("event", host, **prepared_args)
        self.assertEqual(("prepared", ident), (prepared["state"], prepared["lease_id"]))
        self.assertRegex(prepared["attempt_receipt"], r"^[0-9a-f]{64}$")
        replayed = run("event", host, **prepared_args)
        self.assertEqual(prepared["attempt_id"], replayed["attempt_id"])
        with self.assertRaises(WorkParallelError):
            run("event", host, **{**prepared_args, "recovery_request_id": "parked:fixture-2"})
        forever = run("status", {})
        self.assertIn(ident, json.dumps(forever.get("recovery_attempts", {})))
        self.assertFalse(s.read()["leases"][ident]["slot"])
        # Diagnosis must use the exact lookup, not the eight-row status page.
        journal = m.recovery_state(s)
        # A crash can leave an uncertain native-send attempt even after the
        # slot was parked again. Do not clear its proof or authorize a resend.
        snapshot = journal.read_snapshot()
        journal.complete(prepared["attempt_id"], outcome="uncertain",
                         ledger_after_version=snapshot["attempts"][prepared["attempt_id"]]["ledger_before_version"] + 1,
                         expected_version=snapshot["version"])
        with patch.object(m, "recovery_state", return_value=journal), \
                patch.object(journal, "status", side_effect=AssertionError("bounded status is not lookup")):
            diagnosis = run("event", host, event="fork_diagnose", lease_id=ident)["recovery"]
        self.assertEqual("open_attempt", diagnosis["state"])
        self.assertEqual(prepared["attempt_id"], diagnosis["attempt_id"])
        alternative = dict(diagnosis["alternative"])
        self.assertEqual("work_parallel_event", alternative.pop("tool"))
        alternative["reason"] = "main takes over this parked fixture; do not resend"
        takeover = run("event", host, **alternative)
        self.assertEqual("main_takeover", takeover["state"])
        self.assertFalse(s.read()["leases"][ident]["slot"])
        self.assertEqual("main_takeover", coord.read()["runs"][ident]["exit"]["kind"])
        self.assertEqual("uncertain", journal.open_for_lease(SCOPE, ident)["state"])

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_durable_recovery_slot_and_completion_follow_reacquire(self, _owner):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        ident = launch(env)
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        run("event", {"proof": "native host status: waiting"}, event="wait", lease_id=ident)
        coord = m.coordination(s)
        coord.persist_receipt(ident, "question", {"question": "choose?", "blocking_todos": ["n1"],
                              "decision_needed": "main answer"}, expected_version=coord.read()["version"])
        run_row = coord.read()["runs"][ident]
        prepared_args = {
            "event": "recovery_prepare", "lease_id": ident,
            "recovery_request_id": "sendmessage:fixture-1", "generation": run_row["generation"],
            "detail_digest": run_row["exit"]["digest"], "evidence": "main answer",
            "recovery_kind": "sendmessage", "message_text": "main answer",
        }
        host = {"internal": True}
        prepared = run("event", host, **prepared_args)
        run("configure", {}, changes={"launches_per_minute": 21})
        reacquired = run("event", host, event="reacquire", lease_id=ident,
                         attempt_receipt=prepared["attempt_receipt"])
        self.assertTrue(reacquired["slot_reacquired"])
        run("configure", {}, changes={"launches_per_minute": 22})
        self.assertGreater(s.read()["version"], reacquired["version"])
        with self.assertRaisesRegex(WorkParallelError, "exact recovery slot acquisition"):
            run("event", host, event="recovery_slot_acquired", lease_id=ident,
                recovery_request_id=prepared["request_id"], attempt_receipt=prepared["attempt_receipt"],
                recovery_ledger_after_version=s.read()["version"])
        marked = run("event", host, event="recovery_slot_acquired", lease_id=ident,
                     recovery_request_id=prepared["request_id"],
                     attempt_receipt=prepared["attempt_receipt"],
                     recovery_ledger_after_version=reacquired["version"],
                     generation=run_row["generation"], detail_digest=run_row["exit"]["digest"])
        self.assertEqual(reacquired["version"], marked["ledger_after_version"])
        resumed = s.read()["leases"][ident]
        claimed = run("event", host, event="recovery_spawn_consume",
                      state="after_durable_claim_before_native_queue", lease_id=ident,
                      recovery_request_id=prepared["request_id"], attempt_receipt=prepared["attempt_receipt"],
                      recovery_ledger_after_version=marked["ledger_after_version"],
                      generation=run_row["generation"], detail_digest=run_row["exit"]["digest"],
                      agent_id="agent-1", native_name=resumed.get("agent_name") or resumed.get("dispatch_name"),
                      message_text="main answer")
        self.assertTrue(claimed["authorized"])
        completed = run("event", host, event="recovery_complete",
                        lease_id=ident, recovery_request_id=prepared["request_id"],
                        attempt_receipt=prepared["attempt_receipt"], recovery_outcome="sent",
                        recovery_ledger_after_version=marked["ledger_after_version"])
        self.assertEqual("delivered", completed["state"])

    def test_delivered_native_resume_tracks_exact_worker_even_with_recorded_wait(self):
        s, b, _, run = self.env
        run("configure", {}, changes={"enabled": True, "priority_limits": {"P1": 1}})
        ident = launch(self.env)
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        run("event", {"proof": "native waiting"}, event="wait", lease_id=ident)
        other = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        root = b["nodes"][0]
        root.update(phase="planning", waiting_on="recorded work dependency")
        b["phase"] = "planning"
        observed = {"internal": True, "state": "native_resume_delivered", "host_id": "agent-1"}
        for invalid in ({**observed, "internal": False}, {**observed, "host_id": "another-worker"}):
            with self.assertRaisesRegex(WorkParallelError, "not approved for execution"):
                run("event", invalid, event="reacquire", lease_id=ident)
            self.assertFalse(s.read()["leases"][ident]["slot"])
        with self.assertRaisesRegex(WorkParallelError, "active slot capacity reached for P1"):
            run("event", observed, event="reacquire", lease_id=ident)
        self.assertFalse(s.read()["leases"][ident]["slot"])
        run("event", {"proof": "fixture never spawned"}, event="release", lease_id=other["lease_id"])
        self.assertTrue(run("event", observed, event="reacquire", lease_id=ident)["slot_reacquired"])
        run("event", observed, event="resume", lease_id=ident, plan_version=7, evidence="native resume delivered")
        self.assertEqual("running", s.read()["leases"][ident]["state"])
        self.assertEqual("recorded work dependency", root["waiting_on"])
        self.assertIsNone(m.recovery_state(s).open_for_lease(SCOPE, ident))

    @patch.object(m, "_restart_owner_class", return_value="own")
    def test_stale_prepared_recovery_attempt_without_slot_self_heals_after_grace(self, _owner):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        ident = launch(env)
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-fixture"}, event="bind", lease_id=ident)
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        run("event", {"proof": "native host status: waiting"}, event="wait", lease_id=ident)
        coord = m.coordination(s)
        coord.persist_receipt(ident, "question", {"question": "choose?", "blocking_todos": ["n1"],
                              "decision_needed": "main answer"}, expected_version=coord.read()["version"])
        run_row = coord.read()["runs"][ident]
        host = {"internal": True}
        first = run("event", host, event="recovery_prepare", lease_id=ident,
                    recovery_request_id="sendmessage:stale-1", generation=run_row["generation"],
                    detail_digest=run_row["exit"]["digest"], evidence="first answer",
                    recovery_kind="sendmessage", message_text="first answer")
        self.assertEqual("prepared", first["state"])
        # Within grace window: concurrent caller is still refused.
        with self.assertRaisesRegex(WorkParallelError, "already in progress"):
            run("event", host, event="recovery_prepare", lease_id=ident,
                recovery_request_id="sendmessage:concurrent-2", generation=run_row["generation"],
                detail_digest=run_row["exit"]["digest"], evidence="second answer",
                recovery_kind="sendmessage", message_text="second answer")
        # Age the slotless prepared row past the grace window (simulates crashed pre-slot attempt).
        jpath = m.recovery_state(s).path
        raw = json.loads(jpath.read_text(encoding="utf-8"))
        raw["attempts"][first["attempt_id"]]["created_at"] -= 60
        raw["attempts"][first["attempt_id"]]["updated_at"] -= 60
        jpath.write_text(json.dumps(raw), encoding="utf-8")
        second = run("event", host, event="recovery_prepare", lease_id=ident,
                     recovery_request_id="sendmessage:fresh-3", generation=run_row["generation"],
                     detail_digest=run_row["exit"]["digest"], evidence="fresh answer",
                     recovery_kind="sendmessage", message_text="fresh answer")
        self.assertEqual("prepared", second["state"])
        self.assertEqual("sendmessage:fresh-3", second["request_id"])
        self.assertEqual("rolled_back", m.recovery_state(s).read()["attempts"][first["attempt_id"]]["state"])

    def test_reacquire_adopts_dead_owner_with_current_proven_live_owner(self):
        import os
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        ident = launch(env)
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        run("event", {"proof": "native host status: waiting"}, event="wait", lease_id=ident)
        # Simulate a lease whose previous launcher process has exited (dead owner).
        raw = _read_doc(s)
        raw["leases"][ident]["owner"] = {"session_pid": 99999999, "identity": "dead-birth-id"}
        _write_doc(s, raw)
        from ciel_runtime_support.work_parallel_primitives import PARALLEL_JSON_CACHE
        PARALLEL_JSON_CACHE._entries.clear()
        with patch.object(m, "process_identity", side_effect=lambda pid: "live-birth-id" if pid == os.getpid() else ""):
            reacquired = run("event", {"session_pid": os.getpid()}, event="reacquire", lease_id=ident)
        self.assertTrue(reacquired["slot_reacquired"])
        updated = s.read()["leases"][ident]
        self.assertEqual({"session_pid": os.getpid(), "identity": "live-birth-id"}, updated["owner"])

    def test_wait_event_releases_only_execution_slot_and_reacquire_restores_it(self):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True, "launches_per_minute": 20})
        ident = launch(env)
        run(
            "event",
            {"agent_id": "agent-1"},
            event="question",
            lease_id=ident,
            plan_version=7,
            evidence="need input",
        )
        waited = run(
            "event",
            {"proof": "native host status: waiting"},
            event="wait",
            lease_id=ident,
        )
        self.assertTrue(waited["slot_released"])
        parked = s.read()["leases"][ident]
        self.assertEqual(parked["state"], "waiting_input")
        self.assertEqual(parked["host_id"], "agent-1")
        self.assertFalse(parked["slot"])
        # The freed slot admits a different queued item; the waiting item itself
        # stays recorded rather than being deleted or marked complete.
        other = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        self.assertTrue(s.read()["leases"][other["lease_id"]]["slot"])
        reacquired = run("event", {}, event="reacquire", lease_id=ident)
        self.assertTrue(reacquired["slot_reacquired"])
        run(
            "event",
            {},
            event="resume",
            lease_id=ident,
            plan_version=7,
            evidence="input received",
        )
        self.assertEqual(s.read()["leases"][ident]["state"], "running")


    def test_fork_exit_instruction_requires_authenticated_exact_running_fork(self):
        _, _, _, run = self.env
        ident = launch(self.env)
        for host, target in ((None, "agent-1"), ({}, "other")):
            self.assertNotIn("fork_exit_required", run("status", host, projection="gate", host_id=target))
        row = run("status", {}, projection="gate", host_id="agent-1")
        self.assertIn("work_parallel_report", row["fork_exit_required"])
        self.assertEqual([ident], list(row["leases"]))
        run("event", {"agent_id": "agent-1"}, event="question", lease_id=ident,
            plan_version=7, evidence="need input")
        self.assertNotIn("fork_exit_required", run("status", {}, projection="gate", host_id="agent-1"))

    def test_auth_and_default_capability(self):
        env = self.env
        s, b, c, run = env
        assert run("status")["policy"]["enabled"]
        with self.assertRaises(WorkParallelError):
            run("configure", changes={"enabled": True})
        with self.assertRaises(WorkParallelError):
            run("configure", {"token": "forged"}, changes={"enabled": True})
        c["work_parallel_host"]["capability_ready"] = False
        with self.assertRaises(WorkParallelError):
            run("configure", {}, changes={"enabled": True})
        assert s.read()["version"] == 0


    def test_server_gates_1(self):
        env = self.env
        gate = 'approval'
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        if gate == "approval":
            b["phase"] = "planning"
            b["nodes"][0]["phase"] = "planning"
        if gate == "focus":
            b["focus_ids"] = ["other"]
        if gate == "blocked":
            b["nodes"][0]["status"] = "blocked"
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {"fork": gate != "fork"},
                event="reserve",
                item_id="n1",
                priority="P1",
            )
        assert not s.read()["leases"]


    def test_focus_does_not_block_dispatch(self):
        env = self.env
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        b["focus_ids"] = ["other"]
        reserved = run(
            "event",
            {"fork": True},
            event="reserve",
            item_id="n1",
            priority="P1",
        )
        assert s.read()["leases"][reserved["lease_id"]]["slot"]


    def test_ancestor_wait_denial_names_exact_gate_without_bypassing_it(self):
        store, board, config, run = self.env
        board["nodes"][1]["waiting_on"] = "analysis allowed; implementation approval pending"
        with self.assertRaisesRegex(WorkParallelError, "node n2 has waiting_on"):
            run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        self.assertFalse(store.read()["leases"])
        # The scheduler must not infer an exception from free-form prose.
        board["nodes"][1]["waiting_on"] = ""
        result = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1")
        self.assertTrue(result["lease_id"])

    def test_server_gates_3(self):
        env = self.env
        gate = 'blocked'
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        if gate == "approval":
            b["phase"] = "planning"
            b["nodes"][0]["phase"] = "planning"
        if gate == "focus":
            b["focus_ids"] = ["other"]
        if gate == "blocked":
            b["nodes"][0]["status"] = "blocked"
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {"fork": gate != "fork"},
                event="reserve",
                item_id="n1",
                priority="P1",
            )
        assert not s.read()["leases"]


    def test_server_gates_4(self):
        env = self.env
        gate = 'fork'
        s, b, c, run = env
        run("configure", {}, changes={"enabled": True})
        if gate == "approval":
            b["phase"] = "planning"
            b["nodes"][0]["phase"] = "planning"
        if gate == "focus":
            b["focus_ids"] = ["other"]
        if gate == "blocked":
            b["nodes"][0]["status"] = "blocked"
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {"fork": gate != "fork"},
                event="reserve",
                item_id="n1",
                priority="P1",
            )
        assert not s.read()["leases"]


    def test_worker_authority_and_slot_admission(self):
        env = self.env
        s, b, c, run = env
        ident = launch(env)
        with self.assertRaises(WorkParallelError):
            run("configure", {"agent_id": "agent-1"}, changes={"paused": True})
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {"agent_id": "other"},
                event="result",
                lease_id=ident,
                plan_version=7,
                artifact="a" * 64,
                evidence="result",
            )
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {"agent_id": "agent-1"},
                event="accept",
                lease_id=ident,
                plan_version=7,
                evidence="self approval",
            )
        run("event", {}, event="reconcile", lease_id=ident)
        assert s.read()["leases"][ident]["slot"]
        # Caller input cannot demote the root; the root's P1 priority is authoritative.
        reserved = run("event", {"fork": True}, event="reserve", item_id="n3", priority="P2")
        assert s.read()["leases"][reserved["lease_id"]]["priority"] == "P1"
        # Worker and resume share one execution family per item.
        for role in ("worker", "resume"):
            with self.assertRaises(WorkParallelError):
                run("event", {"fork": True}, event="reserve", item_id="n1", priority="P2", role=role)
        # Reviewer forks are retired: main reviews completed results itself.
        with self.assertRaisesRegex(WorkParallelError, "reviewer reservations are retired"):
            run("event", {"fork": True}, event="reserve", item_id="n3", priority="P1", role="reviewer")


    def test_review_cleanup_lifecycle(self):
        env = self.env
        s, b, c, run = env
        ident = launch(env)
        run(
            "event",
            {"agent_id": "agent-1"},
            event="result",
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="result",
        )
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {},
                event="done",
                lease_id=ident,
                plan_version=7,
                artifact="a" * 64,
                evidence="premature",
            )
        for event in ("verify", "review"):
            run(
                "event",
                {},
                event=event,
                lease_id=ident,
                plan_version=7,
                artifact="a" * 64,
                evidence="checked",
            )
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                {},
                event="accept",
                lease_id=ident,
                plan_version=7,
                artifact="a" * 64,
                evidence="unchecked",
            )
        with self.assertRaisesRegex(WorkParallelError, "reviewer reservations are retired"):
            run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1", role="reviewer")
        # Legacy reviewer rows written by 4eebfdc/5c91ea8 remain consumable.
        reviewer = _legacy_reviewer(s, "n1", "reviewer-1")
        run(
            "event",
            {},
            event="accept",
            lease_id=ident,
            reviewer_lease_id=reviewer,
            plan_version=7,
            artifact="a" * 64,
            evidence="checked",
        )
        run(
            "event",
            {},
            event="cleanup",
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="checked",
        )
        run(
            "event",
            {"state": "idle", "proof": "observed terminal host"},
            event="reconcile",
            lease_id=ident,
        )
        run(
            "event",
            {},
            event="done",
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="checked",
            cleanup_proof="checked cleanup",
        )
        leases = s.read()["leases"]
        assert leases[ident]["state"] == "done"
        assert leases[reviewer]["state"] == "done"
        assert leases[reviewer]["cleanup_proof"]


    def test_stale_board_and_cross_scope(self):
        env = self.env
        s, b, c, run = env
        ident = launch(env)
        b["version"] += 1
        # The global CAS version is not approval identity: unrelated bookkeeping
        # must not strand an in-flight assignment.
        run(
            "event",
            {"agent_id": "agent-1"},
            event="result",
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="still approved",
        )
        with patch.object(m, "ledger", return_value=s):
            with self.assertRaises(WorkParallelError):
                m.run(
                    "work_parallel_event",
                    {
                        "event": "bind",
                        "lease_id": ident,
                        "_host": {"token": SECRET},
                        "expected_version": s.read()["version"],
                    },
                    None,
                    "claude:other",
                    c,
                    None,
                )
        assert s.read()["leases"][ident]["state"] == "submitted"


    def test_cleanup_keeps_unpushed_worktree_without_user_approval(self):
        env = self.env
        tmp_path = self.tmp_path
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        with self.assertRaisesRegex(WorkParallelError, "push or explicit user approval"):
            run(
                "event",
                _workspace_host(ident, target),
                event="cleanup",
                lease_id=ident,
                workspace=str(target),
                plan_version=7,
                artifact="a" * 64,
                evidence="c",
            )
        # A model-supplied approval flag is not host approval.
        with self.assertRaises(WorkParallelError):
            run(
                "event",
                _workspace_host(ident, target),
                event="cleanup",
                lease_id=ident,
                workspace=str(target),
                approved_target=str(target),
                plan_version=7,
                artifact="a" * 64,
                evidence="c",
            )
        assert target.exists() and s.read()["leases"][ident]["state"] == "accepted"


    def _bind_cleanup_transcript(self, repo):
        from ciel_runtime_support.fork_turn_watch import subagents_dir

        scope = {'runtime': 'claude', 'session_id': 'test', 'cwd': repo,
                 'claude_config_dir': self.tmp_path / 'claude-fixture'}
        transcript = subagents_dir(scope['claude_config_dir'], repo, 'test') / 'agent-agent-1.jsonl'
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_bytes(b'{"type":"assistant"}\n')
        binding = patch('ciel_runtime_support.work_fork_api_retry._active_claude_scope', return_value=scope)
        binding.start()
        self.addCleanup(binding.stop)

    def test_cleanup_removes_pushed_worktree_and_proves_absence(self):
        env = self.env
        tmp_path = self.tmp_path
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        _git(repo, "push", "origin", "w1")
        self._bind_cleanup_transcript(repo)
        run(
            "event",
            _workspace_host(ident, target),
            event="cleanup",
            lease_id=ident,
            workspace=str(target),
            plan_version=7,
            artifact="a" * 64,
            evidence="c",
        )
        assert not target.exists()
        run(
            "event",
            {},
            event="done",
            lease_id=ident,
            plan_version=7,
            artifact="a" * 64,
            evidence="done",
        )
        lease = s.read()["leases"][ident]
        assert lease["state"] == "done" and '"pushed": true' in lease["cleanup_proof"]


    def test_cleanup_with_host_approval_removes_unpushed(self):
        env = self.env
        tmp_path = self.tmp_path
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        self._bind_cleanup_transcript(repo)
        run(
            "event",
            {**_workspace_host(ident, target), "approved_target": str(target)},
            event="cleanup",
            lease_id=ident,
            workspace=str(target),
            plan_version=7,
            artifact="a" * 64,
            evidence="c",
        )
        assert not target.exists()
        assert '"explicit_user_approval": true' in s.read()["leases"][ident]["evidence"]


    def test_cleanup_retains_worktree_without_bound_transcript(self):
        ident, _, target = _accepted_worker(self.env, self.tmp_path)
        store, _, _, run = self.env
        with patch('ciel_runtime_support.work_fork_api_retry._active_claude_scope', return_value={}):
            with self.assertRaisesRegex(ValueError, 'verified transcript archive unavailable'):
                run('event', {**_workspace_host(ident, target), 'approved_target': str(target)},
                    event='cleanup', lease_id=ident, workspace=str(target), plan_version=7,
                    artifact='a' * 64, evidence='cleanup fixture')
        self.assertTrue(target.is_dir())
        self.assertEqual('accepted', store.read()['leases'][ident]['state'])

    def test_invalid_cleanup_never_removes_worktree_1(self):
        env = self.env
        tmp_path = self.tmp_path
        bad = {'expected_version': 0}
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        _git(repo, "push", "origin", "w1")
        args = dict(
            event="cleanup",
            lease_id=ident,
            workspace=str(target),
            plan_version=7,
            artifact="a" * 64,
            evidence="c",
        )
        args.update(bad)
        with self.assertRaises(WorkParallelError):
            run("event", _workspace_host(ident, target), **args)
        assert target.exists()
        assert s.read()["leases"][ident]["state"] == "accepted"


    def test_invalid_cleanup_never_removes_worktree_2(self):
        env = self.env
        tmp_path = self.tmp_path
        bad = {'plan_version': 6}
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        _git(repo, "push", "origin", "w1")
        args = dict(
            event="cleanup",
            lease_id=ident,
            workspace=str(target),
            plan_version=7,
            artifact="a" * 64,
            evidence="c",
        )
        args.update(bad)
        with self.assertRaises(WorkParallelError):
            run("event", _workspace_host(ident, target), **args)
        assert target.exists()
        assert s.read()["leases"][ident]["state"] == "accepted"


    def test_invalid_cleanup_never_removes_worktree_3(self):
        env = self.env
        tmp_path = self.tmp_path
        bad = {'artifact': 'b' * 64}
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        _git(repo, "push", "origin", "w1")
        args = dict(
            event="cleanup",
            lease_id=ident,
            workspace=str(target),
            plan_version=7,
            artifact="a" * 64,
            evidence="c",
        )
        args.update(bad)
        with self.assertRaises(WorkParallelError):
            run("event", _workspace_host(ident, target), **args)
        assert target.exists()
        assert s.read()["leases"][ident]["state"] == "accepted"


    def test_cleanup_without_native_ownership_keeps_pushed_worktree(self):
        env = self.env
        tmp_path = self.tmp_path
        s, b, c, run = env
        ident, repo, target = _accepted_worker(env, tmp_path)
        _git(repo, "push", "origin", "w1")
        with self.assertRaisesRegex(WorkParallelError, "ownership"):
            run(
                "event",
                {},
                event="cleanup",
                lease_id=ident,
                workspace=str(target),
                plan_version=7,
                artifact="a" * 64,
                evidence="c",
            )
        assert target.exists()


    def test_status_is_bounded_and_omits_private_terminal_history(self):
        store, board, config, run = self.env
        doc = store.read()
        template = {
            "id": "", "scope": SCOPE, "item_id": "n3", "priority": "P1", "created_at": 1,
            "role": "worker", "mode": "fork", "plan_version": 7, "state": "unreported",
            "host_id": "agent", "slot": False, "usage": 0, "artifact": None, "rework": 0,
            "evidence": "PRIVATE" * 200, "idle_proof": "terminal", "cleanup_proof": None,
            "workspace": {"path": "C:/PRIVATE/" + "x" * 500, "repo": "C:/PRIVATE"},
            "report_hash": None, "terminal": {"reason": "unreported", "observed_at": 1, "proof": "terminal"},
        }
        for index in range(200):
            ident = f"old-{index}"
            doc["leases"][ident] = {**template, "id": ident, "host_id": f"agent-{index}"}
        _write_doc(store, doc)
        value = run("status")
        encoded = json.dumps(value, ensure_ascii=False)
        self.assertLess(len(encoded), 12_000)
        self.assertNotIn("PRIVATE", encoded)
        self.assertEqual(200, value["lease_counts"]["unreported"])
        self.assertFalse(value["leases"])


if __name__ == "__main__":
    unittest.main()
