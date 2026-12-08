"""Transactional SQLite persistence for the Work execution ledger."""
from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
import stat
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
        json_path = Path(json_path)
        self.json_path = json_path.parent.resolve() / json_path.name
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
        source = load_legacy()
        self._save(db, {}, source)
        self._record_source(db, source if source_exists else None, 'migrated' if source_exists else 'created', [])
        return 'migrated' if source_exists else 'created'

    @staticmethod
    def _legacy_digest(source):
        return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False,
                                         allow_nan=False).encode('utf-8')).hexdigest()

    def _record_source(self, db, source, status, deferred):
        db.execute('CREATE TABLE IF NOT EXISTS legacy_import (seq INTEGER PRIMARY KEY, '
                   'digest TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL, '
                   'deferred TEXT NOT NULL, observed_at REAL NOT NULL)')
        db.execute('INSERT INTO legacy_import(digest,source,status,deferred,observed_at) VALUES(?,?,?,?,?)',
                   (self._legacy_digest(source), _encode(source), status, _encode(deferred), time.time()))

    def _reconcile_legacy(self, db, source, *, current):
        table = db.execute("SELECT 1 FROM sqlite_master WHERE name='legacy_import' AND type='table'").fetchone()
        prior = db.execute('SELECT digest,source FROM legacy_import ORDER BY seq DESC LIMIT 1').fetchone() if table else None
        if prior and prior[0] == self._legacy_digest(source):
            return 'already'
        if source is None:
            if not prior:
                self._record_source(db, None, 'baseline', [])
            # An absent file does not reset the last known source baseline.
            return 'already'
        previous = json.loads(prior[1]) if prior else None
        base = previous['leases'] if previous else {}
        incoming = source['leases']
        merged = copy.deepcopy(current)
        deferred = []
        archive_exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='leases_archive' AND type='table'").fetchone()
        for key in sorted(base.keys() | incoming.keys()):
            old, new, live = base.get(key), incoming.get(key), current['leases'].get(key)
            if new == live or (prior and new == old):
                continue
            archived = archive_exists and db.execute('SELECT 1 FROM leases_archive WHERE id=?', (key,)).fetchone()
            if (prior and not archived and live == old and new is not None
                    and new['state'] in self.terminal_states and new['slot'] is False
                    and (new.get('terminal') or {}).get('reason') != 'main_takeover'
                    and (old is None or (old.get('terminal') or {}).get('reason') != 'main_takeover')
                    and (old is None or (old['state'] in self.terminal_states
                                         and old['scope'] == new['scope']
                                         and old['item_id'] == new['item_id']))):
                merged['leases'][key] = new
            else:
                deferred.append(key)
        if merged != current:
            merged['version'] += 1
            if self.validate:
                try:
                    self.validate(merged)
                except ValueError:
                    deferred.extend(key for key, value in merged['leases'].items()
                                    if current['leases'].get(key) != value)
                    merged = current
            if merged is not current:
                self._save(db, current['leases'], merged)
        status = ('baseline' if not prior else 'reimported' if merged != current
                  else 'deferred' if deferred else 'observed')
        self._record_source(db, source, status, deferred)
        return status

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

        # Keep the legacy writer lock through commit and retirement. A crash
        # between them leaves the source for an idempotent retry at next start.
        with self._transaction(write=True) as db, exclusive_file_lock(self.json_path):
            try:
                original = self.json_path.lstat()
            except FileNotFoundError:
                original = None
            if original is not None and (not stat.S_ISREG(original.st_mode)
                    or getattr(original, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise WorkParallelStateUnavailable('legacy Work ledger must be a regular file')
            if self._initialized(db):
                current = self._load(db)
                source = load_legacy() if original is not None else None
                status = self._reconcile_legacy(db, source, current=current)
            else:
                status = self._initialize(db, load_legacy)
            db.commit()
            if original is not None:
                if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
                    raise WorkParallelStateUnavailable('SQLite verification failed; legacy Work ledger retained')
                try:
                    observed = self.json_path.lstat()
                except FileNotFoundError:
                    return status
                fields = ('st_dev', 'st_ino', 'st_mode', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
                if any(getattr(original, k) != getattr(observed, k) for k in fields):
                    raise WorkParallelConflict('legacy Work ledger changed during import; retry')
                self.json_path.unlink()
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

    def _save(self, db, old_leases, doc):
        leases = doc['leases']
        removed = old_leases.keys() - leases.keys()
        archived = [key for key in removed if old_leases[key]['state'] in self.terminal_states]
        if archived:
            db.execute('CREATE TABLE IF NOT EXISTS leases_archive (id TEXT PRIMARY KEY, scope TEXT NOT NULL, '
                       'item_id TEXT NOT NULL, archived_at REAL NOT NULL, body TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS leases_archive_item ON leases_archive(scope,item_id,archived_at)')
            stamp = time.time()
            db.executemany('INSERT INTO leases_archive VALUES(?,?,?,?,?)',
                           ((key, old_leases[key]['scope'], old_leases[key]['item_id'], stamp,
                             _encode(old_leases[key])) for key in archived))
        db.executemany('DELETE FROM leases WHERE id=?', ((key,) for key in removed))
        db.executemany(
            'INSERT INTO leases VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
            'scope=excluded.scope,item_id=excluded.item_id,state=excluded.state,body=excluded.body',
            ((key, row['scope'], row['item_id'], row['state'], _encode(row))
             for key, row in leases.items() if old_leases.get(key) != row),
        )
        db.execute('INSERT INTO ledger VALUES(1,?) ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata',
                   (_encode({key: value for key, value in doc.items() if key != 'leases'}),))

    def initialized(self) -> bool:
        """Whether the ledger schema committed, without creating a missing DB.

        A rolled-back first import can leave an empty SQLite file. That file
        is not authority for the legacy ledger; a committed schema still is.
        """
        if not self.db_path.exists():
            return False
        with self._transaction() as db:
            return self._initialized(db)

    def read(self) -> dict:
        with self._transaction() as db:
            if not self._initialized(db):
                raise WorkParallelStateUnavailable('Work SQLite import not committed; retry migration')
            return self._load(db)

    def archived_leases(self, *, scope, item_id=None, lease_id=None, limit=100):
        """Read the archive for one conversation; never joined into admission."""
        require(isinstance(scope, str) and bool(scope), 'archive scope required')
        require(integer(limit, 1, 256), 'archive limit must be 1–256')
        with self._transaction() as db:
            table = db.execute("SELECT 1 FROM sqlite_master WHERE name='leases_archive' AND type='table'").fetchone()
            if not table:
                return []
            where = 'scope=?'
            args = [scope]
            if item_id is not None:
                where += ' AND item_id=?'
                args.append(item_id)
            if lease_id is not None:
                where += ' AND id=?'
                args.append(lease_id)
            rows = db.execute('SELECT archived_at,body FROM leases_archive WHERE ' + where +
                              ' ORDER BY archived_at DESC,id LIMIT ?', (*args, limit))
            return [{'archived_at': stamp, 'lease': json.loads(body, object_pairs_hook=unique_object)}
                    for stamp, body in rows]

    def archived_leases_in_state(self, state, *, limit=500):
        """Device maintenance read across conversations (worktree retention).

        Oldest archive rows first; never joined into admission. The archive
        keeps no state column, so the lease body's own state is matched.
        """
        require(isinstance(state, str) and bool(state), 'archive state required')
        require(integer(limit, 1, 1000), 'archive limit must be 1–1000')
        with self._transaction() as db:
            table = db.execute("SELECT 1 FROM sqlite_master WHERE name='leases_archive' AND type='table'").fetchone()
            if not table:
                return []
            rows = []
            for stamp, body in db.execute('SELECT archived_at,body FROM leases_archive ORDER BY archived_at,id'):
                lease = json.loads(body, object_pairs_hook=unique_object)
                if lease.get('state') == state:
                    rows.append({'archived_at': stamp, 'lease': lease})
                    if len(rows) >= limit:
                        break
            return rows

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
