"""Secret-free router outcomes for generation-fenced side model failures."""
import hashlib
import json
import time
from pathlib import Path

from .channel_message_repository import exclusive_file_lock
from .durable_json_file import reader, save
from .work_sqlite_store import (
    _decode, _encode,
    is_sqlite_authoritative,
    put_record,
    transaction,
    workspace_db_path,
)

STORE_NAME = 'side_outcomes'


def _key(identity, agent_id, receipt_id):
    return hashlib.sha256((identity + '\0' + agent_id + '\0' + receipt_id).encode()).hexdigest()


def _path(state_dir, identity, agent_id, receipt_id):
    key = _key(identity, agent_id, receipt_id)
    return Path(state_dir) / 'side-outcomes' / key[:2] / (key + '.json')


def _sqlite_enabled(state_dir):
    return is_sqlite_authoritative(workspace_db_path(state_dir), STORE_NAME)


def migrate_storage(state_dir, *, writers_quiesced=False):
    if not writers_quiesced:
        raise ValueError('migration_blocked: Side outcome writers must be quiesced before import; source preserved')
    db_path = workspace_db_path(state_dir)
    if is_sqlite_authoritative(db_path, STORE_NAME):
        return {'status': 'already', 'store': STORE_NAME}
    root = Path(state_dir) / 'side-outcomes'
    sources = []
    if root.is_dir():
        for path in sorted(root.glob('*/*.json')):
            if path.is_symlink():
                raise ValueError('side outcomes migration symbolic link source; original preserved')
            raw = path.read_bytes()
            value = _decode(raw)
            if (not isinstance(value, dict)
                    or any(not isinstance(value.get(k), str) or not value[k]
                           for k in ('identity', 'receipt_id', 'agent_id'))
                    or type(value.get('recorded_at')) not in (int, float)
                    or _key(value['identity'], value['agent_id'], value['receipt_id']) != path.stem):
                raise ValueError('side outcomes migration invalid source identity; original preserved')
            sources.append((path, raw, value))
    with transaction(db_path, write=True) as db:
        marker = 'store_sqlite:' + STORE_NAME
        if db.execute('SELECT 1 FROM work_storage_meta WHERE key=? AND value=?', (marker, '1')).fetchone():
            return {'status': 'already', 'store': STORE_NAME}
        if db.execute('SELECT 1 FROM work_records WHERE store_name=? LIMIT 1', (STORE_NAME,)).fetchone():
            raise ValueError('migration_blocked: Side outcome rows exist without authority; source preserved')
        for path, raw, value in sources:
            stamp = value['recorded_at']
            db.execute('INSERT INTO work_records VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (STORE_NAME, 'default', path.stem, value['receipt_id'], '', value['identity'],
                        stamp, stamp, None, _encode(value)))
            db.execute('INSERT INTO work_import_audit(store_name,scope_key,source_name,sha256,record_count,status,imported_at) '
                       'VALUES(?,?,?,?,1,?,?)', (STORE_NAME, 'default', path.name, hashlib.sha256(raw).hexdigest(),
                                                'imported', time.time()))
        for path, raw, _ in sources:
            if path.read_bytes() != raw:
                raise ValueError('migration_blocked: Side outcome source changed during import; source preserved')
        db.execute('INSERT INTO work_storage_meta(key,value) VALUES(?,?)', (marker, '1'))
    return {'status': 'migrated', 'store': STORE_NAME, 'records': len(sources), 'source_preserved': True}


def record(state_dir, identity, agent_id, receipt_id, outcome):
    value = {k: outcome.get(k) for k in ('status', 'code', 'terminal_reason', 'pool_size',
             'attempted', 'requested_model', 'effective_model', 'message') if outcome.get(k) is not None}
    stamp = time.time()
    value.update(identity=identity, agent_id=agent_id, receipt_id=receipt_id,
                 recorded_at=stamp)
    if isinstance(value.get('message'), str):
        value['message'] = value['message'][:300]
    if _sqlite_enabled(state_dir):
        put_record(
            workspace_db_path(state_dir), STORE_NAME, 'default',
            _key(identity, agent_id, receipt_id), value,
            state=receipt_id, source_kind=identity,
            created_at=stamp, updated_at=stamp,
        )
        return
    path = _path(state_dir, identity, agent_id, receipt_id)
    with exclusive_file_lock(path):
        save(path, value)


def take(state_dir, identity, agent_id, receipt_id):
    return _lookup(state_dir, identity, agent_id, receipt_id, consume=True)


def peek(state_dir, identity, agent_id, receipt_id, *, not_before):
    """Read without consuming evidence until the fenced failure is durable."""
    return _lookup(state_dir, identity, agent_id, receipt_id,
                   not_before=max(not_before, time.time() - 3600))


def _lookup(state_dir, identity, agent_id, receipt_id, *, consume=False, not_before=0):
    if _sqlite_enabled(state_dir):
        db_path = workspace_db_path(state_dir)
        with transaction(db_path, write=consume) as db:
            if db is None:
                return None
            from .work_sqlite_store import _table_exists
            if not _table_exists(db, 'work_records'):
                return None
            rows = []
            if agent_id:
                direct_key = _key(identity, agent_id, receipt_id)
                direct = db.execute(
                    'SELECT record_key, body FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?',
                    (STORE_NAME, 'default', direct_key),
                ).fetchone()
                if direct is not None:
                    rows = [direct]
            if not rows:
                rows = db.execute(
                    'SELECT record_key, body FROM work_records WHERE store_name=? AND scope_key=? AND state=? AND source_kind=? LIMIT 50',
                    (STORE_NAME, 'default', receipt_id, identity),
                ).fetchall()
            filtered = []
            for rec_key, raw in rows:
                value = _decode(raw)
                if isinstance(value, dict) and value.get('identity') == identity and value.get('receipt_id') == receipt_id:
                    recorded_at = value.get('recorded_at')
                    if not_before and (not isinstance(recorded_at, (int, float)) or recorded_at < not_before):
                        continue
                    filtered.append((rec_key, value))
            if len(filtered) != 1:
                return None
            rec_key, value = filtered[0]
            if consume:
                cur = db.execute(
                    'DELETE FROM work_records WHERE store_name=? AND scope_key=? AND record_key=?',
                    (STORE_NAME, 'default', rec_key),
                )
                if cur.rowcount != 1:
                    return None
            return value
    candidates = [_path(state_dir, identity, agent_id, receipt_id)] if agent_id else []
    # Agent ids seen by Claude hooks and HTTP headers are not guaranteed to use
    # one spelling across all native hosts. Always fall back to the exact parent
    # identity + receipt when the direct spelling has no file.
    if not candidates or not candidates[0].exists():
        candidates = list((Path(state_dir) / 'side-outcomes').glob('*/*.json'))
    matches = []
    for path in candidates:
        try:
            with reader(path) as stream:
                value = json.loads(stream.read(8193))
        except FileNotFoundError:
            continue
        if isinstance(value, dict) and value.get('identity') == identity and value.get('receipt_id') == receipt_id:
            recorded_at = value.get('recorded_at')
            if not_before and (not isinstance(recorded_at, (int, float)) or recorded_at < not_before):
                continue
            matches.append((path, value))
    if len(matches) != 1:
        return None
    path, value = matches[0]
    if consume:
        with exclusive_file_lock(path):
            path.unlink(missing_ok=True)
    return value
