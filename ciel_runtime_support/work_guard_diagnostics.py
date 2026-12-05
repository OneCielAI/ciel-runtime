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


def diagnose_exception(exc: Exception, *, state_dir=None, unavailable=False) -> GuardDiagnostic:
    from .work_workflow_prompts import effective
    from .work_parallel_primitives import WorkParallelConflict
    custom = getattr(exc, 'diagnostic', None)
    if isinstance(custom, GuardDiagnostic) and not unavailable:
        return custom
    message = 'Work state unreadable' if unavailable else str(exc)
    family = 'refused'
    retryable = False
    if unavailable:
        family = 'unavailable'
    elif isinstance(exc, WorkParallelConflict):
        family, retryable = 'version', True
    elif message in ('Work state file lock is busy; retry shortly.',
                     'Work ledger busy; reread and retry'):
        family, retryable = 'busy', True
    elif message == 'stale completion workspace snapshot; result retained':
        family = 'workspace'
    elif message.startswith('migration_blocked:'):
        family = 'migration'
    else:
        from .work_storage_application import StorageRequestError
        if isinstance(exc, StorageRequestError):
            family = 'storage'
    tools = ({'tool': 'work_status', 'args': {}},
             {'tool': 'work_parallel_status', 'args': {}})
    if family == 'storage':
        tools = ({'tool': 'work_storage', 'args': {'action': 'status', 'target': 'all'}},
                 {'tool': 'work_storage', 'args': {'action': 'maintenance-preview'}})
    elif family == 'migration':
        tools = ({'tool': 'work_storage', 'args': {'action': 'migration-preview'}},
                 {'tool': 'work_storage', 'args': {'action': 'integrity', 'target': 'all'}})
    elif family == 'unavailable':
        tools = ({'tool': 'work_storage', 'args': {'action': 'integrity', 'target': 'all'}},
                 {'tool': 'work_storage', 'args': {'action': 'status', 'target': 'all'}})
    if family == 'workspace':
        tools = ({'tool': 'work_parallel_event', 'args': {
            'event': 'fork_diagnose', 'lease_id': '<target lease_id>'}},)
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
        retryable=retryable,
        recovery_steps=(text('recovery'),),
        recovery_tools=tools)


def format_diagnostic(diagnostic: GuardDiagnostic) -> str:
    # Original first line stays unchanged for existing native retry matchers.
    tools = ['Recovery tool: ' + row['tool'] + ' ' + __import__('json').dumps(row.get('args') or {}, ensure_ascii=False)
             for row in diagnostic.recovery_tools]
    return '\n'.join((diagnostic.message, diagnostic.reason, *diagnostic.recovery_steps, *tools))
