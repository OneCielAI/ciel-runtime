"""Explicit, fenced Work/Side JSON-to-SQLite cutover for one workspace and device.

The coordinator never accepts a caller's word that old writers stopped. It
checks the device router registry for any other live router process and refuses
to migrate while one exists. A refused migration changes nothing and reports
each live router so an operator can stop it and retry.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable


def live_other_routers(config_dir: Path, *, current_pid: int | None,
                       process_identity: Callable[[int], str | None]) -> list[dict[str, Any]]:
    """Router instances whose process is not positively gone (unknown counts as live)."""
    rows = []
    base = Path(config_dir) / 'router-instances'
    try:
        instances = [path for path in base.iterdir() if path.is_dir()]
    except OSError:
        return rows
    for instance in instances:
        try:
            pid = int((instance / 'router.pid').read_text(encoding='utf-8').strip())
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            rows.append({'instance': instance.name, 'pid': None, 'state': 'unreadable'})
            continue
        if current_pid is not None and pid == current_pid:
            continue
        if process_identity(pid) != '':
            rows.append({'instance': instance.name, 'pid': pid, 'state': 'live_or_unknown'})
    return rows


def _side_sessions(state_dir: Path) -> list[str]:
    import hashlib
    identities = []
    root = state_dir / 'side-inboxes'
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in [*folder.glob('pending/*/*.json'), *folder.glob('receipts/*/*.json')][:50]:
            try:
                value = json.loads(path.read_text(encoding='utf-8')).get('session_id')
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(value, str) and hashlib.sha256(value.encode()).hexdigest() == folder.name:
                identities.append(value)
                break
    return identities


def migrate_all(state_dir, config_dir, *, current_pid=None, process_identity=None, dry_run=True):
    """Preview or run the complete Work/Side cutover; idempotent after success."""
    state_dir, config_dir = Path(state_dir), Path(config_dir)
    if process_identity is None:
        from .workspace_router_selection import _process_identity as process_identity
    blockers = live_other_routers(config_dir, current_pid=current_pid, process_identity=process_identity)
    unnamed_side = [path.name for path in (state_dir / 'side-inboxes').iterdir()
                    if path.is_dir() and not path.is_symlink()] if (state_dir / 'side-inboxes').is_dir() else []
    identities = _side_sessions(state_dir)
    result = {'dry_run': dry_run, 'blocked_by_live_routers': blockers,
              'side_mailboxes': len(identities), 'side_folders': len(unnamed_side), 'steps': []}
    if len(identities) != len(unnamed_side):
        result['unresolved_side_folders'] = len(unnamed_side) - len(identities)
    if dry_run:
        return result
    if blockers:
        raise ValueError('migration_blocked: ' + str(len(blockers)) + ' other router process(es) still run; '
                         'stop them and retry. Source JSON is unchanged.')
    if result.get('unresolved_side_folders'):
        raise ValueError('migration_blocked: a side mailbox folder has no verifiable session identity; source preserved')
    steps = result['steps']

    def step(name, call):
        try:
            outcome = call()
        except (OSError, ValueError) as exc:
            # A store retains its own authority on failure. Keep trying other
            # stores, and return a visible partial result without raw state.
            outcome = {'status': 'failed', 'error_type': type(exc).__name__,
                       'recovery': 'source_preserved_retry'}
        steps.append({'store': name, **outcome})

    q = {'writers_quiesced': True}
    # Device ledger and its journals (one work-parallel.db per device).
    from .work_parallel import WorkParallelStore
    from .work_parallel_finalization import finalization_store
    from .work_parallel_stranded import stranded_store
    from .work_parallel_receipts import coordination_store
    from .work_parallel_p0 import p0_store
    from .work_parallel_recovery import WorkParallelRecoveryStore
    from .work_parallel_native import NativeForkEvidence
    from .work_parallel_attachments import WorkParallelAttachments
    from .work_parallel_failures import WorkParallelFailureLog
    from .work_parallel_gate_presence import WorkParallelGatePresence
    from .work_parallel_wait_boost import WaitBoostStore
    from .work_parallel_p0_outcomes import P0Outcomes
    from .review_delivery import ReviewDeliveryStore
    from . import work_workspace_state
    ledger = WorkParallelStore(config_dir / 'work-parallel.json')
    step('ledger', lambda: {'status': ledger.migrate_storage()})
    final = finalization_store(ledger)
    for name, store in (('finalization', final), ('stranded', stranded_store(ledger)),
                        ('coordination', coordination_store(ledger)), ('p0', p0_store(ledger)),
                        ('recovery', WorkParallelRecoveryStore(ledger.path)),
                        ('native', NativeForkEvidence(ledger.path.with_name('work-parallel-native.json'))),
                        ('attachments', WorkParallelAttachments.beside(ledger.path)),
                        ('failures', WorkParallelFailureLog.beside(ledger.path)),
                        ('workspace_failures', WorkParallelFailureLog.workspace_beside(ledger.path)),
                        ('gate_presence', WorkParallelGatePresence.beside(ledger.path)),
                        ('wait_boost', WaitBoostStore(ledger.path.with_name('work-parallel-wait-boost-v1.json'))),
                        ('p0_outcomes', P0Outcomes(ledger.path)),
                        ('review_delivery', ReviewDeliveryStore.beside(final))):
        step(name, lambda store=store: store.migrate_storage(**q))
    # Legacy rework-grant files are retained untouched as audit evidence;
    # rework has no count limit, so they are not migrated or consulted.
    step('workspace_ownership', lambda: work_workspace_state.migrate_storage(config_dir, **q))
    # Workspace state (one work-state.db per workspace).
    from .work_plan_store import WorkPlanStore
    from .work_operator_intents import WorkOperatorIntents
    for board in sorted((state_dir / 'work-sessions').glob('*/work-plan.json')):
        step('board:' + board.parent.name[:16], lambda board=board: WorkPlanStore(board).migrate_storage(**q))
        step('operator_intents:' + board.parent.name[:16],
             lambda board=board: WorkOperatorIntents.beside(board).migrate_storage(**q))
    from .side_intake_inbox import SideIntakeInbox
    for identity in identities:
        step('side_inbox:' + identity, lambda identity=identity: SideIntakeInbox(state_dir, identity).migrate_storage(**q))
    from . import side_request_outcome, work_gate_check_record, work_gate_threads, work_session_lineage
    from . import work_workflow_prompts, work_workflow_state
    step('side_outcomes', lambda: side_request_outcome.migrate_storage(state_dir, **q))
    step('gate_check_rounds', lambda: work_gate_check_record.migrate_storage(state_dir, **q))
    for threads in sorted((state_dir / 'sessions').glob('*/gate-threads.json')):
        step('gate_threads:' + threads.parent.name,
             lambda scope=threads.parent.name: work_gate_threads.migrate_storage(state_dir, scope, **q))
    for investigation in sorted((state_dir / 'sessions').glob('*/turn-investigation.json')):
        step('turn_investigation:' + investigation.parent.name,
             lambda path=investigation: _migrate_investigation(state_dir, path))
    step('workflow_prompts', lambda: work_workflow_prompts.migrate_storage(state_dir, **q))
    step('workflow_state', lambda: work_workflow_state.migrate_storage(state_dir, **q))
    step('work_lineage', lambda: work_session_lineage.migrate_storage(state_dir, **q))
    result['status'] = 'partial' if any(row['status'] == 'failed' for row in steps) else 'completed'
    return result


def _migrate_investigation(state_dir: Path, path: Path) -> dict[str, Any]:
    """Investigation records are keyed by a hash of the scope; the scope is inside."""
    from .work_turn_investigation import InvestigationStore
    value = json.loads(path.read_text(encoding='utf-8'))
    scope = value.get('scope') if isinstance(value, dict) else None
    store = InvestigationStore(state_dir, scope)
    if store.path.resolve() != path.resolve():
        raise ValueError('migration_blocked: turn investigation scope does not match its folder; source preserved')
    return store.migrate_storage(writers_quiesced=True)
