"""Indexed Side mailbox repository in the workspace's single work-state.db.

Receipt identity, lifecycle, dispatch lane and outbox work are indexed columns.
Auxiliary cursor/dedupe records are separate rows. File paths remain lock names
and legacy import locations only; an activated repository never reads them.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import time
from pathlib import Path

from .work_parallel_primitives import WorkParallelConflict, WorkParallelStateUnavailable
from .work_plan_tree import WorkPlanError, WorkStateUnavailable
from .work_sqlite_store import _table_exists, is_sqlite_authoritative, transaction


def location(path):
    """Return (workspace database, inbox scope, relative key), or None."""
    path = Path(path).absolute()
    for parent in path.parents:
        if parent.parent.name == 'side-inboxes' and len(parent.name) == 64:
            if any(ch not in '0123456789abcdef' for ch in parent.name):
                return None
            return parent.parent.parent / 'work-state.db', parent.name, path.relative_to(parent).as_posix()
    return None


@contextmanager
def _tx(db_path, *, write=False):
    try:
        with transaction(db_path, write=write) as db:
            yield db
    except WorkParallelConflict as exc:
        raise WorkPlanError(str(exc)) from exc
    except WorkParallelStateUnavailable as exc:
        raise WorkStateUnavailable('side SQLite store unavailable; original preserved') from exc


def enabled(path):
    loc = location(path)
    if not loc:
        return False
    try:
        return is_sqlite_authoritative(loc[0], 'side_inbox:' + loc[1])
    except WorkParallelConflict as exc:
        raise WorkPlanError(str(exc)) from exc
    except WorkParallelStateUnavailable as exc:
        raise WorkStateUnavailable('side SQLite store unavailable; original preserved') from exc


def _schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS side_mailboxes (
        scope TEXT PRIMARY KEY, session_id TEXT NOT NULL, revision INTEGER NOT NULL)''')
    db.execute('''CREATE TABLE IF NOT EXISTS side_receipts (
        scope TEXT NOT NULL, receipt_id TEXT NOT NULL, area TEXT NOT NULL,
        stage TEXT NOT NULL, priority TEXT NOT NULL, source_kind TEXT NOT NULL,
        quarantined INTEGER NOT NULL, reply_owed INTEGER NOT NULL,
        received_at REAL NOT NULL, modified_ns INTEGER NOT NULL,
        revision INTEGER NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(scope,receipt_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS side_pending ON side_receipts(scope,area,receipt_id)')
    db.execute('CREATE INDEX IF NOT EXISTS side_recent ON side_receipts(scope,modified_ns DESC,receipt_id DESC)')
    db.execute('CREATE INDEX IF NOT EXISTS side_reply_owed ON side_receipts(scope,reply_owed,receipt_id)')
    db.execute('CREATE INDEX IF NOT EXISTS side_claimable ON side_receipts(scope,area,quarantined,receipt_id)')
    db.execute('''CREATE TABLE IF NOT EXISTS side_auxiliary (
        scope TEXT NOT NULL, name TEXT NOT NULL, modified_ns INTEGER NOT NULL,
        body TEXT NOT NULL, PRIMARY KEY(scope,name))''')
    db.execute('''CREATE TABLE IF NOT EXISTS side_tombstones (
        scope TEXT NOT NULL, receipt_id TEXT NOT NULL, digest TEXT NOT NULL,
        stage TEXT NOT NULL, item_id TEXT, archived_at REAL NOT NULL,
        PRIMARY KEY(scope,receipt_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS side_tombstones_age ON side_tombstones(archived_at)')


def _decode(body):
    from .work_parallel_primitives import unique_object
    try:
        row = json.loads(body, object_pairs_hook=unique_object)
    except (ValueError, TypeError) as exc:
        raise WorkStateUnavailable('side SQLite row unreadable; original preserved') from exc
    if not isinstance(row, dict):
        raise WorkStateUnavailable('side SQLite row schema invalid; original preserved')
    return row


def _receipt_key(relative):
    bits = relative.split('/')
    if len(bits) == 3 and bits[0] in ('pending', 'receipts') and bits[2].endswith('.json'):
        key = bits[2][:-5]
        if len(key) == 64 and all(ch in '0123456789abcdef' for ch in key) and bits[1] == key[:2]:
            return bits[0], key
    return None


def _reply_owed(row):
    from .side_receipt_rules import owed_reply_state
    return int(owed_reply_state(row) is not None)


def _ensure_mailbox(db, scope, session_id=''):
    existing = db.execute('SELECT session_id FROM side_mailboxes WHERE scope=?', (scope,)).fetchone()
    if existing is None:
        db.execute('INSERT INTO side_mailboxes(scope,session_id,revision) VALUES(?,?,0)',
                   (scope, session_id or ''))
    elif session_id and not existing[0]:
        db.execute('UPDATE side_mailboxes SET session_id=? WHERE scope=?', (session_id, scope))


def _put(db, scope, relative, row, *, modified_ns=None, session_id=''):
    encoded = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    now_ns = time.time_ns() if modified_ns is None else int(modified_ns)
    sid = session_id or (row.get('session_id') if isinstance(row.get('session_id'), str) else '')
    _ensure_mailbox(db, scope, sid)
    receipt = _receipt_key(relative)
    if receipt:
        from .side_receipt_rules import source_priority, validate_receipt_row
        area, key = receipt
        validate_receipt_row(key, row)
        route = row.get('route') or {}
        kind = route.get('source_kind') or ''
        priority = 'P0' if kind == 'gate_check' else source_priority(row['text']) or ''
        quarantined = int(bool((row.get('side_failure') or {}).get('quarantined')))
        # Committing a receipt consumes pending atomically. A later pending
        # write must not resurrect a processed receipt after an interrupted move.
        previous = db.execute('SELECT area,body,modified_ns FROM side_receipts WHERE scope=? AND receipt_id=?',
                              (scope, key)).fetchone()
        if previous and previous[0] == 'receipts' and area == 'pending':
            raise WorkPlanError('side receipt already committed; refresh before changing pending state')
        if previous and previous[0] == area and previous[1] == encoded:
            return False
        # Monotonic modified_ns ensures projection caches never reuse a stale summary
        # when two writes land inside the same OS clock tick.
        stamp = now_ns if modified_ns is not None else max(now_ns, (previous[2] + 1) if previous else now_ns)
        db.execute('''INSERT INTO side_receipts VALUES(?,?,?,?,?,?,?,?,?,?,1,?)
            ON CONFLICT(scope,receipt_id) DO UPDATE SET area=excluded.area,stage=excluded.stage,
            priority=excluded.priority,source_kind=excluded.source_kind,quarantined=excluded.quarantined,
            reply_owed=excluded.reply_owed,received_at=excluded.received_at,modified_ns=excluded.modified_ns,
            revision=side_receipts.revision+1,body=excluded.body''',
            (scope, key, area, row['stage'], priority, kind, quarantined, _reply_owed(row),
             row.get('received_at') or 0, stamp, encoded))
    else:
        old = db.execute('SELECT body,modified_ns FROM side_auxiliary WHERE scope=? AND name=?',
                         (scope, relative)).fetchone()
        if old and old[0] == encoded:
            return False
        stamp = now_ns if modified_ns is not None else max(now_ns, (old[1] + 1) if old else now_ns)
        db.execute('''INSERT INTO side_auxiliary VALUES(?,?,?,?) ON CONFLICT(scope,name)
            DO UPDATE SET modified_ns=excluded.modified_ns,body=excluded.body''',
            (scope, relative, stamp, encoded))
    db.execute('UPDATE side_mailboxes SET revision=revision+1 WHERE scope=?', (scope,))
    return True


def read(path):
    db_path, scope, relative = location(path)
    with _tx(db_path) as db:
        if db is None:
            return None
        receipt = _receipt_key(relative)
        if receipt:
            if not _table_exists(db, 'side_receipts'):
                return None
            area, key = receipt
            result = db.execute('SELECT body FROM side_receipts WHERE scope=? AND receipt_id=? AND area=?',
                                (scope, key, area)).fetchone()
        else:
            if not _table_exists(db, 'side_auxiliary'):
                return None
            result = db.execute('SELECT body FROM side_auxiliary WHERE scope=? AND name=?',
                                (scope, relative)).fetchone()
        return _decode(result[0]) if result else None


def exists(path):
    db_path, scope, relative = location(path)
    with _tx(db_path) as db:
        if db is None:
            return False
        receipt = _receipt_key(relative)
        if receipt:
            if not _table_exists(db, 'side_receipts'):
                return False
            area, key = receipt
            return db.execute('SELECT 1 FROM side_receipts WHERE scope=? AND receipt_id=? AND area=?',
                              (scope, key, area)).fetchone() is not None
        if not _table_exists(db, 'side_auxiliary'):
            return False
        return db.execute('SELECT 1 FROM side_auxiliary WHERE scope=? AND name=?',
                          (scope, relative)).fetchone() is not None


def save(path, row, *, session_id=''):
    db_path, scope, relative = location(path)
    with _tx(db_path, write=True) as db:
        _schema(db)
        _put(db, scope, relative, row, session_id=session_id)


def delete(path):
    db_path, scope, relative = location(path)
    with _tx(db_path, write=True) as db:
        _schema(db)
        receipt = _receipt_key(relative)
        if receipt:
            area, key = receipt
            result = db.execute('DELETE FROM side_receipts WHERE scope=? AND receipt_id=? AND area=?',
                                (scope, key, area))
        else:
            result = db.execute('DELETE FROM side_auxiliary WHERE scope=? AND name=?',
                                (scope, relative))
        if result.rowcount:
            db.execute('UPDATE side_mailboxes SET revision=revision+1 WHERE scope=?', (scope,))


def watermark(path):
    db_path, scope, _ = location(path)
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_mailboxes'):
            return ''
        row = db.execute('SELECT revision FROM side_mailboxes WHERE scope=?', (scope,)).fetchone()
        return str(row[0]) if row else ''


def has_mailbox(state_dir, scope_digest):
    db_path = Path(state_dir).resolve() / 'work-state.db'
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_mailboxes'):
            return False
        return db.execute('SELECT 1 FROM side_mailboxes WHERE scope=?', (scope_digest,)).fetchone() is not None


def entries(path, *, area=None, after='', limit=None, reverse=False, reply_owed=False, skip=frozenset()):
    """Indexed metadata, no receipt body reads; row order is stable across restarts."""
    db_path, scope, _ = location(path)
    clauses, args = ['scope=?'], [scope]
    if area:
        clauses.append('area=?')
        args.append(area)
    if after:
        clauses.append('receipt_id>?')
        args.append(after)
    if reply_owed:
        clauses.append('reply_owed=1')
    order = 'modified_ns DESC,receipt_id DESC' if reverse else 'receipt_id'
    sql = ('SELECT receipt_id,area,modified_ns,length(CAST(body AS BLOB)) '
           'FROM side_receipts WHERE ' + ' AND '.join(clauses) + ' ORDER BY ' + order)
    # Skip may exceed SQLite's bind-variable ceiling; keep it as an in-memory
    # membership filter while streaming indexed rows instead of building SQL IN.
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_receipts'):
            return
        selected = 0
        for key, stored_area, stamp, size in db.execute(sql, args):
            if key in skip:
                continue
            yield key, stored_area, stamp, size
            selected += 1
            if limit is not None and selected >= limit:
                break


def auxiliary_entries(path, prefix):
    db_path, scope, _ = location(path)
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_auxiliary'):
            return
        for name, stamp in db.execute(
            'SELECT name,modified_ns FROM side_auxiliary WHERE scope=? AND substr(name,1,?)=? ORDER BY modified_ns,name',
            (scope, len(prefix), prefix),
        ):
            yield name, stamp


def tombstone(path, receipt_id):
    db_path, scope, _ = location(path)
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_tombstones'):
            return None
        row = db.execute('SELECT digest,stage,item_id,archived_at FROM side_tombstones WHERE scope=? AND receipt_id=?',
                         (scope, receipt_id)).fetchone()
        return None if row is None else {'digest': row[0], 'stage': row[1], 'item_id': row[2], 'archived_at': row[3]}


# Receipt states that still owe work or a person's decision are never archived.
_OPEN_OUTBOX = ('pending', 'submitting', 'uncertain')
_OPEN_NOTICE = ('pending', 'issuing', 'uncertain', 'failed', 'released')


def _retention_blocker(row, protected):
    """Why a receipt must stay live, or None when it is a completed record."""
    if row.get('stage') != 'processed':
        # board_queued means admitted to Work, not completed. Its receipt may
        # still be needed by the board and by delivery/recovery consumers.
        return 'not_completed'
    completed_at = row.get('consumed_at')
    import math
    if (type(completed_at) not in (int, float) or not math.isfinite(completed_at)
            or completed_at <= 0):
        return 'completion_time_unknown'
    # finish() keeps the claim record on a processed receipt as a duplicate-finish
    # fence; it is history, not an open claim.
    if (row.get('outbox') or {}).get('state') in (*_OPEN_OUTBOX, 'failed'):
        return 'reply_outbox_open'
    delivery = (row.get('result') or {}).get('delivery')
    if delivery not in ('submitted', 'side_mcp', 'duplicate_source', 'not_applicable'):
        return 'reply_delivery_open'
    if (row.get('ack_outbox') or {}).get('state') in ('submitting', 'uncertain'):
        return 'ack_outbox_open'
    source_status = row.get('source_status') or {}
    if source_status and source_status.get('state') not in ('submitted', 'not_applicable'):
        return 'source_status_open'
    if (row.get('understanding_outbox') or {}).get('state') in ('pending', 'submitting', 'uncertain', 'failed'):
        return 'understanding_outbox_open'
    if (row.get('release_notice') or {}).get('state') in _OPEN_NOTICE:
        return 'main_notice_open'
    if (row.get('main_fallback') or {}).get('state') in ('pending', 'queued', 'failed'):
        return 'main_fallback_open'
    result = row.get('result') or {}
    if result.get('handoff') not in (None, 'not_required'):
        return 'handoff_unresolved'
    if row.get('_receipt_id') in protected:
        return 'referenced'
    return None


def retention_plan(path, *, now, max_age_seconds, max_count, protected=frozenset()):
    """Read-only candidate list: completed receipts beyond age OR count, never protected ones."""
    db_path, scope, _ = location(path)
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_receipts'):
            return {'scope': scope, 'candidates': [], 'blocked': {}, 'completed': 0}
        rows = db.execute('SELECT receipt_id,revision,body FROM side_receipts WHERE scope=? AND area=? '
                          'ORDER BY modified_ns DESC,receipt_id DESC', (scope, 'receipts')).fetchall()
    completed, blocked, versions = [], {}, {}
    for receipt_id, revision, body in rows:
        row = _decode(body)
        row['_receipt_id'] = receipt_id
        reason = _retention_blocker(row, protected)
        if reason:
            if reason != 'not_completed':
                blocked[reason] = blocked.get(reason, 0) + 1
            continue
        completed.append((receipt_id, row['consumed_at'], row))
        versions[receipt_id] = revision
    completed.sort(key=lambda value: (value[1], value[0]), reverse=True)
    cutoff = now - max_age_seconds
    candidates = [receipt_id for index, (receipt_id, at, _) in enumerate(completed)
                  if at < cutoff or index >= max_count]
    return {'scope': scope, 'candidates': candidates, 'blocked': blocked, 'completed': len(completed),
            'versions': {key: versions[key] for key in candidates}}


def archive_receipts(path, receipt_ids, *, now, reason='retention', protected=None,
                     expected_versions=None, current_protected=None):
    """Move exact completed receipts to work_archives and leave a dedupe tombstone.

    Each row is rechecked inside the write transaction, so a receipt that
    reopened after the preview is skipped rather than archived.
    """
    if protected is None or expected_versions is None or current_protected is None:
        raise WorkPlanError('retention requires reference scan and receipt revision pins; preview again')
    db_path, scope, _ = location(path)
    archived = skipped = 0
    with _tx(db_path, write=True) as db:
        _schema(db)
        # Re-read the workspace references after acquiring the SQLite writer
        # lock: another board/receipt writer cannot insert a new reference
        # between this scan and the archived-row delete.
        protected = set(protected) | set(current_protected(db))
        for receipt_id in receipt_ids:
            current = db.execute('SELECT body,revision FROM side_receipts WHERE scope=? AND receipt_id=? AND area=?',
                                 (scope, receipt_id, 'receipts')).fetchone()
            if current is None:
                skipped += 1
                continue
            row = _decode(current[0])
            row['_receipt_id'] = receipt_id
            if (expected_versions.get(receipt_id) != current[1]
                    or _retention_blocker(row, protected) is not None):
                skipped += 1
                continue
            db.execute('INSERT INTO work_archives(store_name,scope_key,record_key,archived_at,terminal_at,reason,body) '
                       'VALUES(?,?,?,?,?,?,?)', ('side_receipts', scope, receipt_id, now,
                                                row.get('consumed_at'), reason, current[0]))
            db.execute('INSERT INTO side_tombstones VALUES(?,?,?,?,?,?) ON CONFLICT(scope,receipt_id) DO UPDATE SET '
                       'digest=excluded.digest,stage=excluded.stage,item_id=excluded.item_id,archived_at=excluded.archived_at',
                       (scope, receipt_id, row['digest'], row['stage'], row.get('item_id'), now))
            db.execute('DELETE FROM side_receipts WHERE scope=? AND receipt_id=?', (scope, receipt_id))
            for name in [r[0] for r in db.execute(
                    "SELECT name FROM side_auxiliary WHERE scope=? AND (name=? OR name LIKE ?)",
                    (scope, 'ack-pending/' + receipt_id[:2] + '/' + receipt_id + '.json',
                     'priority/%/' + receipt_id[:2] + '/' + receipt_id + '.json'))]:
                db.execute('DELETE FROM side_auxiliary WHERE scope=? AND name=?', (scope, name))
            archived += 1
        if archived:
            db.execute('UPDATE side_mailboxes SET revision=revision+1 WHERE scope=?', (scope,))
    return {'archived': archived, 'skipped': skipped}


def purge_tombstones(db_path, *, now, max_age_seconds, dry_run=False):
    """Report old fences, but retain them without a verified source replay frontier.

    Archive age is not evidence that an upstream source cannot replay an event.
    Until source-specific cursor/replay proofs are implemented, deleting these
    fences could start a second actor/send for a previously completed request.
    """
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_tombstones'):
            return {'tombstones': 0, 'protected_replay_frontier_unknown': 0}
        count = db.execute('SELECT COUNT(*) FROM side_tombstones WHERE archived_at < ?',
                           (now - max_age_seconds,)).fetchone()[0]
        return {'tombstones': 0, 'protected_replay_frontier_unknown': int(count)}


def sessions(state_dir):
    db_path = Path(state_dir).resolve() / 'work-state.db'
    with _tx(db_path) as db:
        if db is not None and _table_exists(db, 'side_mailboxes'):
            return [row[0] for row in db.execute('SELECT session_id FROM side_mailboxes WHERE session_id!="" ORDER BY scope')]
    return []


def mailbox_digests(state_dir):
    """Return {scope_digest: (session_id, last_modified_seconds)} for all SQLite mailboxes."""
    db_path = Path(state_dir).resolve() / 'work-state.db'
    out = {}
    with _tx(db_path) as db:
        if db is None or not _table_exists(db, 'side_mailboxes'):
            return out
        has_receipts = _table_exists(db, 'side_receipts')
        for scope, sid in db.execute('SELECT scope,session_id FROM side_mailboxes'):
            last_ns = 0
            if has_receipts:
                row = db.execute('SELECT MAX(modified_ns) FROM side_receipts WHERE scope=?', (scope,)).fetchone()
                if row and row[0]:
                    last_ns = int(row[0])
            out[scope] = (sid or None, last_ns / 1e9 if last_ns else 0.0)
    return out


def migrate(inbox, *, writers_quiesced=False):
    """Atomic validated import and authority flip; caller must fence old writers.

    Source files stay untouched. This low-level primitive is not exposed as
    proof of writer quiescence; the migration coordinator supplies that proof.
    """
    if not writers_quiesced:
        raise WorkPlanError('migration_blocked: Side legacy writers must be quiesced before import; source preserved')
    if enabled(inbox.path):
        return {'status': 'already', 'scope': inbox.directory.name}
    from .durable_file_lock import exclusive_file_lock
    sources = []
    db_path, scope, _ = location(inbox.path)
    if inbox.directory.is_dir():
        # Legacy initialization takes inbox.path's lock itself; never nest that
        # non-reentrant cross-process lock under the import lock.
        inbox._migrate()
        with exclusive_file_lock(inbox.path):
            if enabled(inbox.path):
                return {'status': 'already', 'scope': inbox.directory.name}
            for path in sorted(inbox.directory.rglob('*.json')):
                relative = path.relative_to(inbox.directory).as_posix()
                if path.is_symlink():
                    raise WorkStateUnavailable('side migration symbolic link source; original preserved')
                if relative == 'inbox.json' or relative.startswith('locks/') or relative.endswith('.lock.json'):
                    continue
                valid = (_receipt_key(relative) or relative in AUXILIARY_NAMES
                         or relative.startswith(('sources/', 'ack-pending/', 'priority/'))
                         or (relative.startswith('corrupt-fences/') and relative.count('/') == 1
                             and len(path.stem) == 64
                             and all(ch in '0123456789abcdef' for ch in path.stem)))
                if not valid:
                    raise WorkPlanError('migration_blocked: unrecognized Side state file ' + relative)
                raw = path.read_bytes()
                row = _decode(raw)
                receipt = _receipt_key(relative)
                if receipt:
                    inbox._validate(receipt[1], row)
                sources.append((path, relative, raw, row, path.stat().st_mtime_ns))
            return _commit_migration(db_path, scope, inbox.session_id, sources)
    return _commit_migration(db_path, scope, inbox.session_id, sources)


def _commit_migration(db_path, scope, session_id, sources):
    with _tx(db_path, write=True) as db:
        _schema(db)
        existing = db.execute(
            'SELECT value FROM work_storage_meta WHERE key=?',
            ('store_sqlite:side_inbox:' + scope,),
        ).fetchone()
        if existing and existing[0] == '1':
            return {'status': 'already', 'scope': scope}
        if db.execute('SELECT 1 FROM side_mailboxes WHERE scope=?', (scope,)).fetchone():
            raise WorkPlanError('migration_blocked: Side database scope exists without authority; source preserved')
        db.execute('INSERT INTO side_mailboxes VALUES(?,?,0)', (scope, session_id))
        # Receipt wins over a leftover pending file exactly as legacy _load.
        committed = {relative.split('/')[-1][:-5] for _, relative, _, _, _ in sources
                     if relative.startswith('receipts/')}
        imported = 0
        for path, relative, raw, row, stamp in sources:
            if relative.startswith('pending/') and path.stem in committed:
                continue
            _put(db, scope, relative, row, modified_ns=stamp, session_id=session_id)
            imported += 1
            db.execute(
                'INSERT INTO work_import_audit(store_name,scope_key,source_name,sha256,record_count,status,imported_at) '
                'VALUES(?,?,?,?,1,?,?)',
                ('side_inbox', scope, relative, hashlib.sha256(raw).hexdigest(), 'imported', time.time()),
            )
        # Recheck bytes before authority commits; errors roll back all rows.
        for path, _, raw, _, _ in sources:
            if path.read_bytes() != raw:
                raise WorkPlanError('migration_blocked: Side source changed during import; retry after quiescence')
        check = db.execute('PRAGMA quick_check').fetchone()[0]
        if check != 'ok':
            raise WorkStateUnavailable('side migration SQLite integrity failed; original preserved')
        db.execute(
            'INSERT INTO work_storage_meta(key,value) VALUES(?,?) '
            'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            ('store_sqlite:side_inbox:' + scope, '1'),
        )
    return {'status': 'migrated', 'scope': scope, 'records': imported, 'source_preserved': True}


# Every side state file a build has written, so migration recognizes an older
# inbox (checker-active.json and turn_investigation-active.json are no longer
# written).
AUXILIARY_NAMES = frozenset({
    'mailbox-v2.json', 'quarantine-index.json', 'checker-admission.json',
    'decision-cursor.json', 'checker-active.json', 'gate_check-active.json',
    'turn_investigation-active.json', 'claim-lane.json', 'drain-cursor.json',
    'notices-pending.json', 'notices-issuing.json', 'forwards-pending.json',
    'forward-backfill-cursor.json',
})
