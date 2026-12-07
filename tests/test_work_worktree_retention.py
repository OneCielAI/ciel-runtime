"""Tests for N-day retention cleanup of completed Work item worktrees."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_history_assets import asset_directory
from ciel_runtime_support.work_live_settings import _set, settings
from ciel_runtime_support.work_parallel import WorkParallelStore
from ciel_runtime_support.work_parallel_workspace import bind, prepare, set_activity
from ciel_runtime_support.work_plan_store import session_work_plan_store
from ciel_runtime_support.work_settings_menu import DESCRIPTIONS, NUMBER_PRESETS, NUMBER_RANGES
from ciel_runtime_support.work_storage_application import WorkStorageApplication
from ciel_runtime_support.work_worktree_retention import (
    DEFAULT_DAYS,
    KEY,
    retention_days,
    set_retention_days,
    sweep_completed_worktrees,
)


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return done.stdout.strip()


class WorktreeRetentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="worktree-retention-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.cfg_dir = self.root / "config"
        self.state_dir = self.root / "workspace-state"
        for folder in (self.repo, self.cfg_dir, self.state_dir):
            folder.mkdir(parents=True, exist_ok=True)
        _git(self.repo, "init", "-q")
        _git(self.repo, "config", "user.name", "fixture")
        _git(self.repo, "config", "user.email", "fixture@example.invalid")
        (self.repo / "app.txt").write_text("base\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-qm", "base")
        self.identity = "claude:retention-session"
        self.board_store = session_work_plan_store(self.state_dir, self.identity)
        self.ledger = WorkParallelStore(self.cfg_dir / "work-parallel.json")

    def _seed_done_lease(self, item_title: str, *, completed_at: float | None = 1000.0,
                         board_status: str = "done", dirty: bool = False):
        _, item_id = self.board_store.transaction(lambda d: tree.add_node(d, None, item_title))
        if board_status == "done":
            def finish(d):
                tree.update_node(d, item_id, status="done", evidence="verified", now=completed_at or 1000.0)
                if completed_at is None:
                    d["nodes"][-1].pop("completed_at", None)
            self.board_store.transaction(finish)
        lease_id = f"lease-{item_id}-" + ("1" * 20)
        ws = prepare(self.repo, lease_id, config_dir=self.cfg_dir)
        host_id = "agent-" + lease_id[:8]
        bind(self.repo, lease_id, host_id, config_dir=self.cfg_dir)
        ws_path = Path(ws["path"])
        (ws_path / (item_id + ".txt")).write_text("work " + item_id + "\n", encoding="utf-8")
        _git(ws_path, "add", ".")
        _git(ws_path, "commit", "-qm", "done " + item_id)
        head = _git(ws_path, "rev-parse", "HEAD")
        if dirty:
            (ws_path / "uncommitted.txt").write_text("keep me\n", encoding="utf-8")
        idle_proof = "idle-proof-" + lease_id[:12]
        set_activity(self.repo, lease_id, host_id, idle=True, proof=idle_proof, config_dir=self.cfg_dir)
        plan_ver = self.board_store.read()["version"]
        def finalize_row(d):
            row = {
                "id": lease_id,
                "scope": self.identity,
                "item_id": item_id,
                "priority": "P1",
                "created_at": 100.0,
                "role": "worker",
                "mode": "fork",
                "plan_version": plan_ver,
                "state": "done",
                "host_id": host_id,
                "slot": False,
                "usage": 0,
                "artifact": "a" * 64,
                "rework": 0,
                "evidence": "verified",
                "idle_proof": idle_proof,
                "cleanup_proof": f"retained verified workspace {ws['path']} at {head}",
                "workspace": {"repo": str(self.repo.resolve()), "path": ws["path"],
                              "branch": ws["branch"], "head": head},
            }
            d["leases"][lease_id] = row
            return row
        self.ledger._change(finalize_row, self.ledger.read()["version"])
        return lease_id, item_id, ws_path, ws["branch"], head

    def test_setting_validation_and_live_projection(self):
        cfg = {}
        self.assertEqual(DEFAULT_DAYS, retention_days(cfg))
        self.assertEqual(DEFAULT_DAYS, retention_days({KEY: True}))
        saved = []
        _set(cfg, KEY, "14", lambda c: saved.append(dict(c)))
        self.assertEqual(14, retention_days(cfg))
        _set(cfg, KEY, "off", lambda c: saved.append(dict(c)))
        self.assertEqual(0, retention_days(cfg))
        _set(cfg, KEY, "reset", lambda c: saved.append(dict(c)))
        self.assertEqual(DEFAULT_DAYS, retention_days(cfg))
        self.assertNotIn(KEY, cfg)
        with self.assertRaises(ValueError):
            set_retention_days(cfg, "366")
        with self.assertRaises(ValueError):
            set_retention_days(cfg, "-1")
        projected = settings(cfg, {}, None)["settings"]
        row = next(r for r in projected if r["key"] == KEY)
        self.assertEqual(DEFAULT_DAYS, row["value"])
        self.assertEqual("number", row["kind"])
        self.assertIn(KEY, NUMBER_RANGES)
        self.assertIn(KEY, NUMBER_PRESETS)
        self.assertIn(KEY, DESCRIPTIONS)

    def test_removes_clean_completed_worktree_after_n_days_and_preserves_bundle_and_branch(self):
        lease_id, _item_id, ws_path, branch, head = self._seed_done_lease("completed work", completed_at=1000.0)
        cfg = {KEY: 7}
        # One second before 7 days: kept.
        before = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=True,
                                           now=1000.0 + 7 * 86400 - 1)
        self.assertEqual([], before["candidates"])
        self.assertTrue(ws_path.is_dir())
        # At 7 days: dry-run previews, apply archives bundle and removes worktree cleanly.
        preview = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=True,
                                            now=1000.0 + 7 * 86400)
        self.assertEqual(1, len(preview["candidates"]))
        self.assertEqual(lease_id, preview["candidates"][0]["lease_id"])
        self.assertTrue(ws_path.is_dir())

        applied = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=False,
                                            now=1000.0 + 7 * 86400)
        self.assertEqual(1, len(applied["removed"]))
        self.assertFalse(ws_path.exists())
        # The local branch keeps the exact HEAD; no full-history bundle is written.
        self.assertEqual(head, _git(self.repo, "rev-parse", "refs/heads/" + branch))
        bundle = asset_directory(self.cfg_dir, {"scope": self.identity, "id": lease_id}) / "worktree.bundle"
        self.assertFalse(bundle.exists())
        # Restorable from the retained branch.
        restored = self.root / "restored"
        _git(self.repo, "worktree", "add", "-q", str(restored), branch)
        self.assertEqual(head, _git(restored, "rev-parse", "HEAD"))

    def test_detached_worktree_and_branch_mismatch_are_retained(self):
        from ciel_runtime_support.work_worktree_retention import _branch_keeps_head
        lease_id, _, ws_path, branch, head = self._seed_done_lease("moved branch", completed_at=1000.0)
        with self.assertRaisesRegex(ValueError, "does not hold the worktree HEAD"):
            _branch_keeps_head(str(self.repo), branch, _git(self.repo, "rev-parse", head + "~1"))
        _branch_keeps_head(str(self.repo), branch, head)
        # A worktree no longer on its owned branch fails ownership verification and stays.
        _git(ws_path, "checkout", "-q", "--detach")
        result = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 1}, dry_run=False,
                                           now=1000.0 + 2 * 86400)
        self.assertEqual([], result["removed"])
        self.assertTrue(ws_path.is_dir())
        self.assertEqual(lease_id, result["retained"][0]["lease_id"])

    def test_dirty_reopened_unknown_time_and_off_are_retained(self):
        _, _, dirty_path, _, _ = self._seed_done_lease("dirty item", completed_at=1000.0, dirty=True)
        _, _, reopened_path, _, _ = self._seed_done_lease("reopened item", completed_at=1000.0, board_status="pending")
        _, _, unknown_path, _, _ = self._seed_done_lease("unknown time", completed_at=None)

        off = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 0}, dry_run=False,
                                        now=1000.0 + 30 * 86400)
        self.assertFalse(off["enabled"])
        self.assertEqual([], off["removed"])

        applied = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 3}, dry_run=False,
                                            now=1000.0 + 10 * 86400)
        self.assertEqual([], applied["removed"])
        reasons = {Path(row["path"]).resolve(): row["reason"] for row in applied["retained"]}
        self.assertIn("dirty worktree retained", reasons[dirty_path.resolve()])
        self.assertEqual("item_reopened", reasons[reopened_path.resolve()])
        self.assertEqual("completion_time_unknown", reasons[unknown_path.resolve()])
        self.assertTrue(dirty_path.is_dir())
        self.assertTrue(reopened_path.is_dir())
        self.assertTrue(unknown_path.is_dir())

    def test_preview_matches_apply_and_retained_rows_are_not_rechecked_for_a_day(self):
        _, _, dirty_path, _, _ = self._seed_done_lease("dirty preview", completed_at=1000.0, dirty=True)
        cfg = {KEY: 1}
        preview = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=True,
                                            now=1000.0 + 2 * 86400)
        self.assertEqual([], preview["candidates"])
        self.assertEqual("dirty worktree retained, including untracked or ignored files",
                         preview["retained"][0]["reason"])
        first = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=False,
                                          now=1000.0 + 2 * 86400)
        self.assertNotIn("cached", first["retained"][0])
        again = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=False,
                                          now=1000.0 + 2 * 86400 + 3600)
        self.assertTrue(again["retained"][0]["cached"])
        later = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config=cfg, dry_run=False,
                                          now=1000.0 + 3 * 86400 + 1)
        self.assertNotIn("cached", later["retained"][0])
        self.assertTrue(dirty_path.is_dir())

    def test_one_sweep_checks_at_most_limit_worktrees(self):
        paths = [self._seed_done_lease(f"batch {n}", completed_at=1000.0)[2] for n in range(3)]
        result = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 1}, dry_run=False,
                                           now=1000.0 + 2 * 86400, limit=2)
        self.assertEqual(2, len(result["removed"]))
        self.assertEqual(1, result["deferred"])
        self.assertEqual(1, sum(path.exists() for path in paths))
        rest = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 1}, dry_run=False,
                                         now=1000.0 + 2 * 86400, limit=2)
        self.assertEqual(1, len(rest["removed"]))
        self.assertFalse(any(path.exists() for path in paths))

    def test_storage_application_maintenance_exposes_worktree_preview_and_apply(self):
        _, _, ws_path, _, _ = self._seed_done_lease("storage surface", completed_at=1000.0)
        (self.state_dir / "config.json").write_text('{"work_worktree_retention_days": 1}', encoding="utf-8")
        app = WorkStorageApplication(self.state_dir, self.cfg_dir)
        preview = app.execute("maintenance-preview")
        self.assertIn("worktrees", preview["results"])
        self.assertEqual(1, len(preview["results"]["worktrees"]["candidates"]))
        self.assertTrue(ws_path.is_dir())
        applied = app.execute("maintenance-apply", confirmed=True)
        self.assertEqual(1, len(applied["results"]["worktrees"]["removed"]))
        self.assertFalse(ws_path.exists())


class WorktreeRetentionSqliteLedgerTests(WorktreeRetentionTests):
    """The device ledger is SQLite on every live install (Andy, Celly 2026-12-06)."""

    def _seed_done_lease(self, *args, **kwargs):
        seeded = super()._seed_done_lease(*args, **kwargs)
        self.ledger.migrate_storage()
        return seeded

    def test_sqlite_ledger_sweeps_live_and_archived_done_leases(self):
        from ciel_runtime_support.work_parallel_sqlite import sqlite_path_for
        live_id, _, live_path, _, _ = self._seed_done_lease("sqlite live", completed_at=1000.0)
        archived_id, _, archived_path, _, _ = self._seed_done_lease("sqlite archived", completed_at=1000.0)
        self.assertTrue(sqlite_path_for(self.ledger.path).exists())
        # Move one done lease into the archive table the way terminal expiry does.
        version = self.ledger.read()["version"]
        self.ledger._change(lambda d: d["leases"].pop(archived_id) and None, version)
        self.assertNotIn(archived_id, self.ledger.read()["leases"])
        self.assertEqual([archived_id], [row["lease"]["id"] for row in self.ledger.archived_leases_in_state("done")])
        preview = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 1}, dry_run=True,
                                            now=1000.0 + 2 * 86400)
        self.assertEqual([], preview["errors"])
        self.assertEqual({live_id, archived_id}, {row["lease_id"] for row in preview["candidates"]})
        applied = sweep_completed_worktrees(self.state_dir, self.cfg_dir, config={KEY: 1}, dry_run=False,
                                            now=1000.0 + 2 * 86400)
        self.assertEqual({live_id, archived_id}, {row["lease_id"] for row in applied["removed"]})
        self.assertFalse(live_path.exists())
        self.assertFalse(archived_path.exists())
