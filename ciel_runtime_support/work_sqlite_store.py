"""Shared SQLite persistence, migration, backup, and space-reclamation engine for Work & Side state."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Callable

from .durable_file_lock import exclusive_file_lock
from .work_parallel_primitives import (
    WorkParallelConflict,
    WorkParallelError,
    WorkParallelStateUnavailable,
    unique_object,
)

SCHEMA_VERSION = 1
DEVICE_DB_NAME = "work-parallel.db"
WORKSPACE_DB_NAME = "work-state.db"
CHECKPOINT_MODES = frozenset(("PASSIVE", "FULL", "RESTART", "TRUNCATE"))

DEFAULT_STORAGE_POLICY: dict[str, Any] = {
    "completed_max_age_days": 30,
    "completed_max_count_per_store": 2000,
    "archive_max_age_days": 30,
    "archive_max_count": 2000,
    "backup_keep_count": 10,
    "backup_max_age_days": 30,
    "wal_checkpoint_threshold_bytes": 16 * 1024 * 1024,
    "auto_maintenance_enabled": True,
}


def device_db_path(config_dir: Path | str) -> Path:
    return Path(config_dir).resolve() / DEVICE_DB_NAME


def workspace_db_path(state_dir: Path | str) -> Path:
    return Path(state_dir).resolve() / WORKSPACE_DB_NAME


def _encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _decode(raw: str) -> Any:
    return json.loads(raw, object_pairs_hook=unique_object)


def _is_busy_error(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        return (code & 255) in (5, 6)
    return str(exc).lower() in ("database is locked", "database table is locked")


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _ensure_schema(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_storage_meta ("
        "key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_documents ("
        "store_name TEXT NOT NULL, scope_key TEXT NOT NULL, "
        "version INTEGER NOT NULL, updated_at REAL NOT NULL, body TEXT NOT NULL, "
        "PRIMARY KEY(store_name, scope_key))"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_documents_store_updated "
        "ON work_documents(store_name, updated_at)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_records ("
        "store_name TEXT NOT NULL, scope_key TEXT NOT NULL, record_key TEXT NOT NULL, "
        "state TEXT NOT NULL, priority TEXT NOT NULL, source_kind TEXT NOT NULL, "
        "created_at REAL NOT NULL, updated_at REAL NOT NULL, terminal_at REAL, "
        "body TEXT NOT NULL, "
        "PRIMARY KEY(store_name, scope_key, record_key))"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_records_state "
        "ON work_records(store_name, scope_key, state, updated_at)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_records_terminal "
        "ON work_records(store_name, terminal_at)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_records_source "
        "ON work_records(store_name, scope_key, source_kind, state)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_archives ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "store_name TEXT NOT NULL, scope_key TEXT NOT NULL, record_key TEXT NOT NULL, "
        "archived_at REAL NOT NULL, terminal_at REAL, reason TEXT NOT NULL, body TEXT NOT NULL)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_archives_lookup "
        "ON work_archives(store_name, scope_key, archived_at DESC)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_work_archives_key "
        "ON work_archives(store_name, scope_key, record_key)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_import_audit ("
        "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
        "store_name TEXT NOT NULL, scope_key TEXT NOT NULL, source_name TEXT NOT NULL, "
        "sha256 TEXT NOT NULL, record_count INTEGER NOT NULL, status TEXT NOT NULL, "
        "imported_at REAL NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS work_storage_policy ("
        "id INTEGER PRIMARY KEY CHECK(id=1), updated_at REAL NOT NULL, body TEXT NOT NULL)"
    )
    db.execute(
        "INSERT OR IGNORE INTO work_storage_meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )


def _table_exists(db: sqlite3.Connection, name: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
        is not None
    )


@contextmanager
def transaction(db_path: Path | str, *, write: bool = False):
    """Open a WAL-mode SQLite transaction; reads never create missing DB files."""
    path = Path(db_path).resolve()
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    try:
        target = str(path) if write else path.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(target, uri=not write, timeout=5.0, isolation_level=None)) as db:
            db.execute("PRAGMA busy_timeout=5000")
            if write:
                page_count = db.execute("PRAGMA page_count").fetchone()[0]
                if page_count == 0:
                    db.execute("PRAGMA auto_vacuum=INCREMENTAL")
                mode = str(db.execute("PRAGMA journal_mode").fetchone()[0]).lower()
                if mode != "wal":
                    after = str(db.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
                    if after != "wal":
                        raise WorkParallelStateUnavailable("SQLite WAL unavailable for Work state")
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                if write:
                    _ensure_schema(db)
                yield db
                db.commit()
            except BaseException:
                if db.in_transaction:
                    db.rollback()
                raise
    except sqlite3.OperationalError as exc:
        if _is_busy_error(exc):
            raise WorkParallelConflict("Work ledger busy; reread and retry") from exc
        raise WorkParallelStateUnavailable(f"Work SQLite store unavailable: {exc}") from exc
    except sqlite3.DatabaseError as exc:
        raise WorkParallelStateUnavailable(f"Work SQLite store unreadable: {exc}") from exc


def is_sqlite_authoritative(db_path: Path | str, store_name: str | None = None) -> bool:
    """True when ``db_path`` owns Work/Side state (globally or for ``store_name``)."""
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_storage_meta"):
            return False
        if store_name:
            row = db.execute(
                "SELECT value FROM work_storage_meta WHERE key=?",
                (f"store_sqlite:{store_name}",),
            ).fetchone()
            if row is not None and row[0] == "1":
                return True
        row = db.execute(
            "SELECT value FROM work_storage_meta WHERE key='sqlite_authoritative'"
        ).fetchone()
        return row is not None and row[0] == "1"


def _set_authority(db: sqlite3.Connection, store_name: str) -> None:
    db.execute(
        "INSERT INTO work_storage_meta(key, value) VALUES(?, '1') "
        "ON CONFLICT(key) DO UPDATE SET value='1'",
        (f"store_sqlite:{store_name}",),
    )


def _mark_authority(db_path: Path | str, store_name: str) -> None:
    with transaction(db_path, write=True) as db:
        _set_authority(db, store_name)


def mark_sqlite_authoritative(db_path: Path | str, store_name: str | None = None) -> None:
    with transaction(db_path, write=True) as db:
        if store_name:
            db.execute(
                "INSERT INTO work_storage_meta(key, value) VALUES(?, '1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'",
                (f"store_sqlite:{store_name}",),
            )
        else:
            db.execute(
                "INSERT INTO work_storage_meta(key, value) VALUES('sqlite_authoritative', '1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'"
            )


def load_keyed_store(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    items_field: str,
) -> dict[str, Any] | None:
    """Reconstruct a keyed store document from its metadata row + indexed work_records."""
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_documents"):
            return None
        meta_row = db.execute(
            "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchone()
        if meta_row is None:
            return None
        doc = _decode(meta_row[0])
        if not isinstance(doc, dict):
            raise WorkParallelStateUnavailable(f"SQLite metadata invalid for {store_name}")
        items: dict[str, Any] = {}
        if _table_exists(db, "work_records"):
            for key, body in db.execute(
                "SELECT record_key, body FROM work_records WHERE store_name=? AND scope_key=?",
                (store_name, scope_key),
            ).fetchall():
                items[key] = _decode(body)
        doc[items_field] = items
        return doc


def save_keyed_store(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    doc: dict[str, Any],
    items_field: str,
    *,
    extract_meta: Callable[[str, Any], dict[str, Any]],
) -> None:
    """Persist metadata in work_documents and every item as an indexed row in work_records."""
    with transaction(db_path, write=True) as db:
        _write_keyed_rows(db, store_name, scope_key, doc, items_field, extract_meta=extract_meta)


def _write_keyed_rows(db, store_name, scope_key, doc, items_field, *, extract_meta):
    items = doc.get(items_field)
    if not isinstance(items, dict):
        raise WorkParallelStateUnavailable(f"{store_name}.{items_field} must be a dict")
    metadata = {k: v for k, v in doc.items() if k != items_field}
    now = time.time()
    db.execute(
        "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
        "VALUES(?, ?, ?, ?, ?) "
        "ON CONFLICT(store_name, scope_key) DO UPDATE SET "
        "version=excluded.version, updated_at=excluded.updated_at, body=excluded.body",
        (store_name, scope_key, int(doc.get("version", 0)), now, _encode(metadata)),
    )
    existing_keys = {
        r[0]
        for r in db.execute(
            "SELECT record_key FROM work_records WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchall()
    }
    removed = existing_keys - set(items.keys())
    if removed:
        db.executemany(
            "DELETE FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?",
            ((store_name, scope_key, k) for k in removed),
        )
    rows = []
    for k, val in items.items():
        meta = extract_meta(k, val) or {}
        rows.append((
            store_name,
            scope_key,
            str(k),
            str(meta.get("state") or ""),
            str(meta.get("priority") or ""),
            str(meta.get("source_kind") or ""),
            float(meta.get("created_at") if meta.get("created_at") is not None else now),
            float(meta.get("updated_at") if meta.get("updated_at") is not None else now),
            float(meta["terminal_at"]) if meta.get("terminal_at") is not None else None,
            _encode(val),
        ))
    if rows:
        db.executemany(
            "INSERT INTO work_records("
            "store_name, scope_key, record_key, state, priority, source_kind, "
            "created_at, updated_at, terminal_at, body) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(store_name, scope_key, record_key) DO UPDATE SET "
            "state=excluded.state, priority=excluded.priority, source_kind=excluded.source_kind, "
            "created_at=excluded.created_at, updated_at=excluded.updated_at, "
            "terminal_at=excluded.terminal_at, body=excluded.body",
            rows,
        )


def change_keyed_store(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    items_field: str,
    mutate: Callable[[dict[str, Any]], Any],
    *,
    default_factory: Callable[[], dict[str, Any]],
    extract_meta: Callable[[str, Any], dict[str, Any]],
    expected_version: int | None = None,
    validate: Callable[[dict[str, Any]], None] | None = None,
    bump_version: bool = True,
    conflict_message: str = "state changed; reread",
    before_write: Callable[[sqlite3.Connection, dict[str, Any], dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], Any]:
    """Atomic CAS update; optional validated-state hook shares the write transaction.

    ``before_write(db, before, after)`` runs only for changed/new documents,
    after validation and before active rows are written or deleted. A callback
    failure or any later write failure rolls back both its writes and the update.
    """
    now = time.time()
    with transaction(db_path, write=True) as db:
        meta_row = db.execute(
            "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchone()
        if meta_row is None:
            before = default_factory()
        else:
            before = _decode(meta_row[0])
            items = {
                k: _decode(b)
                for k, b in db.execute(
                    "SELECT record_key, body FROM work_records WHERE store_name=? AND scope_key=?",
                    (store_name, scope_key),
                ).fetchall()
            }
            before[items_field] = items
        if expected_version is not None and before.get("version", 0) != expected_version:
            raise WorkParallelConflict(conflict_message)
        after = json.loads(_encode(before), object_pairs_hook=unique_object)
        result = mutate(after)
        if after != before or meta_row is None:
            if after != before and bump_version and isinstance(after.get("version"), int):
                after["version"] = int(after["version"]) + 1
            if validate is not None:
                validate(after)
            items_after = after.get(items_field)
            if not isinstance(items_after, dict):
                raise WorkParallelStateUnavailable(f"{store_name}.{items_field} must be a dict")
            if before_write is not None:
                before_write(db, before, after)
            metadata = {k: v for k, v in after.items() if k != items_field}
            db.execute(
                "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
                "VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(store_name, scope_key) DO UPDATE SET "
                "version=excluded.version, updated_at=excluded.updated_at, body=excluded.body",
                (store_name, scope_key, int(after.get("version", 0)), now, _encode(metadata)),
            )
            before_items = before.get(items_field) if isinstance(before.get(items_field), dict) else {}
            removed = set(before_items.keys()) - set(items_after.keys())
            if removed:
                db.executemany(
                    "DELETE FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?",
                    ((store_name, scope_key, k) for k in removed),
                )
            changed_rows = []
            for k, val in items_after.items():
                if meta_row is not None and k in before_items and before_items[k] == val:
                    continue
                meta = extract_meta(k, val) or {}
                changed_rows.append((
                    store_name,
                    scope_key,
                    str(k),
                    str(meta.get("state") or ""),
                    str(meta.get("priority") or ""),
                    str(meta.get("source_kind") or ""),
                    float(meta.get("created_at") if meta.get("created_at") is not None else now),
                    float(meta.get("updated_at") if meta.get("updated_at") is not None else now),
                    float(meta["terminal_at"]) if meta.get("terminal_at") is not None else None,
                    _encode(val),
                ))
            if changed_rows:
                db.executemany(
                    "INSERT INTO work_records("
                    "store_name, scope_key, record_key, state, priority, source_kind, "
                    "created_at, updated_at, terminal_at, body) VALUES(?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(store_name, scope_key, record_key) DO UPDATE SET "
                    "state=excluded.state, priority=excluded.priority, source_kind=excluded.source_kind, "
                    "created_at=excluded.created_at, updated_at=excluded.updated_at, "
                    "terminal_at=excluded.terminal_at, body=excluded.body",
                    changed_rows,
                )
        return after, result


def validate_policy_patch(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise WorkParallelError("storage policy patch must be an object")
    unknown = set(patch) - set(DEFAULT_STORAGE_POLICY)
    if unknown:
        raise WorkParallelError(f"unsupported storage policy key(s): {', '.join(sorted(unknown))}")
    cleaned: dict[str, Any] = {}
    int_bounds = {
        "completed_max_age_days": (1, 3650),
        "completed_max_count_per_store": (50, 200_000),
        "archive_max_age_days": (1, 3650),
        "archive_max_count": (100, 500_000),
        "backup_keep_count": (1, 100),
        "backup_max_age_days": (1, 3650),
        "wal_checkpoint_threshold_bytes": (1024 * 1024, 512 * 1024 * 1024),
    }
    for key, value in patch.items():
        if key == "auto_maintenance_enabled":
            if type(value) is not bool:
                raise WorkParallelError("auto_maintenance_enabled must be boolean")
            cleaned[key] = value
            continue
        low, high = int_bounds[key]
        if type(value) is not int or not (low <= value <= high):
            raise WorkParallelError(f"{key} must be an integer between {low} and {high}")
        cleaned[key] = value
    return cleaned


def read_policy(db_path: Path | str) -> dict[str, Any]:
    base = dict(DEFAULT_STORAGE_POLICY)
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_storage_policy"):
            return base
        row = db.execute("SELECT body FROM work_storage_policy WHERE id=1").fetchone()
        if row is None:
            return base
        stored = _decode(row[0])
        if isinstance(stored, dict):
            base.update({k: v for k, v in stored.items() if k in DEFAULT_STORAGE_POLICY})
    return base


def write_policy(db_path: Path | str, patch: dict[str, Any]) -> dict[str, Any]:
    cleaned = validate_policy_patch(patch)
    with transaction(db_path, write=True) as db:
        current = dict(DEFAULT_STORAGE_POLICY)
        row = db.execute("SELECT body FROM work_storage_policy WHERE id=1").fetchone()
        if row is not None:
            stored = _decode(row[0])
            if isinstance(stored, dict):
                current.update({k: v for k, v in stored.items() if k in DEFAULT_STORAGE_POLICY})
        current.update(cleaned)
        db.execute(
            "INSERT INTO work_storage_policy(id, updated_at, body) VALUES(1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, body=excluded.body",
            (time.time(), _encode(current)),
        )
        return current


def has_document(db_path: Path | str, store_name: str, scope_key: str = "") -> bool:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_documents"):
            return False
        row = db.execute(
            "SELECT 1 FROM work_documents WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchone()
        return row is not None


def read_document(db_path: Path | str, store_name: str, scope_key: str = "") -> dict[str, Any] | None:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_documents"):
            return None
        row = db.execute(
            "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchone()
        if row is None:
            return None
        try:
            data = _decode(row[0])
        except (ValueError, TypeError) as exc:
            raise WorkParallelStateUnavailable(f"SQLite document corrupt for {store_name}") from exc
        if not isinstance(data, dict):
            raise WorkParallelStateUnavailable(f"SQLite document invalid for {store_name}")
        return data


def list_document_scopes(db_path: Path | str, store_name: str) -> list[str]:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_documents"):
            return []
        return [
            row[0]
            for row in db.execute(
                "SELECT scope_key FROM work_documents WHERE store_name=? ORDER BY scope_key",
                (store_name,),
            ).fetchall()
        ]


def save_document(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    body: dict[str, Any],
    *,
    version: int = 0,
    updated_at: float | None = None,
) -> None:
    stamp = time.time() if updated_at is None else float(updated_at)
    with transaction(db_path, write=True) as db:
        db.execute(
            "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
            "VALUES(?, ?, ?, ?, ?) "
            "ON CONFLICT(store_name, scope_key) DO UPDATE SET "
            "version=excluded.version, updated_at=excluded.updated_at, body=excluded.body",
            (store_name, scope_key, int(version), stamp, _encode(body)),
        )


def change_document(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    mutate: Callable[[dict[str, Any]], Any],
    *,
    default_factory: Callable[[], dict[str, Any]],
    expected_version: int | None = None,
    validate: Callable[[dict[str, Any]], None] | None = None,
    bump_version: bool = True,
    conflict_message: str = "state changed; reread",
) -> tuple[dict[str, Any], Any]:
    with transaction(db_path, write=True) as db:
        row = db.execute(
            "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
            (store_name, scope_key),
        ).fetchone()
        before = _decode(row[0]) if row is not None else default_factory()
        if expected_version is not None and before.get("version", 0) != expected_version:
            raise WorkParallelConflict(conflict_message)
        after = json.loads(_encode(before), object_pairs_hook=unique_object)
        result = mutate(after)
        if after != before or row is None:
            if after != before and bump_version and isinstance(after.get("version"), int):
                after["version"] = int(after["version"]) + 1
            if validate is not None:
                validate(after)
            db.execute(
                "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
                "VALUES(?, ?, ?, ?, ?) "
                "ON CONFLICT(store_name, scope_key) DO UPDATE SET "
                "version=excluded.version, updated_at=excluded.updated_at, body=excluded.body",
                (store_name, scope_key, int(after.get("version", 0)), time.time(), _encode(after)),
            )
        return after, result


def put_record(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    record_key: str,
    body: dict[str, Any],
    *,
    state: str = "",
    priority: str = "",
    source_kind: str = "",
    created_at: float | None = None,
    updated_at: float | None = None,
    terminal_at: float | None = None,
) -> None:
    now = time.time()
    c_at = now if created_at is None else float(created_at)
    u_at = now if updated_at is None else float(updated_at)
    with transaction(db_path, write=True) as db:
        db.execute(
            "INSERT INTO work_records("
            "store_name, scope_key, record_key, state, priority, source_kind, "
            "created_at, updated_at, terminal_at, body) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(store_name, scope_key, record_key) DO UPDATE SET "
            "state=excluded.state, priority=excluded.priority, source_kind=excluded.source_kind, "
            "created_at=excluded.created_at, updated_at=excluded.updated_at, "
            "terminal_at=excluded.terminal_at, body=excluded.body",
            (store_name, scope_key, record_key, state, priority, source_kind, c_at, u_at, terminal_at, _encode(body)),
        )


def get_record(db_path: Path | str, store_name: str, scope_key: str, record_key: str) -> dict[str, Any] | None:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_records"):
            return None
        row = db.execute(
            "SELECT body FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?",
            (store_name, scope_key, record_key),
        ).fetchone()
        return _decode(row[0]) if row is not None else None


def delete_record(db_path: Path | str, store_name: str, scope_key: str, record_key: str) -> bool:
    with transaction(db_path, write=True) as db:
        cur = db.execute(
            "DELETE FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?",
            (store_name, scope_key, record_key),
        )
        return cur.rowcount > 0


def list_records(
    db_path: Path | str,
    store_name: str,
    scope_key: str | None = None,
    *,
    state: str | None = None,
    source_kind: str | None = None,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_records"):
            return []
        clauses = ["store_name=?"]
        args: list[Any] = [store_name]
        if scope_key is not None:
            clauses.append("scope_key=?")
            args.append(scope_key)
        if state is not None:
            clauses.append("state=?")
            args.append(state)
        if source_kind is not None:
            clauses.append("source_kind=?")
            args.append(source_kind)
        args.append(max(1, int(limit)))
        rows = db.execute(
            "SELECT scope_key, record_key, state, priority, source_kind, created_at, updated_at, terminal_at, body "
            "FROM work_records WHERE " + " AND ".join(clauses) + " ORDER BY created_at ASC, record_key ASC LIMIT ?",
            args,
        ).fetchall()
        return [
            {
                "scope_key": r[0],
                "record_key": r[1],
                "state": r[2],
                "priority": r[3],
                "source_kind": r[4],
                "created_at": r[5],
                "updated_at": r[6],
                "terminal_at": r[7],
                "body": _decode(r[8]),
            }
            for r in rows
        ]


def archive_record(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    record_key: str,
    body: Any,
    *,
    terminal_at: float | None = None,
    reason: str = "retention",
) -> int:
    with transaction(db_path, write=True) as db:
        cur = db.execute(
            "INSERT INTO work_archives(store_name, scope_key, record_key, archived_at, terminal_at, reason, body) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (store_name, scope_key, record_key, time.time(), terminal_at, reason, _encode(body)),
        )
        return int(cur.lastrowid)


def list_archives(
    db_path: Path | str,
    *,
    scope_key: str | None = None,
    store_name: str | None = None,
    query: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_archives"):
            return []
        clauses = ["1=1"]
        args: list[Any] = []
        if scope_key is not None:
            clauses.append("scope_key=?")
            args.append(scope_key)
        if store_name is not None:
            clauses.append("store_name=?")
            args.append(store_name)
        if query:
            clauses.append("(record_key LIKE ? OR body LIKE ?)")
            needle = f"%{query}%"
            args.extend([needle, needle])
        args.append(max(1, min(500, int(limit))))
        rows = db.execute(
            "SELECT id, store_name, scope_key, record_key, archived_at, terminal_at, reason, body "
            "FROM work_archives WHERE " + " AND ".join(clauses) + " ORDER BY archived_at DESC, id DESC LIMIT ?",
            args,
        ).fetchall()
        return [
            {
                "archive_id": r[0],
                "store_name": r[1],
                "scope_key": r[2],
                "record_key": r[3],
                "archived_at": r[4],
                "terminal_at": r[5],
                "reason": r[6],
                "body": _decode(r[7]),
            }
            for r in rows
        ]


def list_archive_summaries(
    db_path: Path | str,
    *,
    scope_key: str | None = None,
    store_name: str | None = None,
    query: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Bounded archive metadata listing; never searches or returns raw bodies."""
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_archives"):
            return []
        clauses = ["1=1"]
        args: list[Any] = []
        if scope_key is not None:
            clauses.append("scope_key=?")
            args.append(scope_key)
        if store_name is not None:
            clauses.append("store_name=?")
            args.append(store_name)
        if query:
            clauses.append("(record_key LIKE ? OR reason LIKE ? OR store_name LIKE ?)")
            needle = f"%{query}%"
            args.extend([needle, needle, needle])
        args.append(max(1, min(100, int(limit))))
        rows = db.execute(
            "SELECT id, store_name, scope_key, record_key, archived_at, terminal_at, reason, "
            "LENGTH(CAST(body AS BLOB)) "
            "FROM work_archives WHERE " + " AND ".join(clauses) + " ORDER BY archived_at DESC, id DESC LIMIT ?",
            args,
        ).fetchall()
        return [
            {
                "archive_id": int(r[0]),
                "store_name": r[1],
                "scope_key": r[2],
                "record_key": r[3],
                "archived_at": r[4],
                "terminal_at": r[5],
                "reason": r[6],
                "body_bytes": int(r[7] or 0),
            }
            for r in rows
        ]


