"""Read-only projection of observations written by the native Work host.

This is evidence of a CLI read, not permission or router health. Missing,
corrupt, expired or dead-launcher observations are never called available.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

MAX_AGE = 90
MAX_BYTES = 8192
STAGES = frozenset(('loaded', 'snapshot-ok', 'disabled', 'router-timeout',
                    'router-disconnected', 'router-auth', 'router-call', 'router-error',
                    'snapshot-parse', 'snapshot-paged', 'snapshot-schema', 'unknown',
                    'pane-opened', 'pane-unplaced', 'pane-error', 'pane-no-snapshot'))
PANE_STAGES = frozenset(stage for stage in STAGES if stage.startswith('pane-'))


def _attached(identity, launcher_pid, nonce, state_dir=None):
    """Whether the router-verified process attachment names this observation."""
    try:
        from .work_parallel_attachments import WorkParallelAttachments, liveness
        # Do not import runtime_paths here: its router-port selection can fail
        # while the router is hung, precisely when offline health is needed.
        root = Path(state_dir)
        config = root.parent.parent if root.parent.name == 'workspaces' else root
        from .work_ledger_location import ledger_path
        rows = WorkParallelAttachments.beside(ledger_path(config, root)).read()['attachments']
        row = rows.get(nonce)
        # One launcher runs one CLI child at a time. A newer attachment under
        # that launcher invalidates the prior child's observation immediately.
        return (row is not None and row['conversation'] == identity and row['launcher_pid'] == launcher_pid
                and liveness(row) == 'live'
                and not any(other['launcher_pid'] == launcher_pid and other['attached_at'] > row['attached_at']
                            for other in rows.values()))
    except Exception:
        return False


def public_view(state_dir, identity, *, now=None, process_alive=None, attached=None):
    """No board/ledger/MCP reads; callable by ctl while the router is down."""
    unknown = {'state': 'unknown', 'reason': 'not_reported', 'max_age_seconds': MAX_AGE,
               'snapshot_available': False, 'pane_observed': False}
    if not isinstance(identity, str) or not identity.startswith('claude:'):
        return unknown
    path = Path(state_dir) / 'work-mode-health' / (hashlib.sha256(identity.encode()).hexdigest() + '.json')
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('oversized')
        row = json.loads(raw)
        if (not isinstance(row, dict) or row.get('schema') != 1 or row.get('session_id') != identity
                or row.get('stage') not in STAGES or type(row.get('launcher_pid')) is not int
                or row['launcher_pid'] <= 0 or not isinstance(row.get('process_nonce'), str)
                or re.fullmatch(r'[0-9a-f]{32}', row['process_nonce']) is None):
            raise ValueError('invalid observation')
        stamp = row.get('observed_at')
        if type(stamp) not in (int, float) or not math.isfinite(stamp):
            raise ValueError('invalid timestamp')
        clock = time.time() if now is None else now
        for key in ('snapshot_at', 'pane_at', 'loaded_at', 'last_snapshot_success_at', 'last_failure_at'):
            value = row.get(key)
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)
                                      or value < 0 or value > stamp + 5):
                raise ValueError('invalid history timestamp')
        for key in ('snapshot_version', 'duration_ms'):
            value = row.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError('invalid measurement')
        if row.get('snapshot_stage') is not None and row['snapshot_stage'] not in STAGES:
            raise ValueError('invalid snapshot stage')
        if row.get('pane_stage') is not None and row['pane_stage'] not in PANE_STAGES:
            raise ValueError('invalid pane stage')
        age = clock - stamp
        if process_alive is None:
            from .process_control import pid_is_running
            process_alive = pid_is_running
        alive = process_alive(row['launcher_pid'])
        verified = (attached(identity, row['launcher_pid'], row['process_nonce']) if attached
                    else _attached(identity, row['launcher_pid'], row['process_nonce'], state_dir))
        reason = ('expired' if age > MAX_AGE or age < -5 else 'launcher_gone' if not alive
                  else 'unverified_process' if not verified else '')
        stage = row['stage']
        snapshot_stage = row.get('snapshot_stage', stage if not stage.startswith('pane-') else None)
        pane_stage = row.get('pane_stage', stage if stage.startswith('pane-') else None)
        snapshot_at = stamp if row.get('snapshot_at') is None else row['snapshot_at']
        pane_at = stamp if row.get('pane_at') is None else row['pane_at']
        snapshot_ok = snapshot_stage == 'snapshot-ok' and -5 <= clock - snapshot_at <= MAX_AGE
        pane_ok = pane_stage == 'pane-opened' and -5 <= clock - pane_at <= MAX_AGE
        pane_failed = (pane_stage in PANE_STAGES and pane_stage != 'pane-opened'
                       and -5 <= clock - pane_at <= MAX_AGE)
        state = ('unknown' if reason or stage == 'loaded' else 'disabled' if snapshot_stage == 'disabled'
                 else 'unavailable' if pane_failed else 'available' if snapshot_ok and pane_ok
                 else 'unknown' if snapshot_ok or snapshot_stage is None else 'unavailable')
        observed_reason = (pane_stage if pane_failed
                           else snapshot_stage if snapshot_stage and snapshot_stage != 'snapshot-ok'
                           else stage)
        return {**unknown, 'state': state, 'reason': reason or observed_reason, 'stage': stage,
                'mode_loaded': True, 'observed_at': stamp, 'age_seconds': max(0, round(age, 2)),
                'launcher_pid': row['launcher_pid'], 'launcher_alive': bool(alive),
                'snapshot_available': not reason and snapshot_ok,
                'pane_observed': not reason and pane_ok,
                'snapshot_stage': snapshot_stage, 'pane_stage': pane_stage,
                'snapshot_at': row.get('snapshot_at'), 'pane_at': row.get('pane_at'),
                'loaded_at': row.get('loaded_at'),
                'last_snapshot_success_at': row.get('last_snapshot_success_at'),
                'last_failure_stage': row.get('last_failure_stage'),
                'last_failure_at': row.get('last_failure_at'),
                'snapshot_version': row.get('snapshot_version'),
                'duration_ms': row.get('duration_ms'), 'source': 'native_work_host',
                'process_identity_verified': bool(verified),
                'evidence_scope': 'recent_observation_from_router_attached_live_process'}
    except FileNotFoundError:
        return unknown
    except (OSError, ValueError, TypeError, KeyError):
        return {**unknown, 'reason': 'observation_unreadable'}
