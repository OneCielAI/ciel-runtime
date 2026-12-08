"""Lossless capacity eviction for bounded parallel journals.

JSON commits archive before replacing authority (a failed replace leaves both
copies). SQLite callers archive inside the authority's CAS transaction.
"""
from __future__ import annotations

from . import work_sqlite_store as storage


def archive_scope(identity):
    """Match WorkStorageApplication's conversation archive access identity."""
    import hashlib
    return hashlib.sha256(str(identity).encode()).hexdigest()


def archive_removed(path, store_name, items_field, before, after, *, db=None):
    """Keep exact terminal bodies; an archive failure must abort the live write."""
    import time
    terminal = {'finalization': {'finalized'}, 'stranded': {'done', 'superseded'}}[store_name]
    for key in before[items_field].keys() - after[items_field].keys():
        row = before[items_field][key]
        if row['state'] not in terminal:
            continue  # remove_undecided has its own durable stranded tombstone.
        if db is None:
            storage.archive_record(path, store_name, archive_scope(row['scope']), key, row,
                                   terminal_at=row['updated_at'], reason='journal_capacity')
        else:
            db.execute(
                'INSERT INTO work_archives(store_name,scope_key,record_key,archived_at,terminal_at,reason,body) '
                'VALUES(?,?,?,?,?,?,?)',
                (store_name, archive_scope(row['scope']), key, time.time(), row['updated_at'],
                 'journal_capacity', storage._encode(row)))


def archived_row(path, store_name, scope, key):
    """An evicted terminal result remains a durable same-result replay fence."""
    with storage.transaction(path) as db:
        if db is None or not storage._table_exists(db, 'work_archives'):
            return None
        record = db.execute(
            'SELECT body FROM work_archives WHERE store_name=? AND scope_key=? AND record_key=? '
            'ORDER BY id DESC LIMIT 1', (store_name, archive_scope(scope), key)).fetchone()
        return storage._decode(record[0]) if record else None


def republishable_sources(path):
    """Sources that could publish again; unreadable authority protects all history.

    Do not call WorkParallelStore.read here: importing a legacy ledger while a
    journal already holds a SQLite write transaction would nest writers.
    """
    import json
    from .work_parallel_primitives import WorkParallelStateUnavailable
    try:
        with storage.transaction(path.with_name('work-parallel.db')) as db:
            if db is not None and storage._table_exists(db, 'ledger'):
                if not storage._table_exists(db, 'leases'):
                    return None
                leases = [storage._decode(body) for (body,) in db.execute('SELECT body FROM leases')]
            else:
                try:
                    leases = list(json.loads(path.with_name('work-parallel.json').read_text(
                        encoding='utf-8'))['leases'].values())
                except FileNotFoundError:
                    leases = []
        if any(not isinstance(row, dict) or not isinstance(row.get('id'), str)
               or not isinstance(row.get('state'), str) for row in leases):
            return None
        return {row['id'] for row in leases if row['state'] not in ('done', 'orphaned', 'unreported')}
    except (OSError, ValueError, KeyError, TypeError, WorkParallelStateUnavailable):
        return None


def replacement_references(path, store_name, items_field):
    """Return exact replacement IDs; unknown authority forbids retention."""
    import json
    from .work_parallel_primitives import WorkParallelStateUnavailable
    db_path = path.with_name('work-parallel.db')
    try:
        if storage.is_sqlite_authoritative(db_path, store_name):
            state = storage.load_keyed_store(db_path, store_name, '', items_field)
            rows = (state or {}).get(items_field, {})
        else:
            rows = json.loads(path.read_text(encoding='utf-8'))[items_field]
        if not isinstance(rows, dict) or any(not isinstance(row, dict) for row in rows.values()):
            return None
        return {row['replacement_lease_id'] for row in rows.values()
                if isinstance(row.get('replacement_lease_id'), str)}
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, KeyError, TypeError, WorkParallelStateUnavailable):
        return None