def get_archive(db_path: Path | str, archive_id: int) -> dict[str, Any] | None:
    with transaction(db_path, write=False) as db:
        if db is None or not _table_exists(db, "work_archives"):
            return None
        row = db.execute(
            "SELECT id, store_name, scope_key, record_key, archived_at, terminal_at, reason, body "
            "FROM work_archives WHERE id=?",
            (int(archive_id),),
        ).fetchone()
        if row is None:
            return None
        return {
            "archive_id": row[0],
            "store_name": row[1],
            "scope_key": row[2],
            "record_key": row[3],
            "archived_at": row[4],
            "terminal_at": row[5],
            "reason": row[6],
            "body": _decode(row[7]),
        }


def purge_archives(
    db_path: Path | str,
    *,
    now: float | None = None,
    max_age_days: int = 90,
    max_count: int = 5000,
    dry_run: bool = False,
    protected_keys: set[tuple[str, str, str]] | None = None,
    dependency_scan: Callable[[sqlite3.Connection], set[tuple[str, str, str]]] | None = None,
) -> dict[str, Any]:
    if not dry_run and dependency_scan is None:
        raise WorkParallelError('retention dependency scan inside write transaction required before archive purge')
    stamp = time.time() if now is None else float(now)
    cutoff = stamp - max(1, int(max_age_days)) * 86400
    keep = max(0, int(max_count))
    removed_work_archives = 0
    removed_leases_archive = 0
    removed_legacy_import = 0
    with transaction(db_path, write=not dry_run) as db:
        if db is None:
            return {"work_archives": 0, "leases_archive": 0, "legacy_import": 0, "total": 0}
        protected_keys = set(protected_keys or ())
        if dependency_scan is not None:
            protected_keys.update(dependency_scan(db))
        if _table_exists(db, "work_archives"):
            ids_age = {
                r[0]
                for r in db.execute(
                    "SELECT id FROM work_archives WHERE archived_at < ?", (cutoff,)
                ).fetchall()
            }
            ids_over = {
                r[0]
                for r in db.execute(
                    "SELECT id FROM work_archives ORDER BY archived_at DESC, id DESC LIMIT -1 OFFSET ?",
                    (keep,),
                ).fetchall()
            }
            candidates = ids_age | ids_over
            identity_rows = db.execute('SELECT id,store_name,scope_key,record_key FROM work_archives').fetchall()
            targets = sorted(row[0] for row in identity_rows if row[0] in candidates
                             and (row[1], row[2], row[3]) not in (protected_keys or set()))
            removed_work_archives = len(targets)
            if targets and not dry_run:
                db.executemany("DELETE FROM work_archives WHERE id=?", ((i,) for i in targets))
        if _table_exists(db, "leases_archive"):
            ids_age = {
                r[0]
                for r in db.execute(
                    "SELECT id FROM leases_archive WHERE archived_at < ?", (cutoff,)
                ).fetchall()
            }
            ids_over = {
                r[0]
                for r in db.execute(
                    "SELECT id FROM leases_archive ORDER BY archived_at DESC, id DESC LIMIT -1 OFFSET ?",
                    (keep,),
                ).fetchall()
            }
            candidates = ids_age | ids_over
            identity_rows = db.execute('SELECT id,scope FROM leases_archive').fetchall()
            targets = sorted(row[0] for row in identity_rows if row[0] in candidates
                             and ('leases', row[1], row[0]) not in (protected_keys or set()))
            removed_leases_archive = len(targets)
            if targets and not dry_run:
                db.executemany("DELETE FROM leases_archive WHERE id=?", ((i,) for i in targets))
        if _table_exists(db, "legacy_import"):
            # Keep the most recent baseline row so legacy reconciliation stays safe;
            # drop older superseded multi-MB snapshots past the age threshold.
            seqs = [
                r[0]
                for r in db.execute(
                    "SELECT seq FROM legacy_import ORDER BY seq DESC LIMIT -1 OFFSET 1"
                ).fetchall()
            ]
            old_seqs = [
                r[0]
                for r in db.execute(
                    "SELECT seq FROM legacy_import WHERE observed_at < ?", (cutoff,)
                ).fetchall()
            ]
            targets = sorted(set(seqs) & set(old_seqs))
            removed_legacy_import = len(targets)
            if targets and not dry_run:
                db.executemany("DELETE FROM legacy_import WHERE seq=?", ((s,) for s in targets))
    return {
        "work_archives": removed_work_archives,
        "leases_archive": removed_leases_archive,
        "legacy_import": removed_legacy_import,
        "total": removed_work_archives + removed_leases_archive + removed_legacy_import,
    }


