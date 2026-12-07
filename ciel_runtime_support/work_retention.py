"""Workspace-local completed Work retention; no transcript or artifact deletion."""
from __future__ import annotations

from pathlib import Path
import re
import threading
import time
from typing import Any, Callable

from .work_plan_store import WorkPlanStore
from .work_plan_tree import COMPLETED_RETENTION_SECONDS, WorkPlanError

WORK_COMPLETED_AUTO_DELETE_KEY = "work_completed_auto_delete"


def retention_enabled(config: dict[str, Any]) -> bool:
    return config.get(WORK_COMPLETED_AUTO_DELETE_KEY) is not False


def retention_status(config: dict[str, Any]) -> dict[str, Any]:
    return {"enabled": retention_enabled(config), "completed_after_seconds": COMPLETED_RETENTION_SECONDS,
            "sweep_interval_seconds": 60, "focused_items_preserved": True}


class WorkRetentionService:
    def __init__(self, state_dir: Path, load_config: Callable[[], dict[str, Any]],
                 log: Callable[[str, str], Any], *, interval: float = 60.0,
                 expire_ledger: Callable[[float], int] | None = None) -> None:
        self.root = Path(state_dir) / "work-sessions"
        self.load_config = load_config
        self.log = log
        self.interval = max(1.0, interval)
        self.expire_ledger = expire_ledger
        self._next_ledger_sweep = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def sweep(self) -> int:
        if not retention_enabled(self.load_config()):
            return 0
        removed = 0
        seen: set[str] = set()
        from .work_sqlite_store import list_document_scopes, workspace_db_path
        db_path = workspace_db_path(self.root.parent)
        for scope_hash in list_document_scopes(db_path, "boards"):
            if not re.fullmatch(r"[a-f0-9]{64}", scope_hash):
                continue
            seen.add(scope_hash)
            path = self.root / scope_hash / "work-plan.json"
            try:
                store = WorkPlanStore(path)
                store.read_snapshot()
                removed += store.expire_completed()
            except (OSError, WorkPlanError):
                self.log("WARN", "work_retention_skipped reason=state_unavailable")
        if (self.root.is_dir() and not self.root.is_symlink()
                and not (getattr(self.root.lstat(), "st_file_attributes", 0) & 1024)):
            for folder in self.root.iterdir():
                if (folder.name in seen or not re.fullmatch(r"[a-f0-9]{64}", folder.name)
                        or not folder.is_dir() or folder.is_symlink()
                        or getattr(folder.lstat(), "st_file_attributes", 0) & 1024):
                    continue
                path = folder / "work-plan.json"
                if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 1024):
                    continue
                try:
                    store = WorkPlanStore(path)
                    store.read_snapshot()
                    removed += store.expire_completed()
                except (OSError, WorkPlanError):
                    self.log("WARN", "work_retention_skipped reason=state_unavailable")
        if removed:
            self.log("INFO", f"work_completed_expired nodes={removed}")
        return removed

    def _storage_maintenance(self) -> None:
        """Hourly bounded-growth pass when the workspace storage policy allows it."""
        from .runtime_paths import CONFIG_DIR
        from .work_sqlite_store import read_policy, workspace_db_path
        state_dir = self.root.parent
        if not workspace_db_path(state_dir).is_file() or not read_policy(workspace_db_path(state_dir))["auto_maintenance_enabled"]:
            return
        from .work_storage_maintenance import run
        result = run(state_dir, CONFIG_DIR, dry_run=False)
        archived = sum(int(row.get("archived") or 0) for row in result["side"])
        purged = sum(int(row.get("total") or 0) for row in result["archives"].values())
        if archived or purged or result["tombstones"].get("tombstones"):
            self.log("INFO", f"work_storage_maintenance side_archived={archived} archives_purged={purged} "
                             f"tombstones_purged={result['tombstones'].get('tombstones', 0)}")

    def _worktree_maintenance(self, config: dict[str, Any]) -> None:
        from .runtime_paths import CONFIG_DIR
        from .work_worktree_retention import sweep_completed_worktrees
        result = sweep_completed_worktrees(self.root.parent, CONFIG_DIR, config=config, dry_run=False)
        if result["removed"] or result["errors"]:
            self.log(
                "INFO",
                f"work_worktree_retention removed={len(result['removed'])} "
                f"retained={len(result['retained'])} errors={len(result['errors'])}",
            )

    def bind_lifecycle(self, start: Callable[[], Any], stop: Callable[[], Any]) -> tuple[Callable[[], None], Callable[[], None]]:
        def start_services() -> None:
            self.start()
            start()
        def stop_services() -> None:
            self.stop()
            stop()
        return start_services, stop_services

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        def run() -> None:
            while not self._stop.is_set():
                try:
                    self.sweep()
                    now = time.monotonic()
                    if self.expire_ledger is not None and now >= self._next_ledger_sweep:
                        self._next_ledger_sweep = now + 3600
                        cfg = self.load_config()
                        if retention_enabled(cfg):
                            removed = self.expire_ledger(time.time())
                            if removed:
                                self.log("INFO", f"work_ledger_history_expired leases={removed}")
                            self._storage_maintenance()
                        self._worktree_maintenance(cfg)
                except Exception as error:
                    self.log("WARN", f"work_retention_failed error={type(error).__name__}")
                self._stop.wait(self.interval)
        self._thread = threading.Thread(target=run, name="work-retention", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
