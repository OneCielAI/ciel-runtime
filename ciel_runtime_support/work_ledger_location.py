"""Where a workspace's Work fork ledger lives, and its one-time split.

The fork ledger and its sidecars were one device-wide set in ``CONFIG_DIR``
(8eee6e8, 2026-11-03). Every folder's sessions then shared one set of P1–P5
slot limits: on 2026-12-10 ``H:\\ciel-kimbob`` could not start its P5 item
while ``G:\\ciel-walkie`` held the only P5 slot of the machine.

Each workspace now keeps its own ledger in its state directory
(``CONFIG_DIR/workspaces/<digest>``). The router splits it from the device
ledger once, at startup, before it serves: the device database and sidecars
are copied, and the copy keeps only the leases of conversations whose Work
board lives in this workspace. A marker file written last makes the split
authoritative; until it exists every process keeps using the device ledger,
so a crash mid-split, or a hook process that runs before the router restarts,
never writes to a half-made copy. The device ledger itself is left as it was.

Fork worktree manifests and history assets stay device-wide (they are keyed
by repository and lease, so no workspace contends for them); ``device_dir``
maps a split ledger back to that directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

LEDGER_NAME = "work-parallel.json"
DB_NAME = "work-parallel.db"
MARKER_NAME = "work-parallel-split.json"
# Files beside the ledger that its sidecar stores open with ``with_name``.
SIDECAR_PREFIXES = ("work-parallel-", "work-p0-")
SKIPPED_SUFFIXES = (".lock", ".tmp", "-wal", "-shm")
SKIPPED_NAMES = (MARKER_NAME, "work-parallel-host.token")


def _same(left: Path, right: Path) -> bool:
    try:
        return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(str(Path(right).resolve()))
    except OSError:
        return os.path.normcase(str(left)) == os.path.normcase(str(right))


def _dirs(config_dir: Any = None, workspace_state_dir: Any = None) -> tuple[Path, Path]:
    from . import runtime_paths

    config = Path(config_dir) if config_dir is not None else Path(runtime_paths.CONFIG_DIR)
    if workspace_state_dir is not None:
        return config, Path(workspace_state_dir)
    if _same(config, Path(runtime_paths.CONFIG_DIR)):
        return config, Path(runtime_paths.WORKSPACE_STATE_DIR)
    # A caller-chosen directory (tests, tools) is its own ledger home.
    return config, config


def is_split(workspace_state_dir: Path) -> bool:
    return (Path(workspace_state_dir) / MARKER_NAME).is_file()


def ledger_path(config_dir: Any = None, workspace_state_dir: Any = None) -> Path:
    """This workspace's ledger once split, else the device ledger."""
    config, workspace = _dirs(config_dir, workspace_state_dir)
    if not _same(config, workspace) and is_split(workspace):
        return workspace / LEDGER_NAME
    return config / LEDGER_NAME


def device_dir(path: Any) -> Path:
    """Device directory for worktree manifests and history assets of a ledger."""
    parent = Path(path).parent
    if parent.parent.name == "workspaces" and is_split(parent):
        return parent.parent.parent
    return parent


def _workspace_documents(workspace: Path) -> set[str]:
    """Scope keys of the boards and lineage kept in the workspace database."""
    database = workspace / "work-state.db"
    if not database.is_file():
        return set()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_documents'").fetchone() is None:
            return set()
        return {key for (key,) in db.execute("SELECT DISTINCT scope_key FROM work_documents")}


def _here(workspace: Path) -> Callable[[str], bool]:
    """Whether a conversation's Work board lives in this workspace."""
    documents = _workspace_documents(workspace)

    def check(scope: str) -> bool:
        digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()
        return (workspace / "work-sessions" / digest).is_dir() or digest in documents or scope in documents
    return check


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _copy_database(source: Path, target: Path) -> None:
    # One connection holds the write lock so device writers wait until the copy
    # is complete; a second one reads the copy (SQLite refuses a backup from
    # the connection that is writing, and Python retries that refusal forever).
    with closing(sqlite3.connect(source, timeout=30, isolation_level=None)) as holder, \
            closing(sqlite3.connect(source, timeout=30, isolation_level=None)) as src, \
            closing(sqlite3.connect(target, isolation_level=None)) as dst:
        holder.execute("BEGIN IMMEDIATE")
        try:
            src.backup(dst)
        finally:
            holder.execute("ROLLBACK")


def _filter_database(target: Path, workspace: Path) -> dict[str, int]:
    here = _here(workspace)
    kept = dropped = 0
    with closing(sqlite3.connect(target, isolation_level=None)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ("leases", "leases_archive"):
                if table not in tables:
                    continue
                for ident, scope in db.execute(f"SELECT id, scope FROM {table}").fetchall():
                    if here(scope):
                        kept += table == "leases"
                    else:
                        dropped += table == "leases"
                        db.execute(f"DELETE FROM {table} WHERE id=?", (ident,))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError("split Work ledger failed its integrity check")
    return {"kept": kept, "dropped": dropped}


def _filter_json(target: Path, workspace: Path) -> dict[str, int]:
    check = _here(workspace)
    document = json.loads(target.read_text(encoding="utf-8"))
    leases = document.get("leases") or {}
    mine = {key: row for key, row in leases.items() if check(str(row.get("scope") or ""))}
    document["leases"] = mine
    _write_json(target, document)
    return {"kept": len(mine), "dropped": len(leases) - len(mine)}


def split_from_device(config_dir: Any = None, workspace_state_dir: Any = None, *,
                      log: Callable[[str, str], Any] | None = None) -> str:
    """Give this workspace its own ledger, once. Returns the outcome."""
    from .durable_file_lock import exclusive_file_lock

    config, workspace = _dirs(config_dir, workspace_state_dir)
    if _same(config, workspace):
        return "shared"
    if is_split(workspace):
        return "already"
    workspace.mkdir(parents=True, exist_ok=True)
    device_json, device_db = config / LEDGER_NAME, config / DB_NAME
    counts = {"kept": 0, "dropped": 0}
    copied: list[str] = []
    with exclusive_file_lock(device_json):
        if is_split(workspace):
            return "already"
        # Leftovers of an interrupted split were never authoritative: start over.
        for leftover in (workspace / LEDGER_NAME, workspace / DB_NAME,
                         workspace / (DB_NAME + "-wal"), workspace / (DB_NAME + "-shm")):
            leftover.unlink(missing_ok=True)
        if device_db.is_file():
            _copy_database(device_db, workspace / DB_NAME)
            copied.append(DB_NAME)
            counts = _filter_database(workspace / DB_NAME, workspace)
        elif device_json.is_file():
            shutil.copyfile(device_json, workspace / LEDGER_NAME)
            copied.append(LEDGER_NAME)
            counts = _filter_json(workspace / LEDGER_NAME, workspace)
        for entry in sorted(config.iterdir()) if config.is_dir() else ():
            name = entry.name
            if (not name.startswith(SIDECAR_PREFIXES) or name in SKIPPED_NAMES
                    or name.endswith(SKIPPED_SUFFIXES) or not entry.is_file()):
                continue
            shutil.copyfile(entry, workspace / name)
            copied.append(name)
        _write_json(workspace / MARKER_NAME, {
            "split_at": time.time(), "source": str(config), "copied": copied, **counts})
    if log is not None:
        log("INFO", f"work_ledger_split workspace={workspace.name} kept={counts['kept']} "
                    f"dropped={counts['dropped']} files={len(copied)}")
    return "split"
