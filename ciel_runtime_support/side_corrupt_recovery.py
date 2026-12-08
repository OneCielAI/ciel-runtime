"""Person-confirmed isolation of invalid Side receipts, keeping exact evidence."""
from __future__ import annotations
import hashlib
import os
import time

from .work_plan_tree import WorkStateUnavailable


def fenced(inbox, key):
    """Permanent fence is independent of the bounded, optional skip index."""
    if inbox._sqlite_enabled():
        from .side_sqlite_repository import tombstone
        row = tombstone(inbox.path, key)
        if row and str(row.get('digest', '')).startswith('corrupt:'):
            return True
        if inbox._exists_file(inbox.directory / 'corrupt-fences' / (key + '.json')):
            return True
    # Keep legacy fences effective after JSON -> SQLite authority migration.
    # Existence alone is sufficient: even a damaged fence must fail closed.
    return (inbox.directory / 'corrupt-fences' / (key + '.json')).exists()


def _archive_json(inbox, key, path):
    raw = path.read_bytes()
    directory = inbox.directory / 'corrupt-archive'
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (key + '-' + hashlib.sha256(raw).hexdigest() + '.raw')
    if target.exists():
        if target.read_bytes() != raw:
            raise OSError('corrupt archive conflicts; source preserved')
    else:
        # Exclusive create; fsync before any source removal.
        with target.open('xb') as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    return target


def quarantine(inbox, key):
    """Caller holds this exact receipt's existing lock. No valid receipt is changed."""
    try:
        inbox._load(key)
    except WorkStateUnavailable:
        pass
    else:
        return False
    if inbox._sqlite_enabled():
        from .side_sqlite_repository import _tx, location
        db_path, scope, _ = location(inbox.path)
        with _tx(db_path, write=True) as db:
            stored = db.execute('SELECT area,body FROM side_receipts WHERE scope=? AND receipt_id=?',
                                (scope, key)).fetchone()
            if stored is None:
                return False
            db.execute('''CREATE TABLE IF NOT EXISTS side_corrupt_archive (
                scope TEXT NOT NULL, receipt_id TEXT NOT NULL, digest TEXT NOT NULL,
                area TEXT NOT NULL, body TEXT NOT NULL, archived_at REAL NOT NULL,
                PRIMARY KEY(scope,receipt_id,digest))''')
            digest = hashlib.sha256(stored[1].encode('utf-8')).hexdigest()
            db.execute('INSERT OR IGNORE INTO side_corrupt_archive VALUES(?,?,?,?,?,?)',
                       (scope, key, digest, stored[0], stored[1], time.time()))
            # The same transaction adds a durable replay fence before removing
            # the unparsable body from active scans. Unknown content is not replayed.
            db.execute('INSERT OR REPLACE INTO side_tombstones VALUES(?,?,?,?,?,?)',
                       (scope, key, 'corrupt:' + digest, 'quarantined', None, time.time()))
            db.execute('DELETE FROM side_receipts WHERE scope=? AND receipt_id=?', (scope, key))
            db.execute('UPDATE side_mailboxes SET revision=revision+1 WHERE scope=?', (scope,))
    else:
        paths = [path for area in ('receipts', 'pending')
                 if (path := inbox._event_path(area, key)).exists()]
        for path in paths:
            _archive_json(inbox, key, path)
        # Dedicated permanent fence, not the bounded optional skip index.
        # A damaged optimization index must never permit replay of unknown data.
        from .durable_json_file import save
        save(inbox.directory / 'corrupt-fences' / (key + '.json'),
             {'receipt_id': key, 'quarantined_at': time.time(), 'reason': 'corrupt_state'})
        inbox.mark_quarantined(key)
        for path in paths:
            path.unlink()
        inbox._touch_watermark(inbox.directory)
    inbox.mark_quarantined(key)
    inbox._clear_priority(key)
    return True
