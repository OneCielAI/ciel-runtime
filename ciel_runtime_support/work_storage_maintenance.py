"""Bounded growth for Work/Side SQLite: completed-history retention plus space reclaim.

Preview first; apply rechecks every row inside its write transaction. Open,
undecided, referenced and uncertain-delivery state is never removed. Real
artifacts (worktree bundles, transcripts) are not deleted here; an archived
lease that still owns such an asset directory is protected.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import work_sqlite_store as storage


def _protected_leases(config_dir: Path) -> set[tuple[str, str, str]]:
    db_path = storage.device_db_path(config_dir)
    protected = set()
    with storage.transaction(db_path) as db:
        if db is None or not storage._table_exists(db, 'leases_archive'):
            return protected
        from .work_history_assets import asset_directory
        for lease_id, scope in db.execute('SELECT id,scope FROM leases_archive'):
            try:
                if asset_directory(config_dir, {'scope': scope, 'id': lease_id}).exists():
                    protected.add(('leases', scope, lease_id))
            except (OSError, ValueError):
                protected.add(('leases', scope, lease_id))
    return protected


def _board_for(state_dir, identity):
    try:
        from .work_plan_store import session_work_plan_store
        return session_work_plan_store(state_dir, identity).read_snapshot()
    except (OSError, ValueError):
        # An unreadable board can hide a pending side review: the caller then
        # skips that mailbox instead of archiving its receipts.
        return None


def run(state_dir, config_dir, *, dry_run=True, now=None, config=None):
    from .side_retention import run as side_run
    from .side_sqlite_repository import purge_tombstones, sessions
    from .work_worktree_retention import sweep_completed_worktrees
    stamp = time.time() if now is None else now
    workspace_db = storage.workspace_db_path(state_dir)
    device_db = storage.device_db_path(config_dir)
    result = {'dry_run': dry_run, 'side': [], 'archives': {}, 'tombstones': {}, 'space': {},
              'worktrees': sweep_completed_worktrees(state_dir, config_dir, config=config, dry_run=dry_run, now=stamp)}
    policy = storage.read_policy(workspace_db)
    for identity in sessions(state_dir):
        board = _board_for(state_dir, identity)
        if board is None:
            result['side'].append({'session_id': identity, 'skipped': 'board_unreadable'})
            continue
        result['side'].append(side_run(state_dir, identity, policy, board=board, now=stamp, dry_run=dry_run))
    horizon = int(policy['archive_max_age_days']) * 86400
    result['tombstones'] = purge_tombstones(workspace_db, now=stamp, max_age_seconds=horizon, dry_run=dry_run)
    for name, db_path, protected in (('workspace', workspace_db, set()),
                                     ('device', device_db, _protected_leases(Path(config_dir)))):
        if not db_path.is_file():
            continue
        db_policy = storage.read_policy(db_path)
        from .work_storage_references import archive_dependencies
        def scan(db, name=name):
            return archive_dependencies(db, config_dir=config_dir if name == 'device' else None,
                                        workspace_dir=state_dir if name == 'workspace' else None)
        result['archives'][name] = storage.purge_archives(
            db_path, now=stamp, max_age_days=db_policy['archive_max_age_days'],
            max_count=db_policy['archive_max_count'], dry_run=dry_run, protected_keys=protected,
            dependency_scan=scan)
        if not dry_run:
            stats = storage.stats(db_path)
            space = {'wal_bytes_before': stats['wal_bytes'], 'freelist_bytes_before': stats['freelist_bytes']}
            if stats['wal_bytes'] >= db_policy['wal_checkpoint_threshold_bytes']:
                space['checkpoint'] = storage.checkpoint(db_path, mode='PASSIVE')
            if stats['auto_vacuum'] == 2 and stats['freelist_count']:
                space['reclaim'] = storage.reclaim(db_path)
            elif stats['freelist_count']:
                space['full_vacuum_required'] = True
            result['space'][name] = space
    return result
