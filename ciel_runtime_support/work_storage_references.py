"""Conservative archive dependency scan executed within the purge transaction.

References can occur in nested workflow/receipt payloads. Match exact archive
identities rather than guessing that only a particular field can hold one.
A missing/unreadable authority is an error, never an empty reference graph.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import work_sqlite_store as storage
from .work_parallel_primitives import WorkParallelStateUnavailable


# Only these per-store markers retire the corresponding legacy authority.
# Unknown files remain fail-closed rather than guessing a store from its name.
_DEVICE_LEGACY_STORES = {
    'work-parallel-finalization.json': 'finalization',
    'work-parallel-stranded-v1.json': 'stranded',
    'work-parallel-coordination.json': 'coordination',
    'work-parallel-p0.json': 'p0',
    'work-parallel-recovery-v1.json': 'recovery',
    'work-parallel-native.json': 'native',
    'work-parallel-attachments-v1.json': 'attachments',
    'work-parallel-failures-v1.json': 'failures',
    'work-parallel-workspace-failures-v1.json': 'workspace_failures',
    'work-parallel-gate-presence-v1.json': 'gate_presence',
    'work-parallel-wait-boost-v1.json': 'wait_boost',
    'work-parallel-p0-outcomes.json': 'p0_outcomes',
    'work-parallel-review-delivery.json': 'review_delivery',
}


def _strings(value, found):
    if isinstance(value, str):
        found.add(value)
        if value.startswith('handoff:'):
            found.add(value[len('handoff:'):])
    elif isinstance(value, dict):
        for key, child in value.items():
            _strings(key, found)
            _strings(child, found)
    elif isinstance(value, list):
        for child in value:
            _strings(child, found)


def archive_dependencies(db, *, config_dir=None, workspace_dir=None):
    """All archive identities still named by any live authority or dedupe fence."""
    strings = set()
    for table in ('work_documents', 'work_records', 'leases', 'side_receipts', 'side_auxiliary'):
        if storage._table_exists(db, table):
            for (body,) in db.execute('SELECT body FROM ' + table):
                _strings(storage._decode(body), strings)
    if storage._table_exists(db, 'ledger'):
        for (body,) in db.execute('SELECT metadata FROM ledger'):
            _strings(storage._decode(body), strings)
    # Tombstones are self-contained replay fences; they do not require the
    # archived body to stay forever. Actual source/handoff references above do.

    if config_dir is not None:
        from .work_parallel import read_raw_json, MISSING_FILE
        # These legacy files are authority until their own migration flips.
        for path in Path(config_dir).glob('work-parallel*.json'):
            store = _DEVICE_LEGACY_STORES.get(path.name)
            if store and storage._table_exists(db, 'work_storage_meta'):
                authoritative = db.execute(
                    'SELECT 1 FROM work_storage_meta WHERE key=? AND value=?',
                    ('store_sqlite:' + store, '1')).fetchone()
                if authoritative:
                    continue  # SQLite references were scanned above, in this transaction.
            value = read_raw_json(path)
            if value is MISSING_FILE:
                continue
            if value is None:
                raise WorkParallelStateUnavailable('archive dependency source unreadable; history preserved')
            _strings(value, strings)
    if workspace_dir is not None:
        root = Path(workspace_dir)
        for path in (root / 'work-sessions').glob('*/work-plan.json'):
            marker = 'store_sqlite:board:' + path.parent.name
            authoritative = db.execute('SELECT 1 FROM work_storage_meta WHERE key=? AND value=?', (marker, '1')).fetchone()
            if authoritative:
                continue
            try:
                _strings(json.loads(path.read_bytes()), strings)
            except (OSError, ValueError) as exc:
                raise WorkParallelStateUnavailable('archive board reference unreadable; history preserved') from exc

    protected = set()
    if storage._table_exists(db, 'work_archives'):
        for store, scope, key in db.execute('SELECT store_name,scope_key,record_key FROM work_archives'):
            if key in strings:
                protected.add((store, scope, key))
    if storage._table_exists(db, 'leases_archive'):
        from .work_history_assets import asset_directory
        for key, scope in db.execute('SELECT id,scope FROM leases_archive'):
            keep = key in strings
            if config_dir is not None:
                try:
                    keep |= asset_directory(config_dir, {'scope': scope, 'id': key}).exists()
                except (OSError, ValueError):
                    keep = True
            if keep:
                protected.add(('leases', scope, key))
    return protected
