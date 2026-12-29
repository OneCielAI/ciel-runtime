"""Typed diagnostic data; recovery wording is supplied by managed prompts.

Existing exception strings remain unchanged for native retry compatibility.
Only registered, validated recovery actions should be attached by callers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class GuardDiagnostic:
    code: str
    message: str
    reason: str
    observed: dict[str, Any] = field(default_factory=dict)
    expected: dict[str, Any] = field(default_factory=dict)
    retryable: bool = False
    recovery_steps: tuple[str, ...] = ()
    recovery_tools: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        import copy
        return copy.deepcopy({
            'code': self.code, 'message': self.message, 'reason': self.reason,
            'observed': self.observed, 'expected': self.expected,
            'retryable': self.retryable, 'recovery_steps': list(self.recovery_steps),
            'recovery_tools': list(self.recovery_tools),
        })


_VERSION_MARKERS = (
    'changed; reread',
    'changed; refresh before retry',
    'plan changed',
    'changed; diagnose again',
    'changed; run fork_diagnose again',
)
_WORKSPACE_MARKERS = (
    'stale completion workspace snapshot; result retained',
    'workspace is not a readable Git worktree',
    'verified branch archive unavailable',
    'workspace is not owned by this lease',
)
_CAPACITY_MARKERS = (
    'byte limit',
    'size limit',
    'exceeds its limit',
    'exceeds parser limit',
    'exceeds page capacity',
    'storage bound',
    'row bound',
    'operator_receipts_full',
    '128 operation receipts',
    'unfinished-node',
)
_WORK_MODE_MARKERS = (
    'Work is off',
    'Work must be enabled',
    'Work mode is disabled',
    'Ciel Work mode is off',
)
_PERMISSION_MARKERS = (
    'coordinator required',
    'host-only',
    'require coordinator host',
    'requires coordinator host',
    'verified coordinator',
    "is main's",
    'invalid or revoked worker capability',
    'does not belong to this conversation',
    "not this conversation's",
    'P0 priority is applied by the authenticated Work host',
)
_SIDE_PREFIXES = (
    'side ',
    'stale side ',
    'processed side ',
    'persisted side ',
    'requested side ',
    'released-wait ',
    'unknown side ',
    'a request must create',
    'queue_position applies only',
)


def _classify(exc: Exception, message: str, unavailable: bool) -> tuple[str, bool]:
    from .work_parallel_primitives import WorkParallelConflict
    from .work_plan_tree import WorkPlanCapacityError
    from .work_storage_errors import StorageRequestError

    if unavailable:
        return 'unavailable', False
    if message.startswith('conversation identity is unavailable'):
        return 'identity', False
    if (message == 'artifact SHA256 required'
            or message.startswith('completion artifact must be only the 64-character lowercase SHA-256 hex ')):
        return 'artifact_format', True
    if message.startswith('completion reviews required: '):
        return 'report_reviews', True
    if message.startswith(('handoff ', 'structured handoff ', 'workspace fields:',
                           'workspace identity:', 'workspace state:', 'bound worktree handoff')):
        return 'report_format', True
    if message.startswith(('P0 assignment key recovery required;', 'shared assignment key recovery required (')):
        return 'assignment_key', False
    if message in ('Work state file lock is busy; retry shortly.',
                   'Work ledger busy; reread and retry'):
        return 'busy', True
    if (isinstance(exc, WorkParallelConflict)
            or type(exc).__name__ == 'WorkPlanConflict'
            or any(marker in message for marker in _VERSION_MARKERS)):
        return 'version', True
    if any(marker in message for marker in _WORKSPACE_MARKERS):
        return 'workspace', False
    if message.startswith('migration_blocked:'):
        return 'migration', False
    if isinstance(exc, StorageRequestError):
        return 'storage', False
    if (isinstance(exc, WorkPlanCapacityError)
            or type(exc).__name__ == 'WorkOperationReceiptsFull'
            or any(marker in message for marker in _CAPACITY_MARKERS)):
        return 'capacity', False
    if any(marker in message for marker in _WORK_MODE_MARKERS):
        return 'work_mode', False
    if any(marker in message for marker in _PERMISSION_MARKERS):
        return 'permission', False
    if message.startswith(_SIDE_PREFIXES):
        return 'side', False
    return 'refused', False


UNAVAILABLE_CAUSES = frozenset(('sqlite_unreadable', 'permission_denied', 'file_missing',
                               'invalid_encoding', 'io_unavailable', 'stored_validation_failed',
                               'state_unavailable'))


def _unavailable_cause(exc: Exception) -> str:
    """Bounded exception-type evidence only; never echo stored text or paths."""
    import json
    import sqlite3
    current, seen = exc, set()
    for _ in range(8):
        if id(current) in seen:
            break
        seen.add(id(current))
        if isinstance(current, sqlite3.DatabaseError):
            return 'sqlite_unreadable'
        if isinstance(current, PermissionError):
            return 'permission_denied'
        if isinstance(current, FileNotFoundError):
            return 'file_missing'
        if isinstance(current, (json.JSONDecodeError, UnicodeError)):
            return 'invalid_encoding'
        if isinstance(current, OSError):
            return 'io_unavailable'
        following = current.__cause__
        if following is None:
            return 'stored_validation_failed' if isinstance(current, (ValueError, TypeError, KeyError)) else 'state_unavailable'
        current = following
    return 'state_unavailable'


def diagnose_exception(exc: Exception, *, state_dir=None, unavailable=False) -> GuardDiagnostic:
    from .work_workflow_prompts import effective
    custom = getattr(exc, 'diagnostic', None)
    if isinstance(custom, GuardDiagnostic) and not unavailable:
        return custom
    message = 'Work state unreadable' if unavailable else str(exc)
    family, retryable = _classify(exc, message, unavailable)
    tools: tuple[dict[str, Any], ...] = (
        {'tool': 'work_status', 'args': {}},
        {'tool': 'work_parallel_status', 'args': {}},
    )
    if family in ('identity', 'report_format', 'artifact_format', 'report_reviews'):
        # Neither repeating an identity-less read nor enabling Side repairs a report.
        # The managed wording supplies the exact argument/manual recovery path.
        tools = ()
    elif family == 'assignment_key':
        tools = ({'tool': 'work_parallel_status', 'args': {}},)
    elif family == 'storage':
        tools = ({'tool': 'work_storage', 'args': {'action': 'status', 'target': 'all'}},
                 {'tool': 'work_storage', 'args': {'action': 'maintenance-preview'}})
    elif family == 'migration':
        tools = ({'tool': 'work_storage', 'args': {'action': 'migration-preview'}},
                 {'tool': 'work_storage', 'args': {'action': 'integrity', 'target': 'all'}})
    elif family == 'unavailable':
        tools = ({'tool': 'work_storage', 'args': {'action': 'integrity', 'target': 'all'}},
                 {'tool': 'work_storage', 'args': {'action': 'status', 'target': 'all'}})
    elif family == 'workspace':
        tools = ({'tool': 'work_parallel_event', 'args': {
            'event': 'fork_diagnose', 'lease_id': '<target lease_id>'}},)
    elif family == 'capacity':
        tools = ({'tool': 'work_storage', 'args': {'action': 'status', 'target': 'all'}},
                 {'tool': 'work_storage', 'args': {'action': 'maintenance-preview'}},
                 {'tool': 'work_status', 'args': {}})
    elif family == 'permission':
        tools = ({'tool': 'work_status', 'args': {}},)
    elif family == 'work_mode':
        tools = ({'tool': 'work_status', 'args': {}},
                 {'tool': 'work_mode_set', 'args': {'enabled': True}})
    elif family == 'side':
        tools = ({'tool': 'work_status', 'args': {}},)
        if message == 'side processing is disabled':
            tools += ({'tool': 'work_live_settings', 'args': {}},
                      {'tool': 'work_live_settings', 'args': {
                          'key': 'work_side_intake_enabled', 'value': 'on'}})
    elif family == 'version' and 'diagnose' in message:
        tools = ({'tool': 'work_parallel_event', 'args': {
            'event': 'fork_diagnose', 'lease_id': '<target lease_id>'}},
                 {'tool': 'work_parallel_status', 'args': {}})
    def text(suffix):
        key = 'guard_' + family + '_' + suffix
        try:
            return effective(state_dir, key)
        except (OSError, ValueError):
            # Diagnostics must remain readable when their managed prompt store
            # is the same unavailable database that triggered this error.
            from .work_workflow_prompts import DEFAULTS
            return DEFAULTS[key]
    return GuardDiagnostic(
        code='work_guard_' + family, message=message,
        reason=text('reason'),
        observed={'cause': _unavailable_cause(exc)} if unavailable else {},
        retryable=retryable,
        recovery_steps=(text('recovery'),),
        recovery_tools=tools)


def format_diagnostic(diagnostic: GuardDiagnostic) -> str:
    # Original first line stays unchanged for existing native retry matchers.
    tools = ['Recovery tool: ' + row['tool'] + ' ' + __import__('json').dumps(row.get('args') or {}, ensure_ascii=False)
             for row in diagnostic.recovery_tools]
    return '\n'.join((diagnostic.message, diagnostic.reason, *diagnostic.recovery_steps, *tools))