def migrate_json_document(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    json_path: Path | str,
    loader: Callable[[], dict[str, Any]],
    *,
    remove_source: bool = False,
    writers_quiesced: bool = False,
    authority_key: str | None = None,
) -> dict[str, Any]:
    """Import only after the migration coordinator proves legacy writers quiescent.

    With ``authority_key`` the authority marker commits in the same SQLite
    transaction as the import, while the legacy file lock is still held, so no
    writer of this process can commit a JSON change between import and cutover.
    """
    if not writers_quiesced:
        raise WorkParallelError('migration_blocked: legacy writer quiescence must be verified')
    src = Path(json_path)
    with exclusive_file_lock(src):
        if authority_key and is_sqlite_authoritative(db_path, authority_key):
            return {"status": "already", "store_name": store_name, "scope_key": scope_key}
        try:
            original = src.lstat()
        except FileNotFoundError:
            status = "already" if has_document(db_path, store_name, scope_key) else "absent"
            if authority_key:
                _mark_authority(db_path, authority_key)
            return {"status": status, "store_name": store_name, "scope_key": scope_key}
        if not stat.S_ISREG(original.st_mode) or (
            getattr(original, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise WorkParallelStateUnavailable(f"legacy {store_name} source must be a regular file")
        raw_bytes = src.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        data = loader()
        if not isinstance(data, dict):
            raise WorkParallelStateUnavailable(f"legacy {store_name} loader returned non-dict")
        with transaction(db_path, write=True) as db:
            existing = db.execute(
                "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
                (store_name, scope_key),
            ).fetchone()
            if existing is not None:
                if _decode(existing[0]) != data:
                    raise WorkParallelConflict('migration_blocked: existing SQLite state differs from legacy source; both retained')
                status = "already"
            else:
                db.execute(
                    "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
                    "VALUES(?, ?, ?, ?, ?)",
                    (store_name, scope_key, int(data.get("version", 0)), time.time(), _encode(data)),
                )
                status = "migrated"
            db.execute(
                "INSERT INTO work_import_audit(store_name, scope_key, source_name, sha256, record_count, status, imported_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (store_name, scope_key, src.name, sha, 1, status, time.time()),
            )
            if src.read_bytes() != raw_bytes:
                raise WorkParallelConflict(f"legacy {store_name} changed during migration; retry")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise WorkParallelStateUnavailable("SQLite import verification failed; legacy file retained")
            if authority_key:
                _set_authority(db, authority_key)
        check = integrity_check(db_path)
        if not check["ok"]:
            raise WorkParallelStateUnavailable(f"SQLite verification failed after importing {store_name}; legacy file retained")
        if remove_source:
            try:
                observed = src.lstat()
            except FileNotFoundError:
                return {"status": status, "store_name": store_name, "scope_key": scope_key, "sha256": sha}
            fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(original, k) != getattr(observed, k) for k in fields):
                raise WorkParallelConflict(f"legacy {store_name} changed during migration; retry")
            src.unlink()
        return {"status": status, "store_name": store_name, "scope_key": scope_key, "sha256": sha}


def migrate_json_keyed_store(
    db_path: Path | str,
    store_name: str,
    scope_key: str,
    items_field: str,
    json_path: Path | str,
    loader: Callable[[], dict[str, Any]],
    *,
    extract_meta: Callable[[str, Any], dict[str, Any]],
    remove_source: bool = False,
    writers_quiesced: bool = False,
    authority_key: str | None = None,
) -> dict[str, Any]:
    """Import a keyed JSON store only after legacy writers are proven quiescent."""
    if not writers_quiesced:
        raise WorkParallelError('migration_blocked: legacy writer quiescence must be verified')
    src = Path(json_path)
    with exclusive_file_lock(src):
        if authority_key and is_sqlite_authoritative(db_path, authority_key):
            return {"status": "already", "store_name": store_name, "scope_key": scope_key}
        try:
            original = src.lstat()
        except FileNotFoundError:
            status = "already" if has_document(db_path, store_name, scope_key) else "absent"
            if authority_key:
                _mark_authority(db_path, authority_key)
            return {"status": status, "store_name": store_name, "scope_key": scope_key}
        if not stat.S_ISREG(original.st_mode) or (
            getattr(original, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise WorkParallelStateUnavailable(f"legacy {store_name} source must be a regular file")
        raw_bytes = src.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        data = loader()
        if not isinstance(data, dict) or not isinstance(data.get(items_field), dict):
            raise WorkParallelStateUnavailable(f"legacy {store_name} loader returned invalid structure")
        count = len(data[items_field])
        with transaction(db_path, write=True) as db:
            meta = db.execute(
                "SELECT body FROM work_documents WHERE store_name=? AND scope_key=?",
                (store_name, scope_key)).fetchone()
            if meta is not None:
                existing = _decode(meta[0])
                existing[items_field] = {
                    key: _decode(body) for key, body in db.execute(
                        "SELECT record_key,body FROM work_records WHERE store_name=? AND scope_key=?",
                        (store_name, scope_key))}
                if existing != data:
                    raise WorkParallelConflict('migration_blocked: existing SQLite state differs from legacy source; both retained')
                status = "already"
            else:
                _write_keyed_rows(db, store_name, scope_key, data, items_field, extract_meta=extract_meta)
                status = "migrated"
            db.execute(
                "INSERT INTO work_import_audit(store_name, scope_key, source_name, sha256, record_count, status, imported_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?)",
                (store_name, scope_key, src.name, sha, count, status, time.time()),
            )
            if src.read_bytes() != raw_bytes:
                raise WorkParallelConflict(f"legacy {store_name} changed during migration; retry")
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise WorkParallelStateUnavailable("SQLite import verification failed; legacy file retained")
            if authority_key:
                _set_authority(db, authority_key)
        check = integrity_check(db_path)
        if not check["ok"]:
            raise WorkParallelStateUnavailable(f"SQLite verification failed after importing {store_name}; legacy file retained")
        if remove_source:
            try:
                observed = src.lstat()
            except FileNotFoundError:
                return {"status": status, "store_name": store_name, "scope_key": scope_key, "sha256": sha, "records": count}
            fields = ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(original, k) != getattr(observed, k) for k in fields):
                raise WorkParallelConflict(f"legacy {store_name} changed during migration; retry")
            src.unlink()
        return {"status": status, "store_name": store_name, "scope_key": scope_key, "sha256": sha, "records": count}


def integrity_check(db_path: Path | str) -> dict[str, Any]:
    path = Path(db_path).resolve()
    if not path.is_file():
        return {"path": str(path), "exists": False, "ok": True, "messages": ["absent"]}
    with transaction(path, write=False) as db:
        rows = [r[0] for r in db.execute("PRAGMA quick_check").fetchall()]
        ok = rows == ["ok"]
        return {"path": str(path), "exists": True, "ok": ok, "messages": rows[:10]}


def checkpoint(db_path: Path | str, *, mode: str = "TRUNCATE") -> dict[str, Any]:
    path = Path(db_path).resolve()
    chosen = str(mode or "TRUNCATE").upper()
    if chosen not in CHECKPOINT_MODES:
        raise WorkParallelError(f"checkpoint mode must be one of {', '.join(sorted(CHECKPOINT_MODES))}")
    wal = Path(str(path) + "-wal")
    before_wal = _file_size(wal)
    if not path.is_file():
        return {"path": str(path), "exists": False, "mode": chosen, "wal_bytes_before": 0, "wal_bytes_after": 0}
    try:
        with closing(sqlite3.connect(str(path), timeout=5.0, isolation_level=None)) as db:
            db.execute("PRAGMA busy_timeout=5000")
            busy, log_frames, checkpointed = db.execute(f"PRAGMA wal_checkpoint({chosen})").fetchone()
    except sqlite3.OperationalError as exc:
        if _is_busy_error(exc):
            raise WorkParallelConflict("Work ledger busy; reread and retry") from exc
        raise WorkParallelStateUnavailable(f"WAL checkpoint failed: {exc}") from exc
    return {
        "path": str(path),
        "exists": True,
        "mode": chosen,
        "busy": int(busy),
        "log_frames": int(log_frames),
        "checkpointed_frames": int(checkpointed),
        "wal_bytes_before": before_wal,
        "wal_bytes_after": _file_size(wal),
    }


def reclaim(db_path: Path | str, *, full_vacuum: bool = False, pages: int = 256) -> dict[str, Any]:
    path = Path(db_path).resolve()
    wal = Path(str(path) + "-wal")
    if not path.is_file():
        return {
            "path": str(path),
            "exists": False,
            "full_vacuum": full_vacuum,
            "db_bytes_before": 0,
            "db_bytes_after": 0,
            "wal_bytes_before": 0,
            "wal_bytes_after": 0,
            "freelist_bytes_before": 0,
            "freelist_bytes_after": 0,
        }
    before = stats(path)
    try:
        with closing(sqlite3.connect(str(path), timeout=5.0, isolation_level=None)) as db:
            db.execute("PRAGMA busy_timeout=5000")
            auto_vac = int(db.execute("PRAGMA auto_vacuum").fetchone()[0])
            if full_vacuum:
                if auto_vac != 2:
                    db.execute("PRAGMA auto_vacuum=INCREMENTAL")
                db.execute("VACUUM")
            elif auto_vac == 2:
                # Measured on Python 3.11/SQLite 3.42: Connection.execute steps
                # this pragma once and frees a single page; executescript runs
                # it to completion (up to ``pages`` free pages per call).
                db.executescript(f"PRAGMA incremental_vacuum({max(1, int(pages))});")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError as exc:
        if _is_busy_error(exc):
            raise WorkParallelConflict("Work ledger busy; reread and retry") from exc
        raise WorkParallelStateUnavailable(f"SQLite reclaim failed: {exc}") from exc
    after = stats(path)
    return {
        "path": str(path),
        "exists": True,
        "full_vacuum": full_vacuum,
        "full_vacuum_required": after["auto_vacuum"] != 2 and after["freelist_bytes"] > 0,
        "db_bytes_before": before["db_bytes"],
        "db_bytes_after": after["db_bytes"],
        "wal_bytes_before": before["wal_bytes"],
        "wal_bytes_after": after["wal_bytes"],
        "freelist_bytes_before": before["freelist_bytes"],
        "freelist_bytes_after": after["freelist_bytes"],
        "reclaimed_bytes": max(0, (before["db_bytes"] + before["wal_bytes"]) - (after["db_bytes"] + after["wal_bytes"])),
        "wal_exists": wal.exists(),
    }


def stats(db_path: Path | str) -> dict[str, Any]:
    path = Path(db_path).resolve()
    wal = Path(str(path) + "-wal")
    shm = Path(str(path) + "-shm")
    if not path.is_file():
        return {
            "path": str(path),
            "exists": False,
            "db_bytes": 0,
            "wal_bytes": 0,
            "shm_bytes": 0,
            "page_count": 0,
            "page_size": 0,
            "freelist_count": 0,
            "freelist_bytes": 0,
            "auto_vacuum": 0,
            "journal_mode": "absent",
            "stores": {},
            "archives": {"count": 0, "bytes": 0},
        }
    with transaction(path, write=False) as db:
        page_count = int(db.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        freelist_count = int(db.execute("PRAGMA freelist_count").fetchone()[0])
        auto_vacuum = int(db.execute("PRAGMA auto_vacuum").fetchone()[0])
        journal_mode = str(db.execute("PRAGMA journal_mode").fetchone()[0])
        stores: dict[str, dict[str, int]] = {}
        if _table_exists(db, "leases"):
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM leases").fetchone()
            stores["leases"] = {"rows": int(row[0]), "body_bytes": int(row[1])}
        if _table_exists(db, "work_documents"):
            for name, cnt, sz in db.execute(
                "SELECT store_name, COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM work_documents GROUP BY store_name"
            ).fetchall():
                stores[name] = {"rows": int(cnt), "body_bytes": int(sz)}
        if _table_exists(db, "work_records"):
            for name, cnt, sz in db.execute(
                "SELECT store_name, COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM work_records GROUP BY store_name"
            ).fetchall():
                prev = stores.get(name, {"rows": 0, "body_bytes": 0})
                stores[name] = {"rows": prev["rows"] + int(cnt), "body_bytes": prev["body_bytes"] + int(sz)}
        archive_count = 0
        archive_bytes = 0
        if _table_exists(db, "work_archives"):
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM work_archives").fetchone()
            archive_count += int(row[0])
            archive_bytes += int(row[1])
        if _table_exists(db, "leases_archive"):
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM leases_archive").fetchone()
            archive_count += int(row[0])
            archive_bytes += int(row[1])
        if _table_exists(db, "side_receipts"):
            for area, cnt, sz in db.execute(
                "SELECT area, COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM side_receipts GROUP BY area"
            ).fetchall():
                stores["side_" + area] = {"rows": int(cnt), "body_bytes": int(sz)}
        if _table_exists(db, "side_auxiliary"):
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) FROM side_auxiliary").fetchone()
            stores["side_auxiliary"] = {"rows": int(row[0]), "body_bytes": int(row[1])}
        audit_rows = 0
        if _table_exists(db, "work_import_audit"):
            audit_rows = int(db.execute("SELECT COUNT(*) FROM work_import_audit").fetchone()[0])
        legacy_import_bytes = 0
        legacy_import_rows = 0
        if _table_exists(db, "legacy_import"):
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(CAST(source AS BLOB))), 0) FROM legacy_import").fetchone()
            legacy_import_rows = int(row[0])
            legacy_import_bytes = int(row[1])
        return {
            "path": str(path),
            "exists": True,
            "db_bytes": _file_size(path),
            "wal_bytes": _file_size(wal),
            "shm_bytes": _file_size(shm),
            "page_count": page_count,
            "page_size": page_size,
            "freelist_count": freelist_count,
            "freelist_bytes": freelist_count * page_size,
            "auto_vacuum": auto_vacuum,
            "journal_mode": journal_mode,
            "stores": stores,
            "archives": {"count": archive_count, "bytes": archive_bytes},
            "legacy_import": {"rows": legacy_import_rows, "bytes": legacy_import_bytes},
            "import_audit": {"rows": audit_rows},
        }


