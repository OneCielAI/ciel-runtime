"""Transactional SQLite persistence for the Work execution ledger."""
from __future__ import annotations

import copy
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .work_parallel_primitives import WorkParallelConflict, WorkParallelStateUnavailable, integer, require, unique_object


def sqlite_path_for(json_path: Path) -> Path:
    return Path(json_path).with_suffix('.db')


def _encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class SqliteStateBackend:
    def __init__(self, json_path: Path, *, validate=None, terminal_states=()):
        self.json_path = Path(json_path).resolve()
        self.db_path = sqlite_path_for(self.json_path)
        self.validate = validate
        self.terminal_states = terminal_states

    @contextmanager
    def _transaction(self, *, write=False):
        try:
            target = self.db_path if write else self.db_path.as_uri() + '?mode=ro'
            with closing(sqlite3.connect(target, uri=not write, timeout=5, isolation_level=None)) as db:
                if write:
                    mode = db.execute('PRAGMA journal_mode').fetchone()[0]
                    if mode != 'wal' and db.execute('PRAGMA journal_mode=WAL').fetchone()[0] != 'wal':
                        raise WorkParallelStateUnavailable('SQLite WAL unavailable for Work ledger')
                    db.execute('PRAGMA synchronous=FULL')
                db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
                try:
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except sqlite3.OperationalError as exc:
            code = getattr(exc, 'sqlite_errorcode', None)
            # Python 3.10 does not expose SQLite error codes on exceptions.
            busy = (code & 255 in (5, 6) if code is not None else
                    str(exc) in ('database is locked', 'database table is locked'))
            if busy:
                raise WorkParallelConflict('Work ledger busy; reread and retry') from exc
            raise WorkParallelStateUnavailable('Work SQLite ledger unavailable') from exc
        except sqlite3.DatabaseError as exc:
            raise WorkParallelStateUnavailable('Work SQLite ledger unavailable') from exc

    @staticmethod
    def _initialized(db) -> bool:
        return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ledger'").fetchone() is not None

    def _initialize(self, db, load_legacy):
        db.execute('CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY CHECK(id=1), metadata TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS leases (id TEXT PRIMARY KEY, scope TEXT NOT NULL, item_id TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL)')
        db.execute('CREATE INDEX IF NOT EXISTS leases_item ON leases(scope,item_id,state)')
        if db.execute('SELECT 1 FROM ledger WHERE id=1').fetchone() is not None:
            return 'already'
        if db.execute('SELECT 1 FROM leases LIMIT 1').fetchone() is not None:
            raise WorkParallelStateUnavailable('Work SQLite ledger metadata missing')
        source_exists = self.json_path.exists()
        self._save(db, {}, load_legacy())
        return 'migrated' if source_exists else 'created'

    def migrate_from_json(self, load_legacy) -> str:
        # SQLite can return BUSY immediately while changing journal mode,
        # before the BEGIN IMMEDIATE busy timeout applies.
        deadline = time.monotonic() + 5
        while True:
            try:
                return self._migrate_once(load_legacy)
            except WorkParallelConflict:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.02)

    def _migrate_once(self, load_legacy) -> str:
        from .durable_file_lock import exclusive_file_lock

        # Hold the legacy writer lock through COMMIT. A racing legacy write
        # must land before the import or see the SQLite database and retry.
        if self.db_path.exists():
            with self._transaction() as db:
                if self._initialized(db):
                    if db.execute('SELECT 1 FROM ledger WHERE id=1').fetchone() is None:
                        raise WorkParallelStateUnavailable('Work SQLite ledger metadata missing')
                    return 'already'
        with self._transaction(write=True) as db:
            # Concurrent importers wait on SQLite, not the Windows file lock.
            # Only the importer needs that lock, and it must hold it through
            # commit. Legacy writers do not enter SQLite under this lock.
            if self._initialized(db):
                if db.execute('SELECT 1 FROM ledger WHERE id=1').fetchone() is None:
                    raise WorkParallelStateUnavailable('Work SQLite ledger metadata missing')
                return 'already'
            with exclusive_file_lock(self.json_path):
                status = self._initialize(db, load_legacy)
                db.commit()
                return status

    def _load(self, db):
        row = db.execute('SELECT metadata FROM ledger WHERE id=1').fetchone()
        if row is None:
            raise WorkParallelStateUnavailable('Work SQLite ledger metadata missing')
        try:
            doc = json.loads(row[0], object_pairs_hook=unique_object)
            doc['leases'] = {ident: json.loads(body, object_pairs_hook=unique_object)
                             for ident, body in db.execute('SELECT id,body FROM leases')}
            if self.validate is not None:
                self.validate(doc)
            return doc
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            raise WorkParallelStateUnavailable('Work SQLite ledger contains invalid data') from exc

    @staticmethod
    def _save(db, old_leases, doc):
        leases = doc['leases']
        db.executemany('DELETE FROM leases WHERE id=?', ((key,) for key in old_leases.keys() - leases.keys()))
        db.executemany(
            'INSERT INTO leases VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
            'scope=excluded.scope,item_id=excluded.item_id,state=excluded.state,body=excluded.body',
            ((key, row['scope'], row['item_id'], row['state'], _encode(row))
             for key, row in leases.items() if old_leases.get(key) != row),
        )
        db.execute('INSERT INTO ledger VALUES(1,?) ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata',
                   (_encode({key: value for key, value in doc.items() if key != 'leases'}),))

    def read(self) -> dict:
        with self._transaction() as db:
            if not self._initialized(db):
                raise WorkParallelStateUnavailable('Work SQLite import not committed; retry migration')
            return self._load(db)

    def change(self, fn, version):
        require(integer(version), 'expected_version required')
        with self._transaction(write=True) as db:
            if not self._initialized(db):
                raise WorkParallelStateUnavailable('Work SQLite import not committed; retry migration')
            before = self._load(db)
            if before['version'] != version:
                raise WorkParallelConflict('state changed; reread')
            doc = copy.deepcopy(before)
            result = fn(doc)
            if doc != before:
                terminal_states = frozenset(self.terminal_states)
                for key, row in doc['leases'].items():
                    previous = before['leases'].get(key, {})
                    if (row['state'] in terminal_states and previous.get('state') not in terminal_states
                            and not row.get('terminal')):
                        row['terminal'] = {'reason': row['state'], 'observed_at': time.time(),
                                           'proof': row.get('cleanup_proof') or 'terminal transition'}
                doc['version'] += 1
                if self.validate is not None:
                    self.validate(doc)
                self._save(db, before['leases'], doc)
            return doc, result
