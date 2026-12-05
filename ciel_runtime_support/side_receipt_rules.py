"""Leaf rules for Side mailbox rows (validation, priority, owed-reply check).

Shared by the mailbox, reply outbox, forwarder and SQLite repository without
introducing import cycles between higher-level modules and storage.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .side_intake_limits import SIDE_INTAKE_TEXT_MAX_CHARS
from .work_plan_tree import WorkStateUnavailable

FORWARD_FIELD = 'main_forward'
PRIORITIES = ('P1', 'P2', 'P3', 'P4', 'P5')


def _priority(value: Any) -> str | None:
    if value in PRIORITIES or value == 'P0':
        return value
    if type(value) is int and 0 <= value <= 5:
        return 'P' + str(value)
    return None


def source_priority(text: Any) -> str | None:
    """The source system's own urgency for one event as P0..P5, else None.

    Walkie carries a thread task's priority (1 = P1, highest .. 5; P3 default)
    at data.message_context.thread_task.priority, never at data.priority
    (observed 2026-11-07: urgent #116793 indexed nowhere and waited behind
    the aged backlog). An explicit data.priority still wins.

    Walkie's P0 arrives as thread_task {priority: 1, emergency: true}
    (observed 2026-11-15 on thread #131698, indexed P1); emergency is P0.
    """
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        return None
    data = body.get('data', body) if isinstance(body, dict) else None
    if not isinstance(data, dict):
        return None
    if data.get('emergency') is True:
        return 'P0'
    explicit = _priority(data.get('priority'))
    if explicit:
        return explicit
    context = data.get('message_context')
    task = context.get('thread_task') if isinstance(context, dict) else None
    if isinstance(task, dict) and task.get('emergency') is True:
        return 'P0'
    return _priority(task.get('priority')) if isinstance(task, dict) else None


def validate_receipt_row(key: str, row: dict[str, Any]) -> None:
    if (not isinstance(row.get('text'), str) or not row['text'].strip()
            or (len(row['text']) > SIDE_INTAKE_TEXT_MAX_CHARS
                and (row.get('route') or {}).get('side_intake_fallback') not in ('raw_text', 'notice'))
            or not isinstance(row.get('event_key'), str)
            or row.get('digest') != hashlib.sha256(row['text'].encode()).hexdigest()
            or key != hashlib.sha256(row['event_key'].encode()).hexdigest()
            or row.get('stage') not in ('received', 'board_queued', 'processed')
            or not isinstance(row.get('route', {}), dict)
            or (row.get('stage') == 'processed' and not isinstance(row.get('result'), dict))
            or not (row.get('item_id') is None or isinstance(row.get('item_id'), str))):
        # Every caller validates a stored row: corrupt state, not a request error.
        raise WorkStateUnavailable('side inbox row is invalid; original preserved')


def owed_reply_state(row: Any) -> str | None:
    """The outbox state of a receipt/pending row that still owes a reply, else None."""
    if not isinstance(row, dict):
        return None
    if row.get('source_status', {}).get('state') in ('pending', 'submitting', 'uncertain'):
        return 'source_status'
    if (row.get('stage') == 'processed'
            and row.get('result', {}).get('delivery') not in ('route_unavailable', 'side_mcp', 'duplicate_source', 'not_applicable')
            and row.get('outbox', {}).get('state') not in ('submitted', 'uncertain', 'submitting', 'failed')):
        return row.get('outbox', {}).get('state', 'pending')
    if ((row.get('side_failure') or {}).get('quarantined') and row.get(FORWARD_FIELD)
            and (row.get('route') or {}).get('source_kind') == 'external_event'
            and (row.get('outbox') or {}).get('state') not in ('submitted', 'uncertain', 'submitting', 'failed', 'not_applicable')):
        return 'failure_reply'
    return None
