"""Shared Work/Side storage management application, independent of UI transport.

Database targets are derived from the current workspace and device roots;
callers cannot supply arbitrary database paths. Read actions never create state.
Every write action requires an explicit confirmation from its surface.
"""
from __future__ import annotations

from pathlib import Path
import re
from . import work_sqlite_store as storage
from .side_redaction import redact_text
from .work_storage_errors import StorageRequestError

READ_ACTIONS = ('status', 'integrity', 'policy', 'backups', 'archives', 'archive-get',
                'maintenance-preview', 'migration-preview', 'repair-preview')
WRITE_ACTIONS = ('maintenance-apply', 'policy-update', 'checkpoint', 'reclaim', 'backup', 'migration-apply',
                 'repair-apply')

_SECRET_KEY = re.compile(r'(?i)(api[_-]?key|token|secret|password|passwd|authorization|cookie|credential|private[_-]?key)')
_SIDE_INTERNAL_FIELDS = frozenset(('route', 'processing', 'source_context', 'context_preview', 'outbox'))


def _redact_archive_value(value, *, string_limit=4000, max_items=50, depth=0):
    if isinstance(value, str):
        text = redact_text(value)
        return text if len(text) <= string_limit else text[:string_limit - 1] + '…'
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if depth >= 8:
        return '‹nested›'
    if isinstance(value, (list, tuple)):
        return [_redact_archive_value(item, string_limit=string_limit, max_items=max_items, depth=depth + 1)
                for item in list(value)[:max_items]]
    if isinstance(value, dict):
        items = list(value.items())[:max_items * 2]
        return {str(k)[:200]: _redact_archive_value(v, string_limit=string_limit, max_items=max_items, depth=depth + 1)
                for k, v in items if not _SECRET_KEY.search(str(k))}
    return _redact_archive_value(str(value), string_limit=string_limit, max_items=max_items, depth=depth + 1)


def _redact_archive_body(store_name, body):
    if store_name == 'side_receipts' and isinstance(body, dict):
        body = {k: v for k, v in body.items() if k not in _SIDE_INTERNAL_FIELDS}
    return _redact_archive_value(body)


