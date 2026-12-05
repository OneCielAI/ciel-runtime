"""Small workspace Work documents in work-state.db, with legacy JSON compatibility.

Each document has a fixed store name and scope. Before the store is migrated,
callers keep their original JSON file behavior; after migration, SQLite is the
only authority and the JSON file is preserved as untouched import evidence.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from .work_parallel_primitives import WorkParallelConflict, WorkParallelStateUnavailable
from .work_plan_tree import WorkPlanError, WorkStateUnavailable
from .work_sqlite_store import (
    _decode,
    _encode,
    _table_exists,
    is_sqlite_authoritative,
    transaction,
)

def workspace_root_for(path: Path | str, anchor: str) -> Path:
    """Find the workspace state dir that owns ``path`` below ``anchor``."""
    path = Path(path).absolute()
    for parent in path.parents:
        if parent.name == anchor:
            return parent.parent
    raise WorkPlanError('Work document path is outside its workspace state folder')


def _db(root: Path | str) -> Path:
    return Path(root).resolve() / 'work-state.db'


def _wrap(exc: Exception) -> Exception:
    if isinstance(exc, WorkParallelConflict):
        return WorkPlanError(str(exc))
    if isinstance(exc, WorkParallelStateUnavailable):
        return WorkStateUnavailable('Work document store unavailable; original preserved')
    return exc


def enabled(root: Path | str, store: str) -> bool:
    try:
        return is_sqlite_authoritative(_db(root), store)
    except (WorkParallelConflict, WorkParallelStateUnavailable) as exc:
        raise _wrap(exc) from exc


def _legacy_read(path: Path) -> Any:
    if path.is_symlink():
        raise WorkStateUnavailable('Work document is a symbolic link; original preserved')
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise WorkStateUnavailable('Work document unreadable; original preserved') from exc


def read(root: Path | str, store: str, scope: str, legacy: Path, *, tolerant: bool = False) -> Any:
    """Read one document. ``tolerant`` keeps a caller's historical corrupt-file default."""
    if enabled(root, store):
        try:
            with transaction(_db(root)) as db:
                if db is None or not _table_exists(db, 'work_documents'):
                    return None
                row = db.execute('SELECT body FROM work_documents WHERE store_name=? AND scope_key=?',
                                 (store, scope)).fetchone()
                return _decode(row[0]) if row else None
        except (WorkParallelConflict, WorkParallelStateUnavailable) as exc:
            raise _wrap(exc) from exc
    try:
        return _legacy_read(legacy)
    except WorkStateUnavailable:
        if tolerant:
            return None
        raise


def write(root: Path | str, store: str, scope: str, legacy: Path, value: Any) -> None:
    encoded = _encode(value)
    if enabled(root, store):
        try:
            with transaction(_db(root), write=True) as db:
                db.execute(
                    'INSERT INTO work_documents(store_name,scope_key,version,updated_at,body) VALUES(?,?,1,?,?) '
                    'ON CONFLICT(store_name,scope_key) DO UPDATE SET version=work_documents.version+1,'
                    'updated_at=excluded.updated_at,body=excluded.body WHERE work_documents.body!=excluded.body',
                    (store, scope, time.time(), encoded))
        except (WorkParallelConflict, WorkParallelStateUnavailable) as exc:
            raise _wrap(exc) from exc
        return
    legacy.parent.mkdir(parents=True, exist_ok=True)
    temporary = legacy.with_name(legacy.name + '.' + hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:12] + '.tmp')
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        temporary.replace(legacy)
    finally:
        temporary.unlink(missing_ok=True)


def scopes(root: Path | str, store: str) -> list[tuple[str, Any]]:
    """All documents of a migrated store as (scope, value); [] while legacy."""
    if not enabled(root, store):
        return []
    try:
        with transaction(_db(root)) as db:
            if db is None or not _table_exists(db, 'work_documents'):
                return []
            return [(scope, _decode(body)) for scope, body in db.execute(
                'SELECT scope_key, body FROM work_documents WHERE store_name=? ORDER BY scope_key', (store,))]
    except (WorkParallelConflict, WorkParallelStateUnavailable) as exc:
        raise _wrap(exc) from exc


def migrate(root: Path | str, store: str, sources: list[tuple[str, Path]], *,
            writers_quiesced: bool = False, validate: Callable[[Any], None] | None = None,
            db_path: Path | None = None) -> dict[str, Any]:
    """Import exact JSON sources in one transaction and flip authority atomically."""
    if not writers_quiesced:
        raise WorkPlanError('migration_blocked: ' + store + ' writers must be quiesced before import; source preserved')
    target = _db(root) if db_path is None else Path(db_path)
    if is_sqlite_authoritative(target, store):
        return {'status': 'already', 'store': store}
    loaded = []
    for scope, path in sources:
        if path.is_symlink():
            raise WorkStateUnavailable('Work document migration symbolic link source; original preserved')
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            continue
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise WorkStateUnavailable('Work document unreadable; original preserved') from exc
        if validate is not None:
            validate(value)
        loaded.append((scope, path, raw, value))
    try:
        with transaction(target, write=True) as db:
            marker = 'store_sqlite:' + store
            if db.execute('SELECT 1 FROM work_storage_meta WHERE key=? AND value=?', (marker, '1')).fetchone():
                return {'status': 'already', 'store': store}
            if db.execute('SELECT 1 FROM work_documents WHERE store_name=? LIMIT 1', (store,)).fetchone():
                raise WorkPlanError('migration_blocked: ' + store + ' rows exist without authority; source preserved')
            for scope, path, raw, value in loaded:
                db.execute('INSERT INTO work_documents(store_name,scope_key,version,updated_at,body) VALUES(?,?,1,?,?)',
                           (store, scope, time.time(), _encode(value)))
                db.execute('INSERT INTO work_import_audit(store_name,scope_key,source_name,sha256,record_count,status,imported_at) '
                           'VALUES(?,?,?,?,1,?,?)', (store, scope, path.name, hashlib.sha256(raw).hexdigest(),
                                                    'imported', time.time()))
            for _, path, raw, _ in loaded:
                if path.read_bytes() != raw:
                    raise WorkPlanError('migration_blocked: ' + store + ' source changed during import; source preserved')
            db.execute('INSERT INTO work_storage_meta(key,value) VALUES(?,?)', (marker, '1'))
    except (WorkParallelConflict, WorkParallelStateUnavailable) as exc:
        raise _wrap(exc) from exc
    return {'status': 'migrated', 'store': store, 'records': len(loaded), 'source_preserved': True}