BACKUP_PREFIX = "work-sqlite-"


def _owned_backup_dir(base: Path, entry: Path) -> bool:
    try:
        return (entry.name.startswith(BACKUP_PREFIX) and entry.is_dir() and not entry.is_symlink()
                and entry.resolve().parent == base)
    except OSError:
        return False


def backup_databases(
    db_paths: list[Path],
    backup_root: Path | str,
    *,
    keep: int = 10,
    max_age_days: int = 30,
    now: float | None = None,
) -> dict[str, Any]:
    """Create one consistent SQLite backup snapshot (WAL included) and enforce retention."""
    base = Path(backup_root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    stamp = time.time() if now is None else float(now)
    name = BACKUP_PREFIX + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(stamp)) + "-" + uuid.uuid4().hex[:8]
    staging = base / ("." + name + ".tmp")
    folder = base / name
    staging.mkdir(parents=False, exist_ok=False)
    files: list[dict[str, Any]] = []
    try:
        used = set()
        for raw_path in db_paths:
            src = Path(raw_path).resolve()
            if not src.is_file():
                continue
            if src.name in used:
                raise WorkParallelError("backup source names must be unique")
            used.add(src.name)
            dst = staging / src.name
            try:
                with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True, timeout=30.0)) as source:
                    with closing(sqlite3.connect(str(dst))) as target:
                        source.backup(target)
                        rows = target.execute("PRAGMA quick_check").fetchall()
                        if rows != [("ok",)]:
                            raise WorkParallelStateUnavailable("SQLite backup integrity check failed")
            except sqlite3.OperationalError as exc:
                if _is_busy_error(exc):
                    raise WorkParallelConflict("Work ledger busy; reread and retry") from exc
                raise WorkParallelStateUnavailable("SQLite backup failed") from exc
            sha = hashlib.sha256(dst.read_bytes()).hexdigest()
            files.append({"name": dst.name, "source": str(src), "bytes": dst.stat().st_size, "sha256": sha})
        manifest = {"schema": 1, "created_at": stamp, "files": files}
        temporary = staging / "manifest.json.tmp"
        temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, staging / "manifest.json")
        os.replace(staging, folder)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    pruned = prune_backups(base, keep=keep, max_age_days=max_age_days, now=stamp)
    return {"backup_dir": str(folder), "files": files, "pruned": pruned}


