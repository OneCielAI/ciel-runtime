"""Reference-safe completed-history retention for SQLite Side mailboxes.

Completed receipts leave the live table by age OR count. Open outboxes,
main notices, pending reviews, handoff sources and active lanes are protected.
Archived bodies stay in work_archives until the archive policy removes them;
compact dedupe fences keep a replayed source event from running twice within
the archive horizon.
"""
from __future__ import annotations

import time

from .side_intake_inbox import SideIntakeInbox


def protected_receipts(inbox, board=None):
    protected = set()
    for name in ('notices-pending.json', 'forwards-pending.json'):
        value = inbox._read_file(inbox.directory / name) or {}
        protected.update(key for key in value.get('receipts') or [] if isinstance(key, str))
    issuing = (inbox._read_file(inbox.directory / 'notices-issuing.json') or {}).get('issuing') or {}
    protected.update(key for key in issuing if isinstance(key, str))
    for name in ('gate_check-active.json', 'turn_investigation-active.json', 'checker-active.json'):
        value = (inbox._read_file(inbox.directory / name) or {}).get('receipt_id')
        if isinstance(value, str):
            protected.add(value)
    from .side_sqlite_repository import entries
    for key, *_ in entries(inbox.path, area='pending'):
        row = inbox._load(key) or {}
        source = str(row.get('event_key') or '')
        if source.startswith('handoff:'):
            protected.add(source[len('handoff:'):])
    if isinstance(board, dict):
        for key, row in (board.get('side_reviews') or {}).items():
            if isinstance(row, dict) and row.get('state') == 'pending':
                protected.add(key)
    return frozenset(protected)


def _current_protected(db, inbox):
    """Workspace references, read from the same transaction as archive/delete."""
    from .work_sqlite_store import _table_exists, _decode
    from .work_plan_tree import WorkStateUnavailable
    found = set()

    def visit(value):
        if isinstance(value, str):
            if len(value) == 64:
                found.add(value)
            if value.startswith('handoff:'):
                found.add(value[len('handoff:'):])
        elif isinstance(value, dict):
            for key, child in value.items():
                visit(key)
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    # Metadata carries side_reviews/handoffs; indexed nodes may also hold refs.
    # Any exact receipt reference protects it (not just a guessed field list).
    for table in ('work_documents', 'work_records'):
        if _table_exists(db, table):
            for (body,) in db.execute('SELECT body FROM ' + table):
                visit(_decode(body))
    scope = inbox.directory.name
    for (name, body) in db.execute('SELECT name,body FROM side_auxiliary WHERE scope=?', (scope,)):
        if not name.startswith(('priority/', 'ack-pending/')):
            visit(_decode(body))
    for (body,) in db.execute("SELECT body FROM side_receipts WHERE scope=? AND area='pending'", (scope,)):
        visit(_decode(body))
    # Legacy board files are still authoritative until their own marker flips.
    # A migrated board's original JSON must not override current references.
    from .work_sqlite_store import is_sqlite_authoritative
    for path in (inbox.directory.parent.parent / 'work-sessions').glob('*/work-plan.json'):
        if is_sqlite_authoritative(inbox.directory.parent.parent / 'work-state.db', 'board:' + path.parent.name):
            continue
        try:
            import json
            visit(json.loads(path.read_bytes()))
        except (OSError, ValueError) as exc:
            raise WorkStateUnavailable('retention reference scan unavailable; records preserved') from exc
    return found


def run(state_dir, identity, policy, *, board=None, now=None, dry_run=True):
    """Preview or apply one mailbox's completed-history retention."""
    from .side_sqlite_repository import archive_receipts, retention_plan
    inbox = SideIntakeInbox(state_dir, identity)
    if not inbox._sqlite_enabled():
        return {'session_id': identity, 'storage': 'legacy_json', 'archived': 0, 'candidates': 0,
                'reason': 'mailbox not migrated; legacy files are not pruned'}
    stamp = time.time() if now is None else now
    protected = protected_receipts(inbox, board)
    plan = retention_plan(inbox.path, now=stamp,
                          max_age_seconds=int(policy['completed_max_age_days']) * 86400,
                          max_count=int(policy['completed_max_count_per_store']), protected=protected)
    result = {'session_id': identity, 'storage': 'sqlite', 'completed': plan['completed'],
              'candidates': len(plan['candidates']), 'blocked': plan['blocked'],
              'protected_references': len(protected), 'dry_run': dry_run}
    if not dry_run and plan['candidates']:
        result.update(archive_receipts(inbox.path, plan['candidates'], now=stamp,
                                       protected=protected, expected_versions=plan['versions'],
                                       current_protected=lambda db: _current_protected(db, inbox)))
    return result
