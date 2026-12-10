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
import stat
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

LEDGER_NAME = "work-parallel.json"
DB_NAME = "work-parallel.db"
MARKER_NAME = "work-parallel-split.json"
P0_KEY_NAME = "work-p0-assignment.key"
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


def _copy_p0_key(source: Path, target: Path) -> None:
    """Copy a validated device P0 key with private ACL/mode intact.

    ``shutil.copyfile`` inherits directory ACLs on Windows and umask on POSIX,
    which makes ``P0AssignmentKeyStore.read`` reject the split copy as
    ``acl_invalid``. An already-invalid device key is copied as-is so the
    fail-closed check stays intact instead of laundering a tampered key.
    """
    from .work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable

    try:
        key = P0AssignmentKeyStore(source).read()
    except P0AssignmentKeyUnavailable:
        shutil.copyfile(source, target)
        return
    raw = key.hex().encode("ascii")
    temporary = target.with_name(f"{target.name}.split-{uuid.uuid4().hex[:16]}.tmp")
    descriptor = None
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = None
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "nt":
            P0AssignmentKeyStore._restrict_windows_acl(temporary)
        else:
            temporary.chmod(0o600)
        target.unlink(missing_ok=True)
        os.link(temporary, target)
        if os.name != "nt":
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        if P0AssignmentKeyStore(target).read() != key:
            raise P0AssignmentKeyUnavailable(
                "split P0 assignment derivation key verification failed; recovery required")
    finally:
        if descriptor is not None:
            os.close(descriptor)
        temporary.unlink(missing_ok=True)


def _read_regular_key_text(path: Path) -> str | None:
    """Read an exact 64-byte regular key file without following links."""
    if path.is_symlink():
        return None
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = None
    try:
        descriptor = os.open(path, flags)
        facts = os.fstat(descriptor)
        if not stat.S_ISREG(facts.st_mode) or facts.st_size != 64:
            return None
        with os.fdopen(descriptor, "r", encoding="ascii", newline="") as handle:
            descriptor = None
            return handle.read(65)
    except (OSError, UnicodeError):
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _repair_split_p0_key_acl(config: Path, workspace: Path, *,
                             log: Callable[[str, str], Any] | None = None) -> str:
    """Repair ACL/mode on a split P0 key left permissive by an earlier ``copyfile``.

    Only repairs when the workspace copy fails solely with ``acl_invalid``, the
    device key passes full validation, and both files hold identical key bytes.
    """
    from .durable_file_lock import exclusive_file_lock
    from .work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable

    target, source = workspace / P0_KEY_NAME, config / P0_KEY_NAME
    if (not is_split(workspace) or not target.exists() or target.is_symlink()
            or not source.exists() or source.is_symlink()):
        return "noop"
    target_store = P0AssignmentKeyStore(target)
    try:
        target_store.read()
        return "ok"
    except P0AssignmentKeyUnavailable as error:
        if error.reason != "acl_invalid":
            return "skipped"
    try:
        device_key = P0AssignmentKeyStore(source).read()
    except P0AssignmentKeyUnavailable:
        return "skipped"
    with exclusive_file_lock(target):
        try:
            target_store.read()
            return "ok"
        except P0AssignmentKeyUnavailable as error:
            if error.reason != "acl_invalid":
                return "skipped"
        if _read_regular_key_text(target) != device_key.hex():
            return "skipped"
        if os.name == "nt":
            P0AssignmentKeyStore._restrict_windows_acl(target)
        else:
            target.chmod(0o600)
        if target_store.read() != device_key:
            return "skipped"
    if log is not None:
        log("INFO", f"work_ledger_split_key_acl_repaired workspace={workspace.name}")
    return "repaired"


def split_from_device(config_dir: Any = None, workspace_state_dir: Any = None, *,
                      log: Callable[[str, str], Any] | None = None) -> str:
    """Give this workspace its own ledger, once. Returns the outcome."""
    from .durable_file_lock import exclusive_file_lock

    config, workspace = _dirs(config_dir, workspace_state_dir)
    if _same(config, workspace):
        return "shared"
    if is_split(workspace):
        _repair_split_p0_key_acl(config, workspace, log=log)
        return "already"
    workspace.mkdir(parents=True, exist_ok=True)
    device_json, device_db = config / LEDGER_NAME, config / DB_NAME
    counts = {"kept": 0, "dropped": 0}
    copied: list[str] = []
    with exclusive_file_lock(device_json):
        if is_split(workspace):
            _repair_split_p0_key_acl(config, workspace, log=log)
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
            if name == P0_KEY_NAME:
                _copy_p0_key(entry, workspace / name)
            else:
                shutil.copyfile(entry, workspace / name)
            copied.append(name)
        _write_json(workspace / MARKER_NAME, {
            "split_at": time.time(), "source": str(config), "copied": copied, **counts})
    if log is not None:
        log("INFO", f"work_ledger_split workspace={workspace.name} kept={counts['kept']} "
                    f"dropped={counts['dropped']} files={len(copied)}")
    return "split"