def list_backups(backup_root: Path | str) -> list[dict[str, Any]]:
    base = Path(backup_root).resolve()
    if not base.is_dir():
        return []
    rows = []
    for entry in sorted(base.iterdir(), key=lambda p: p.name, reverse=True):
        if not _owned_backup_dir(base, entry):
            continue
        manifest_path = entry / "manifest.json"
        if not manifest_path.is_file() or manifest_path.is_symlink():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            created_at = float(manifest["created_at"])
            listed = manifest["files"]
            if manifest.get("schema") != 1 or not isinstance(listed, list):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        total = sum(p.stat().st_size for p in entry.iterdir() if p.is_file() and not p.is_symlink())
        file_names = sorted(row.get("name") for row in listed if isinstance(row, dict) and isinstance(row.get("name"), str))
        rows.append({"name": entry.name, "path": str(entry), "created_at": created_at, "bytes": total, "files": file_names})
    return rows


def prune_backups(
    backup_root: Path | str,
    *,
    keep: int = 10,
    max_age_days: int = 30,
    now: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    base = Path(backup_root).resolve()
    if not base.is_dir():
        return {"removed": 0, "kept": 0, "reclaimed_bytes": 0}
    stamp = time.time() if now is None else float(now)
    cutoff = stamp - max(1, int(max_age_days)) * 86400
    entries = sorted(list_backups(base), key=lambda row: (row["created_at"], row["name"]), reverse=True)
    keep_n = max(1, int(keep))
    removed = 0
    reclaimed = 0
    for idx, row in enumerate(entries):
        if idx >= keep_n or (row["created_at"] < cutoff and idx >= 1):
            removed += 1
            reclaimed += row["bytes"]
            if not dry_run:
                entry = Path(row["path"])
                if _owned_backup_dir(base, entry):
                    shutil.rmtree(entry)
    return {"removed": removed, "kept": max(0, len(entries) - removed), "reclaimed_bytes": reclaimed}
