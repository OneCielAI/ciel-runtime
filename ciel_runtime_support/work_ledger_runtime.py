"""Router lifecycle and CLI entry points for Work ledger storage."""
import json
import sys
from pathlib import Path

from .work_ledger_location import device_dir, ledger_path, split_from_device
from .work_parallel import WorkParallelStore
from .work_parallel_receipts import coordination_store
from .work_parallel_sqlite import sqlite_path_for


def cli_migrate(config_dir, *, unisolated) -> int:
    """Move this workspace's Work ledger JSON to SQLite (idempotent)."""
    if unisolated:
        print('ciel-runtimectl migrate-work-ledger: test isolation required', file=sys.stderr)
        return 1
    try:
        store = WorkParallelStore(ledger_path(config_dir))
        status = store.migrate_storage()
        doc = store.read()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'ciel-runtimectl migrate-work-ledger: {exc}', file=sys.stderr)
        return 1
    print(json.dumps({"status": status, "leases": len(doc["leases"]), "version": doc["version"]}))
    return 0


def archived_lease_view(store, identity, *, item_id=None, lease_id=None, limit=50):
    """Bounded history metadata for an authenticated conversation."""
    if not identity:
        raise ValueError('current conversation identity required')
    from .work_history_assets import asset_directory
    from .work_parallel_workspace import WorkspaceError, _plain

    rows = store.archived_leases(scope=identity, item_id=item_id, lease_id=lease_id, limit=limit)
    items = []
    for row in rows:
        lease = row['lease']
        try:
            directory = asset_directory(device_dir(store.path), lease)
            assets = {kind: _plain(directory / filename).is_file() for kind, filename in (
                ('worktree_bundle', 'worktree.bundle'), ('transcript_copy', 'transcript.jsonl'))}
        except (OSError, WorkspaceError):
            assets = {'worktree_bundle': False, 'transcript_copy': False}
        items.append({'archived_at': row['archived_at'], 'assets': assets,
                      **{key: lease.get(key) for key in ('id', 'item_id', 'priority', 'state', 'created_at', 'artifact')}})
    return {'session_id': identity, 'items': items}


def _scoped_lease(store, identity, lease_id, *, include_archived):
    if not identity or not isinstance(lease_id, str) or not 1 <= len(lease_id) <= 200:
        raise ValueError('exact conversation and lease ID required')
    lease = store.read()['leases'].get(lease_id)
    if lease is None and include_archived:
        archived = store.archived_leases(scope=identity, lease_id=lease_id, limit=1)
        lease = archived[0]['lease'] if archived else None
    if not lease or lease['scope'] != identity:
        raise ValueError('lease not found in this conversation')
    return lease


def local_history_assets(store, identity, lease_id):
    """Resolve backing files for local CLI access, not for browser or model output."""
    from .work_history_assets import asset_directory
    from .work_parallel_workspace import _plain

    lease = _scoped_lease(store, identity, lease_id, include_archived=True)
    directory = asset_directory(device_dir(store.path), lease)
    paths = {kind: _plain(directory / filename) for kind, filename in (
        ('worktree_bundle', 'worktree.bundle'), ('transcript_copy', 'transcript.jsonl'))}
    return {'lease_id': lease_id, 'item_id': lease['item_id'], 'assets': {
        kind: str(path) if path.is_file() else None for kind, path in paths.items()}}


def worktree_refs(store, identity, lease_id, **changes):
    """Resolve the worktree from a scoped lease, never from a caller path."""
    from .work_parallel_workspace import workspace_references

    lease = _scoped_lease(store, identity, lease_id, include_archived=not changes)
    if not lease.get('workspace'):
        raise ValueError('no verified worktree binding for this conversation and lease')
    return {'lease_id': lease_id, **workspace_references(lease['workspace']['repo'], lease_id,
                                                         config_dir=device_dir(store.path), **changes)}


def expire(config_dir, now: float) -> int:
    store = WorkParallelStore(ledger_path(config_dir))
    if not sqlite_path_for(store.path).exists():
        return 0
    receipts = coordination_store(store)
    receipts.expire_history(now=now, expected_version=receipts.read()['version'])
    return store.expire_terminal_history(now=now, expected_version=store.read()['version'])


def migrate_on_start(config_dir, router_log) -> None:
    """Give this workspace its own Work ledger, in SQLite, before the router starts."""
    try:
        split_from_device(config_dir, log=router_log)
    except Exception as exc:  # noqa: BLE001 - the router still starts on the device ledger
        router_log("ERROR", f"work_ledger_split_failed error={type(exc).__name__}: {exc}")
    try:
        status = WorkParallelStore(ledger_path(config_dir)).migrate_storage()
        if status != "already":
            router_log("INFO", f"work_ledger_migrated storage=sqlite status={status}")
    except (OSError, ValueError) as exc:
        router_log("ERROR", f"work_ledger_migration_failed error={type(exc).__name__}: {exc}")