class WorkStorageApplication:
    def __init__(self, state_dir, config_dir):
        self.state_dir = Path(state_dir).resolve()
        self.config_dir = Path(config_dir).resolve()

    def targets(self, target='all'):
        paths = {'workspace': storage.workspace_db_path(self.state_dir),
                 'device': storage.device_db_path(self.config_dir)}
        if target == 'all':
            return paths
        if target not in paths:
            raise StorageRequestError('storage target must be workspace, device, or all; use status to inspect targets')
        return {target: paths[target]}

    def execute(self, action='status', *, target='all', options=None, confirmed=False, scope_identity=None):
        """``scope_identity`` is the caller's conversation (REST/MCP/ctl); archived
        bodies are then limited to that conversation's own records. The local
        prelaunch menu passes None and acts as the workspace operator."""
        from .work_parallel_primitives import (WorkParallelConflict, WorkParallelError,
                                               WorkParallelStateUnavailable)
        options = options or {}
        self._scope_identity = scope_identity
        if action not in READ_ACTIONS + WRITE_ACTIONS:
            raise StorageRequestError('unknown storage action; available: ' + ', '.join(READ_ACTIONS + WRITE_ACTIONS))
        if action in WRITE_ACTIONS and confirmed is not True:
            raise StorageRequestError('storage ' + action + ' changes stored state; run maintenance-preview or status '
                                      'first, then repeat with confirmed=true (ctl: --confirm)')
        try:
            return self._execute(action, target, options)
        except (WorkParallelConflict, WorkParallelStateUnavailable):
            raise
        except WorkParallelError as exc:
            # An invalid option (policy range, checkpoint mode): same message,
            # storage-specific recovery guidance.
            raise StorageRequestError(str(exc)) from exc

    def _execute(self, action, target, options):
        if action in ('repair-preview', 'repair-apply'):
            from .work_storage_recovery import run
            return {'action': action, 'target': target, 'results': {'workspace': run(
                self.state_dir, self.config_dir, target=target, options=options,
                scope_identity=getattr(self, '_scope_identity', None), apply=action == 'repair-apply')}}
        if action in ('migration-preview', 'migration-apply'):
            import os
            from .work_storage_migration import migrate_all
            # This identity is server-derived, never an option a caller can use
            # to hide a different live writer from migration diagnostics.
            current = os.getpid()
            return {'action': action, 'target': 'all',
                    'results': migrate_all(self.state_dir, self.config_dir, current_pid=current,
                                           dry_run=action == 'migration-preview')}
        if action in ('maintenance-preview', 'maintenance-apply'):
            from .work_storage_maintenance import run
            return {'action': action, 'target': 'all',
                    'results': run(self.state_dir, self.config_dir, dry_run=action == 'maintenance-preview')}
        paths = self.targets(target)
        results = {}
        for name, path in paths.items():
            if action == 'status':
                results[name] = storage.stats(path)
            elif action == 'integrity':
                results[name] = storage.integrity_check(path)
            elif action == 'policy':
                results[name] = storage.read_policy(path)
            elif action == 'policy-update':
                results[name] = storage.write_policy(path, options.get('patch') or {})
            elif action == 'checkpoint':
                results[name] = storage.checkpoint(path, mode=options.get('mode', 'PASSIVE'))
            elif action == 'reclaim':
                full = options.get('full_vacuum', False)
                if type(full) is not bool:
                    raise StorageRequestError('full_vacuum must be a boolean; omit it for incremental reclaim')
                results[name] = storage.reclaim(path, full_vacuum=full)
            elif action == 'backups':
                results[name] = storage.list_backups(self._backup_root(name))
            elif action == 'archives':
                store_name = options.get('store_name')
                scope_key = options.get('scope_key')
                query = options.get('query')
                limit = options.get('limit', 25)
                if store_name is not None and (not isinstance(store_name, str) or len(store_name) > 120):
                    raise StorageRequestError('archives store_name must be a short string')
                if scope_key is not None and (not isinstance(scope_key, str) or len(scope_key) > 200):
                    raise StorageRequestError('archives scope_key must be a short string')
                if query is not None and (not isinstance(query, str) or len(query) > 200):
                    raise StorageRequestError('archives query must be a string up to 200 characters')
                if type(limit) is not int or not (1 <= limit <= 100):
                    raise StorageRequestError('archives limit must be an integer between 1 and 100')
                own = self._own_scope()
                if own is not None and name == 'workspace':
                    if scope_key is not None and scope_key != own:
                        raise StorageRequestError('archives scope_key must be this conversation\'s own scope; '
                                                  'omit scope_key to list this conversation\'s archived records')
                    scope_key = own
                rows = storage.list_archive_summaries(
                    path, scope_key=scope_key, store_name=store_name, query=query, limit=limit)
                results[name] = {'count': len(rows), 'items': rows}
            elif action == 'archive-get':
                if target == 'all':
                    raise StorageRequestError('archive-get requires target workspace or device (not all); '
                                              'run archives first to see which database holds the archive_id')
                archive_id = options.get('archive_id')
                if type(archive_id) is not int or archive_id < 1:
                    raise StorageRequestError('archive-get requires a positive integer options.archive_id; '
                                              'run archives first to list valid ids')
                row = storage.get_archive(path, archive_id)
                if row is None:
                    raise StorageRequestError(f'archive_id {archive_id} not found in {name}; '
                                              'run archives to list available archived records')
                own = self._own_scope()
                if own is not None and row['scope_key'] != own:
                    raise StorageRequestError(
                        f'archive_id {archive_id} belongs to another conversation or to device-wide history; '
                        'a conversation reads only its own archived records (run archives without scope_key). '
                        'Device-wide history is readable from the local prelaunch menu storage rows.')
                results[name] = {
                    'archive_id': row['archive_id'],
                    'store_name': row['store_name'],
                    'scope_key': row['scope_key'],
                    'record_key': row['record_key'],
                    'archived_at': row['archived_at'],
                    'terminal_at': row['terminal_at'],
                    'reason': row['reason'],
                    'body': _redact_archive_body(row['store_name'], row['body']),
                }
            elif action == 'backup':
                if not path.is_file():
                    results[name] = {'exists': False, 'created': False}
                else:
                    policy = storage.read_policy(path)
                    results[name] = storage.backup_databases([path], self._backup_root(name),
                        keep=policy['backup_keep_count'], max_age_days=policy['backup_max_age_days'])
        return {'action': action, 'target': target, 'results': results}

    def _own_scope(self):
        identity = getattr(self, '_scope_identity', None)
        if identity is None:
            return None
        import hashlib
        return hashlib.sha256(str(identity).encode()).hexdigest()

    def _backup_root(self, name):
        root = self.state_dir if name == 'workspace' else self.config_dir
        return root / 'work-storage-backups' / name
