"""Only exact native parked handoff shares Work, never latest or arbitrary resume."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ciel_runtime_support.work_plan_store import WorkPlanStore, session_work_plan_store
from ciel_runtime_support.work_plan_tree import add_node, WorkPlanError
from ciel_runtime_support.claude_socket_paths import session_key_hash
from ciel_runtime_support.work_session_lineage import _path


class WorkLineageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="owned-work-lineage-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "native" / "sessions"
        self.directory.mkdir(parents=True)
        env = patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.directory.parent)})
        env.start()
        self.addCleanup(env.stop)
        identity = patch("ciel_runtime_support.claude_session_handoff._process_identity", side_effect=lambda pid: "start-" + str(pid))
        identity.start()
        self.addCleanup(identity.stop)
        self.parent, self.child = "claude:parent", "claude:12345678-child"
        self.source = session_work_plan_store(self.root, self.parent)
        self.source.transaction(lambda d: add_node(d, None, "owned preserved task"))
        self.record(101, "parent", parkedJobId="12345678")
        self.record(102, "12345678-child", kind="bg", jobId="12345678")

    def record(self, pid, sid, **extra):
        socket = "owned-socket-" + str(pid)
        row = dict(pid=pid, sessionId=sid, cwd=str(self.root), procStart="start-" + str(pid),
                   startedAt=1000 + pid, pidDomain="owned", messagingSocketPath=socket, kind="interactive")
        row.update(extra)
        (self.directory / f"{pid}.json").write_text(json.dumps(row), encoding="utf-8")
        key = dict(peerToken="ab" * 16, procStartFt=row["procStart"], pidDomain=row["pidDomain"])
        (self.directory / f"{pid}.{session_key_hash(socket)}.key").write_text(json.dumps(key), encoding="utf-8")

    def test_exact_handoff_keeps_path_version_and_mutations(self):
        child = session_work_plan_store(self.root, self.child)
        self.assertEqual(self.source.path, child.path)
        self.assertEqual(self.source.read_snapshot(), child.read_snapshot())
        child.transaction(lambda d: add_node(d, None, "continued"), expected_version=1)
        self.assertEqual(2, self.source.read_snapshot()["version"])
        self.assertEqual(2, len(self.source.read_snapshot()["nodes"]))

    def test_first_access_on_grandchild_recovers_original_board(self):
        self.record(102, "12345678-child", kind="bg", jobId="12345678", parkedJobId="87654321")
        self.record(103, "87654321-grandchild", kind="bg", jobId="87654321")
        grandchild = session_work_plan_store(self.root, "claude:87654321-grandchild")
        expected = self.source.read_snapshot()
        self.assertEqual(expected, grandchild.read_snapshot())
        self.assertEqual(self.source.path, grandchild.path)
        self.assertFalse(_path(self.root, self.child).exists())
        self.assertFalse(_path(self.root, "claude:87654321-grandchild").exists())
        for path in self.directory.iterdir():
            path.unlink()
        grandchild.transaction(lambda doc: add_node(doc, None, "after two handoffs"), expected_version=1)
        self.assertEqual(2, self.source.read_snapshot()["version"])

    def test_empty_saved_board_preserves_version_and_shared_mutation(self):
        from ciel_runtime_support.work_plan_tree import remove_node
        self.source.transaction(lambda doc: remove_node(doc, "n1"))
        expected = self.source.read_snapshot()
        self.assertEqual([], expected["nodes"])
        self.assertEqual(2, expected["version"])
        child = session_work_plan_store(self.root, self.child)
        self.assertEqual(expected, child.read_snapshot())
        self.assertEqual(self.source.path, child.path)
        for path in self.directory.iterdir():
            path.unlink()
        child.transaction(lambda doc: add_node(doc, None, "new continued work"), expected_version=2)
        self.assertEqual(3, self.source.read_snapshot()["version"])
        self.assertFalse(_path(self.root, self.child).exists())

    def test_multihop_intermediate_split_board_is_preserved(self):
        self.record(102, "12345678-child", kind="bg", jobId="12345678", parkedJobId="87654321")
        self.record(103, "87654321-grandchild", kind="bg", jobId="87654321")
        intermediate = _path(self.root, self.child)
        WorkPlanStore(intermediate).transaction(lambda doc: add_node(doc, None, "split intermediate"))
        before = intermediate.read_bytes()
        with self.assertRaisesRegex(WorkPlanError, "two saved boards"):
            session_work_plan_store(self.root, "claude:87654321-grandchild").read_snapshot()
        self.assertEqual(before, intermediate.read_bytes())
        self.assertFalse(_path(self.root, "claude:87654321-grandchild").with_name("work-lineage.json").exists())

    def test_duplicate_immediate_job_does_not_choose_latest(self):
        self.record(103, "12345678-duplicate", kind="bg", jobId="12345678")
        self.assertEqual([], session_work_plan_store(self.root, self.child).read_snapshot()["nodes"])
        self.assertFalse(_path(self.root, self.child).with_name("work-lineage.json").exists())

    def test_mapping_survives_restart_without_native_records(self):
        expected = session_work_plan_store(self.root, self.child).read_snapshot()
        for path in self.directory.iterdir():
            path.unlink()
        from ciel_runtime_support.work_session_lineage import WorkSessionStore
        resumed = WorkSessionStore(self.root, self.child, store_factory=WorkPlanStore, notify=lambda *_: None)
        self.assertEqual(expected, resumed.read_snapshot())

    def test_observers_can_read_and_mutate_same_lineage_without_deadlock(self):
        from ciel_runtime_support.work_plan_store import subscribe_work_plan_changes
        child = session_work_plan_store(self.root, self.child)
        child.read_snapshot()
        observed = []
        def observe(path, before, after):
            observed.append(child.read_snapshot()["version"])
            if after["version"] == 2:
                child.transaction(lambda doc: add_node(doc, None, "observer continuation"))
        unsubscribe = subscribe_work_plan_changes(observe)
        try:
            child.transaction(lambda doc: add_node(doc, None, "second"))
        finally:
            unsubscribe()
        self.assertEqual([2, 3], observed)
        self.assertEqual(3, self.source.read_snapshot()["version"])

    def test_alias_cycle_and_invalid_target_fail_closed(self):
        child = session_work_plan_store(self.root, self.child)
        child.read_snapshot()
        marker = _path(self.root, self.child).with_name("work-lineage.json")
        original = json.loads(marker.read_text())
        marker.write_text(json.dumps(dict(original, canonical="claude:../../escape")))
        with self.assertRaises(WorkPlanError):
            child.read_snapshot()
        marker.write_text(json.dumps(original))
        parent_marker = _path(self.root, self.parent).with_name("work-lineage.json")
        parent_marker.write_text(json.dumps(dict(session=self.parent, canonical=self.child,
                                                authority="native-parked-handoff")))
        with self.assertRaisesRegex(WorkPlanError, "cycle"):
            child.read_snapshot()

    def test_unrelated_missing_store_snapshot_creates_no_files(self):
        root = self.root / "other-workspace"
        store = session_work_plan_store(root, "claude:unrelated")
        self.assertEqual([], store.read_snapshot()["nodes"])
        self.assertFalse(root.exists())

    def test_old_handle_follows_mapping_after_native_records_disappear(self):
        child = session_work_plan_store(self.root, self.child)
        child.read_snapshot()
        for path in self.directory.iterdir():
            path.unlink()
        child.transaction(lambda doc: add_node(doc, None, "after native exit"), expected_version=1)
        self.assertEqual(2, self.source.read_snapshot()["version"])
        self.assertFalse(_path(self.root, self.child).exists())

    def test_cross_process_resume_uses_persisted_canonical_mapping(self):
        import subprocess
        import sys
        child = session_work_plan_store(self.root, self.child)
        expected = child.read_snapshot()
        for path in self.directory.iterdir():
            path.unlink()
        code = ("import sys,json;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                "from ciel_runtime_support.work_plan_store import session_work_plan_store;"
                "print(json.dumps(session_work_plan_store(Path(sys.argv[2]),sys.argv[3]).read_snapshot()))")
        result = subprocess.run([sys.executable, "-I", "-c", code,
            str(Path(__import__("ciel_runtime_support.work_plan_store", fromlist=["__file__"]).__file__).resolve().parents[1]),
            str(self.root), self.child],
            capture_output=True, text=True, timeout=20)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(expected, json.loads(result.stdout))

    def transcript(self, sid, continued_in=None, folder="project", extra=()):
        path = self.directory.parent / "projects" / folder / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"type": "user", "sessionId": sid, "message": {"role": "user", "content": "hello"}}, *extra]
        if continued_in:
            rows.append({"type": "continued-in", "sessionId": sid, "continuedInSessionId": continued_in})
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def forget_native_records(self):
        for path in self.directory.iterdir():
            path.unlink()

    def test_continued_in_record_keeps_the_board_after_the_live_handoff_is_gone(self):
        # Eric 2026-12-23: the backgrounded copy first reached the router after
        # the parked original had exited, and showed an empty board.
        self.forget_native_records()
        self.transcript("parent", continued_in="12345678-child")
        self.transcript("12345678-child")
        child = session_work_plan_store(self.root, self.child)
        self.assertEqual(self.source.read_snapshot(), child.read_snapshot())
        self.assertEqual(self.source.path, child.path)
        child.transaction(lambda doc: add_node(doc, None, "continued"), expected_version=1)
        self.assertEqual(2, self.source.read_snapshot()["version"])
        self.assertTrue(_path(self.root, self.child).with_name("work-lineage.json").exists())

    def test_continued_in_chain_reaches_the_original_board(self):
        self.forget_native_records()
        self.transcript("parent", continued_in="12345678-child")
        self.transcript("12345678-child", continued_in="87654321-grandchild")
        self.transcript("87654321-grandchild")
        grandchild = session_work_plan_store(self.root, "claude:87654321-grandchild")
        self.assertEqual(self.source.read_snapshot(), grandchild.read_snapshot())
        self.assertEqual(self.source.path, grandchild.path)

    def test_continued_in_appended_after_a_first_read_is_found(self):
        self.forget_native_records()
        self.transcript("parent")
        self.transcript("12345678-child")
        child = session_work_plan_store(self.root, self.child)
        self.assertEqual([], child.read_snapshot()["nodes"])
        self.transcript("parent", continued_in="12345678-child")
        self.assertEqual(self.source.read_snapshot(), child.read_snapshot())

    def test_continued_in_never_replaces_a_board_the_copy_already_saved(self):
        self.forget_native_records()
        own = WorkPlanStore(_path(self.root, self.child))
        own.transaction(lambda doc: add_node(doc, None, "made in the copy"))
        self.transcript("parent", continued_in="12345678-child")
        self.transcript("12345678-child")
        child = session_work_plan_store(self.root, self.child)
        self.assertEqual(own.read_snapshot(), child.read_snapshot())
        child.transaction(lambda doc: add_node(doc, None, "still its own"), expected_version=1)
        self.assertEqual(1, self.source.read_snapshot()["version"])

    def test_only_a_top_level_record_in_the_same_project_links(self):
        self.forget_native_records()
        quoted = {"type": "user", "message": {"content": json.dumps(
            {"type": "continued-in", "continuedInSessionId": "12345678-child"})}}
        self.transcript("parent", extra=[quoted])
        self.transcript("12345678-child")
        self.transcript("parent", continued_in="12345678-child", folder="other-project")
        self.assertEqual([], session_work_plan_store(self.root, self.child).read_snapshot()["nodes"])
        self.assertFalse(_path(self.root, self.child).with_name("work-lineage.json").exists())

    def test_an_empty_conversation_is_told_which_board_has_open_goals(self):
        # Eric 2026-12-23: --continue opened a new conversation beside 19 open goals.
        from ciel_runtime_support.work_session_lineage import previous_boards
        self.forget_native_records()
        self.transcript("parent")
        self.transcript("fresh")
        self.transcript("boardless")
        rows = previous_boards(self.root, "claude:fresh", WorkPlanStore)
        self.assertEqual([("parent", 1)], [(row["session_id"], row["open_goals"]) for row in rows])
        self.assertEqual([], session_work_plan_store(self.root, "claude:fresh").read_snapshot()["nodes"])
        self.assertEqual([], previous_boards(self.root, "claude:parent", WorkPlanStore))
        # A conversation that has not written its transcript yet is told the same.
        self.assertEqual(["parent"], [row["session_id"] for row in
                                      previous_boards(self.root, "claude:no-transcript", WorkPlanStore)])

    def test_work_status_of_an_empty_board_names_the_previous_conversation(self):
        from ciel_runtime_support import work_mcp_tools as tools
        from ciel_runtime_support.work_plan_store import session_work_plan_store as store
        self.forget_native_records()
        self.transcript("parent")
        self.transcript("fresh")

        def status(session, **args):
            return tools.dispatch_work_tool(1, "work_status", {"session_id": session, **args},
                load_config=lambda: {}, state_dir=self.root,
                respond=lambda _id, text, is_error=False: {"text": text, "error": is_error},
                store=store(self.root, session))
        for args in ({}, {"projection": "display"}):
            state = json.loads(status("claude:fresh", format="json", **args)["text"])
            self.assertEqual(["parent"], [row["session_id"] for row in state["previous_boards"]], args)
            self.assertIn("ciel-runtime --resume", state["previous_boards_note"])
        self.assertIn("parent (1)", status("claude:fresh")["text"])
        self.assertNotIn("previous_boards", json.loads(status("claude:parent", format="json")["text"]))

    def test_unrelated_session_is_isolated(self):
        self.assertEqual([], session_work_plan_store(self.root, "claude:unrelated").read_snapshot()["nodes"])
        self.assertEqual([], session_work_plan_store(self.root, "codex:12345678-child").read_snapshot()["nodes"])

    def test_mismatched_cwd_domain_job_and_dead_identity_never_link(self):
        for changes in [dict(cwd="other"), dict(pidDomain="other"), dict(jobId="wrong"), dict(procStart="reused")]:
            with self.subTest(changes=changes):
                record_changes = dict(kind="bg", jobId="12345678")
                record_changes.update(changes)
                self.record(102, "12345678-child", **record_changes)
                self.assertEqual([], session_work_plan_store(self.root, self.child).read_snapshot()["nodes"])
        self.record(102, "12345678-child", kind="bg", jobId="12345678")
        with patch("ciel_runtime_support.claude_session_handoff._process_identity", return_value=""):
            self.assertEqual([], session_work_plan_store(self.root, self.child).read_snapshot()["nodes"])

    def test_preexisting_split_board_is_not_overwritten(self):
        path = _path(self.root, self.child)
        WorkPlanStore(path).transaction(lambda d: add_node(d, None, "separate new work"))
        before = path.read_bytes()
        original = self.source.path.read_bytes()
        with self.assertRaisesRegex(WorkPlanError, "two saved boards"):
            session_work_plan_store(self.root, self.child).read_snapshot()
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(original, self.source.path.read_bytes())

    def test_ambiguous_parent_is_error(self):
        self.record(103, "other-parent", parkedJobId="12345678", startedAt=900)
        with self.assertRaisesRegex(WorkPlanError, "multiple native parents"):
            session_work_plan_store(self.root, self.child).read_snapshot()

    def test_corrupt_alias_and_missing_source_fail_closed(self):
        child = session_work_plan_store(self.root, self.child)
        child.read_snapshot()
        marker = _path(self.root, self.child).with_name("work-lineage.json")
        original = marker.read_bytes()
        marker.write_text("[]")
        with self.assertRaises(WorkPlanError):
            child.read_snapshot()
        marker.write_bytes(original)
        self.source.path.unlink()
        with self.assertRaisesRegex(WorkPlanError, "source is missing"):
            child.read_snapshot()

    def test_ordinary_and_linked_snapshot_reads_do_not_take_store_lock(self):
        child = session_work_plan_store(self.root, self.child)
        child.read_snapshot()
        with patch("ciel_runtime_support.work_session_lineage.exclusive_file_lock", side_effect=AssertionError("snapshot locked")):
            child.read_snapshot()
            session_work_plan_store(self.root, "claude:unrelated").read_snapshot()
