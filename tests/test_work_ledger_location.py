"""Each workspace keeps its own Work fork ledger (kimbob 2026-12-10)."""
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_ledger_location as location
from ciel_runtime_support.work_parallel import WorkParallelStore, default_policy


def _lease(ident, scope, priority="P5"):
    return {"id": ident, "scope": scope, "item_id": "n" + ident, "priority": priority,
            "created_at": 1_700_000_000.0, "role": "worker", "mode": "fork", "plan_version": 1,
            "state": "reserved", "host_id": None, "slot": True, "usage": 0, "artifact": None,
            "rework": 0, "evidence": None, "idle_proof": None, "cleanup_proof": None}


def _board(workspace: Path, scope: str) -> None:
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()
    (workspace / "work-sessions" / digest).mkdir(parents=True)


KIMBOB, WALKIE = "claude:kimbob-session", "claude:walkie-session"


class WorkLedgerLocationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="ciel-ledger-split-"))
        self.config = self.root / "config"
        self.kimbob = self.config / "workspaces" / "7999f7d25fa1"
        self.walkie = self.config / "workspaces" / "aae7db361c7f"
        for workspace in (self.kimbob, self.walkie):
            workspace.mkdir(parents=True)
        _board(self.kimbob, KIMBOB)
        _board(self.walkie, WALKIE)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def _device(self, *, sqlite=True):
        doc = {"schema": 1, "version": 7, "policy": default_policy(), "launches": [],
               "leases": {"k1": _lease("k1", KIMBOB), "w1": _lease("w1", WALKIE),
                          "w2": _lease("w2", WALKIE, "P3")}}
        (self.config / location.LEDGER_NAME).write_text(json.dumps(doc), encoding="utf-8")
        if sqlite:
            WorkParallelStore(self.config / location.LEDGER_NAME).migrate_storage()
        return WorkParallelStore(self.config / location.LEDGER_NAME)

    def test_unsplit_workspace_keeps_using_the_device_ledger(self):
        self.assertEqual(location.ledger_path(self.config, self.kimbob), self.config / location.LEDGER_NAME)

    def test_split_keeps_only_this_workspaces_conversations(self):
        device = self._device()
        before = device.read()
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        path = location.ledger_path(self.config, self.kimbob)
        self.assertEqual(path, self.kimbob / location.LEDGER_NAME)
        mine = WorkParallelStore(path).read()
        self.assertEqual(set(mine["leases"]), {"k1"})
        self.assertEqual(mine["policy"], before["policy"])
        # The device ledger is left exactly as it was.
        self.assertEqual(device.read(), before)
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "already")
        self.assertEqual(location.split_from_device(self.config, self.walkie), "split")
        theirs = WorkParallelStore(location.ledger_path(self.config, self.walkie)).read()
        self.assertEqual(set(theirs["leases"]), {"w1", "w2"})

    def test_another_folders_fork_no_longer_reaches_this_ledger(self):
        self._device()
        location.split_from_device(self.config, self.kimbob)
        store = WorkParallelStore(location.ledger_path(self.config, self.kimbob))
        doc = store.read()
        store._change(lambda d: d["leases"].__setitem__("k2", _lease("k2", KIMBOB, "P3")), doc["version"])
        location.split_from_device(self.config, self.walkie)
        walkie = WorkParallelStore(location.ledger_path(self.config, self.walkie)).read()
        self.assertNotIn("k2", walkie["leases"])
        self.assertNotIn("k1", walkie["leases"])

    def test_json_device_ledger_is_split_too(self):
        self._device(sqlite=False)
        self.assertEqual(location.split_from_device(self.config, self.walkie), "split")
        path = location.ledger_path(self.config, self.walkie)
        self.assertEqual(set(WorkParallelStore(path).read()["leases"]), {"w1", "w2"})

    def test_board_kept_in_the_workspace_database_counts_as_here(self):
        scope = "claude:sqlite-board-session"
        digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()
        with sqlite3.connect(self.kimbob / "work-state.db") as db:
            db.execute("CREATE TABLE work_documents (store_name TEXT, scope_key TEXT, body TEXT)")
            db.execute("INSERT INTO work_documents VALUES ('boards', ?, '{}')", (digest,))
        doc = {"schema": 1, "version": 1, "policy": default_policy(), "launches": [],
               "leases": {"s1": _lease("s1", scope), "w1": _lease("w1", WALKIE)}}
        (self.config / location.LEDGER_NAME).write_text(json.dumps(doc), encoding="utf-8")
        WorkParallelStore(self.config / location.LEDGER_NAME).migrate_storage()
        location.split_from_device(self.config, self.kimbob)
        mine = WorkParallelStore(location.ledger_path(self.config, self.kimbob)).read()
        self.assertEqual(set(mine["leases"]), {"s1"})

    def test_interrupted_split_is_redone_and_never_used(self):
        self._device()
        (self.kimbob / location.DB_NAME).write_bytes(b"half-written")
        self.assertEqual(location.ledger_path(self.config, self.kimbob), self.config / location.LEDGER_NAME)
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        self.assertEqual(set(WorkParallelStore(location.ledger_path(self.config, self.kimbob)).read()["leases"]), {"k1"})

    def test_sidecars_move_with_the_ledger_and_device_files_stay(self):
        self._device()
        (self.config / "work-parallel-coordination.json").write_text("{}", encoding="utf-8")
        (self.config / "work-p0-assignment.key").write_text("k" * 64, encoding="utf-8")
        (self.config / "work-parallel-host.token").write_text("t", encoding="utf-8")
        (self.config / "work-parallel-native.json.lock").write_text("", encoding="utf-8")
        (self.config / "work-parallel-workspaces").mkdir()
        location.split_from_device(self.config, self.kimbob)
        self.assertTrue((self.kimbob / "work-parallel-coordination.json").is_file())
        self.assertEqual((self.kimbob / "work-p0-assignment.key").read_text(encoding="utf-8"), "k" * 64)
        self.assertFalse((self.kimbob / "work-parallel-host.token").exists())
        self.assertFalse((self.kimbob / "work-parallel-native.json.lock").exists())
        self.assertFalse((self.kimbob / "work-parallel-workspaces").exists())

    def test_worktrees_and_history_stay_in_the_device_directory(self):
        self._device()
        self.assertEqual(location.device_dir(self.kimbob / location.LEDGER_NAME), self.kimbob)
        location.split_from_device(self.config, self.kimbob)
        self.assertEqual(location.device_dir(self.kimbob / location.LEDGER_NAME), self.config)
        self.assertEqual(location.device_dir(self.config / location.LEDGER_NAME), self.config)

    def test_a_shared_directory_is_never_split(self):
        self._device()
        self.assertEqual(location.split_from_device(self.config, self.config), "shared")
        self.assertEqual(location.ledger_path(self.config, self.config), self.config / location.LEDGER_NAME)

    def test_new_workspace_without_a_device_ledger_starts_its_own(self):
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        path = location.ledger_path(self.config, self.kimbob)
        self.assertEqual(path, self.kimbob / location.LEDGER_NAME)
        self.assertEqual(WorkParallelStore(path).read()["leases"], {})

    def test_split_preserves_valid_p0_assignment_key_acl(self):
        from ciel_runtime_support.work_p0_assignment_key import P0AssignmentKeyStore

        self._device()
        device_key = P0AssignmentKeyStore.beside_ledger(
            self.config / location.LEDGER_NAME
        ).ensure_before_first_intent()
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        split_store = P0AssignmentKeyStore.beside_ledger(location.ledger_path(self.config, self.kimbob))
        self.assertEqual(split_store.read(), device_key)

    def test_already_split_p0_key_with_permissive_acl_is_repaired(self):
        import os
        import shutil
        from ciel_runtime_support.work_p0_assignment_key import (
            P0AssignmentKeyStore,
            P0AssignmentKeyUnavailable,
        )

        self._device()
        device_key = P0AssignmentKeyStore.beside_ledger(
            self.config / location.LEDGER_NAME
        ).ensure_before_first_intent()
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        target = self.kimbob / location.P0_KEY_NAME
        target.unlink()
        shutil.copyfile(self.config / location.P0_KEY_NAME, target)
        if os.name != "nt":
            target.chmod(0o644)
        with self.assertRaises(P0AssignmentKeyUnavailable) as ctx:
            P0AssignmentKeyStore(target).read()
        self.assertEqual(ctx.exception.reason, "acl_invalid")
        events = []
        self.assertEqual(
            location.split_from_device(self.config, self.kimbob, log=lambda lvl, msg: events.append((lvl, msg))),
            "already",
        )
        self.assertEqual(P0AssignmentKeyStore(target).read(), device_key)
        self.assertTrue(any("work_ledger_split_key_acl_repaired" in msg for _, msg in events))

    def test_already_split_p0_key_with_different_bytes_is_not_repaired(self):
        import os
        from ciel_runtime_support.work_p0_assignment_key import (
            P0AssignmentKeyStore,
            P0AssignmentKeyUnavailable,
        )

        self._device()
        P0AssignmentKeyStore.beside_ledger(
            self.config / location.LEDGER_NAME
        ).ensure_before_first_intent()
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        target = self.kimbob / location.P0_KEY_NAME
        target.unlink()
        target.write_text("a" * 64, encoding="ascii")
        if os.name != "nt":
            target.chmod(0o644)
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "already")
        with self.assertRaises(P0AssignmentKeyUnavailable) as ctx:
            P0AssignmentKeyStore(target).read()
        self.assertEqual(ctx.exception.reason, "acl_invalid")

    def test_already_split_p0_key_is_not_repaired_when_device_key_is_invalid(self):
        import os
        from ciel_runtime_support.work_p0_assignment_key import (
            P0AssignmentKeyStore,
            P0AssignmentKeyUnavailable,
        )

        self._device()
        device_path = self.config / location.P0_KEY_NAME
        device_path.write_text("b" * 64, encoding="ascii")
        if os.name != "nt":
            device_path.chmod(0o644)
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "split")
        target = self.kimbob / location.P0_KEY_NAME
        if os.name != "nt":
            target.chmod(0o644)
        self.assertEqual(location.split_from_device(self.config, self.kimbob), "already")
        with self.assertRaises(P0AssignmentKeyUnavailable) as ctx:
            P0AssignmentKeyStore(target).read()
        self.assertEqual(ctx.exception.reason, "acl_invalid")


if __name__ == "__main__":
    unittest.main()
