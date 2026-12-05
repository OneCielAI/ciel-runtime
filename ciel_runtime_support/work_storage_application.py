"""Shared Work/Side storage management application, independent of UI transport.

Database targets are derived from the current workspace and device roots;
callers cannot supply arbitrary database paths. Read actions never create state.
Every write action requires an explicit confirmation from its surface.
"""
from __future__ import annotations

from pathlib import Path
from . import work_sqlite_store as storage
from .work_plan_tree import WorkPlanError

READ_ACTIONS = ('status', 'integrity', 'policy', 'backups', 'maintenance-preview', 'migration-preview')
WRITE_ACTIONS = ('maintenance-apply', 'policy-update', 'checkpoint', 'reclaim', 'backup', 'migration-apply')


class StorageRequestError(WorkPlanError):
    """A storage request was refused before anything changed (diagnostic family 'storage')."""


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

    def execute(self, action='status', *, target='all', options=None, confirmed=False):
        from .work_parallel_primitives import (WorkParallelConflict, WorkParallelError,
                                               WorkParallelStateUnavailable)
        options = options or {}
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
            elif action == 'backup':
                if not path.is_file():
                    results[name] = {'exists': False, 'created': False}
                else:
                    policy = storage.read_policy(path)
                    results[name] = storage.backup_databases([path], self._backup_root(name),
                        keep=policy['backup_keep_count'], max_age_days=policy['backup_max_age_days'])
        return {'action': action, 'target': target, 'results': results}

    def _backup_root(self, name):
        root = self.state_dir if name == 'workspace' else self.config_dir
        return root / 'work-storage-backups' / name
