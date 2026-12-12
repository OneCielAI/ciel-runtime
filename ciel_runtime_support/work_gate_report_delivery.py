"""A gate round's report reaches main through its receipt's durable main notice.

User 2026-12-11: a round cancelled because main or a Work fork resumed, or whose
actor ended before finish, lost its report: only the actor's final decision
carried it to main, and work_side_resolve refused that decision for a cancelled
or unfinished round (Grant: four such receipts quarantined as invalid_answer).

Every ended round is now kept (work_gate_cycle) with ``report_pending`` until
its receipt holds the notice. The receipt is settled here, by the router, when
no actor will commit it: a cancelled round at once, a finished or incomplete
one when its claim is no longer live. The notice is the existing side_notice
route (staged on the processed receipt, offered by every claim, appended to
main by the host once). Nothing here starts an actor, changes the board, sends
to a source or approves execution. The notice says exactly what the round is:
finished (full coverage), cancelled (normal, with the reason) or incomplete
(the actor ended or failed, with the error); a partial report is never shown
as a full one.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .channel_message_repository import exclusive_file_lock
from .side_intake_inbox import SideIntakeInbox
from .work_gate_check import EVENT_PREFIX, is_gate_receipt
from .work_gate_cycle import GateCycle

PACKET = ('round_id', 'status', 'total', 'reported', 'coverage_complete', 'finished', 'cancelled',
          'reason', 'error', 'trigger')


def receipt_key(round_id: str) -> str:
    """The side receipt queue_round admitted for this round."""
    return hashlib.sha256((EVENT_PREFIX + 'round:' + round_id).encode()).hexdigest()


def notice_text(state_dir: Path | str, page: dict[str, Any], reply: Any = '') -> str:
    """Main's notice: the managed texts, the round's exact status, then the actor's own words, if any."""
    from .work_workflow_prompts import effective
    root = Path(state_dir)
    parts = [effective(root, 'gate_idle_report_lead'), effective(root, 'gate_idle_report')]
    if page['finished']:
        # gate_idle_recheck (user 2026-12-10) is about a finished round that
        # found nothing; a partial round is never read as "nothing found".
        parts.append(effective(root, 'gate_idle_recheck'))
    else:
        parts.append(effective(root, 'gate_idle_partial'))
    parts.append(json.dumps({key: page.get(key) for key in PACKET}, ensure_ascii=False))
    if isinstance(reply, str) and reply.strip():
        parts.append(reply.strip()[:2000])
    return '\n'.join(parts)


def result_for(page: dict[str, Any], summary: str, notice: str) -> dict[str, Any]:
    """The receipt's decision: a report for main, never a board change or a source reply."""
    return {'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': summary[:2000], 'reply': notice,
            'gate_report': {key: page.get(key) for key in PACKET}}


def _summary(page: dict[str, Any]) -> str:
    return 'gate round %s %s: %d of %d items reported' % (page['round_id'], page['status'],
                                                          page['reported'], page['total'])


def stage(state_dir: Path | str, identity: str, round_id: str, *, now: float | None = None) -> dict[str, Any] | None:
    """Settle the round's receipt with its report as the durable notice, when no actor will.

    Idempotent. A receipt already processed (its actor committed the report,
    or an earlier call did) only clears the round's ``report_pending``.
    """
    cycle = GateCycle(state_dir, identity)
    inbox = SideIntakeInbox(state_dir, identity)
    key = receipt_key(round_id)
    stamp = time.time() if now is None else now
    # Lock order receipt, then gate record, as in work_side_resolve.
    with exclusive_file_lock(inbox._event_path('locks', key)):
        page = cycle.report_page(round_id=round_id, limit=1)
        if page['status'] == 'running':
            return None
        row = inbox._load(key)
        if not is_gate_receipt(row) or (row.get('route') or {}).get('round_id') != round_id:
            # Not admitted (yet): queue_round's receive may still commit it, and
            # a failed admission clears the flag (GateCycle.cancel). Keep it
            # until then: a crash after receive must not lose this report.
            return None
        if row.get('stage') != 'processed':
            live = float((row.get('processing') or {}).get('lease_until') or 0) > stamp
            if live and page['status'] != 'cancelled':
                # Its actor may still commit the report with its own summary.
                return None
            # An actor that answered before a restart left its words in the
            # saved proposal; they ride along, labelled by the round's status.
            saved = ((row.get('proposal') or {}).get('decision') or {})
            notice = notice_text(state_dir, page, saved.get('reply') or saved.get('summary') or '')
            result = result_for(page, _summary(page), notice)
            # A cancelled round's actor may still be running: its later
            # understanding, resolve or failure finds no claim and changes nothing.
            row.pop('processing', None)
            row.update(stage='processed', result=result, item_id=None, consumed_at=stamp)
            from .side_notice import stage_pending
            stage_pending(inbox, key, row, notice)
            inbox._save_file(inbox._event_path('receipts', key), row)
            inbox._delete_file(inbox._event_path('pending', key))
            inbox._clear_priority(key)
            settled = inbox._receipt(key, row, duplicate=False)
        else:
            settled = None
        cycle.report_staged(round_id=round_id)
    return {'round_id': round_id, 'status': page['status'], 'receipt': settled}


def reconcile(state_dir: Path | str, identity: str, *, now: float | None = None) -> list[dict[str, Any]]:
    """Stage every ended round's report still owed to main (each claim and gate poll)."""
    done = []
    cycle = GateCycle(state_dir, identity)
    active = cycle.status().get('round_id')
    if active:
        # A crash may have followed fail()'s quarantine write but preceded
        # actor_failed()'s lifecycle write. Recover that boundary too.
        row = SideIntakeInbox(state_dir, identity)._load(receipt_key(active))
        if is_gate_receipt(row) and (row.get('side_failure') or {}).get('quarantined'):
            staged = actor_failed(state_dir, identity, row)
            if staged:
                done.append(staged)
    for round_id in cycle.pending_reports():
        staged = stage(state_dir, identity, round_id, now=now)
        if staged:
            done.append(staged)
    return done


def actor_failed(state_dir: Path | str, identity: str, row: dict[str, Any]) -> dict[str, Any] | None:
    """After work_side_fail: a terminal failure ends a running round as incomplete, with the error.

    A retryable failure of a running round keeps it running for the next
    attempt (unchanged). A round that already ended needs no further actor:
    its report is staged now instead of starting one.
    """
    if not is_gate_receipt(row):
        return None
    round_id = (row.get('route') or {}).get('round_id')
    failure = row.get('side_failure') or {}
    cycle = GateCycle(state_dir, identity)
    page = cycle.report_page(round_id=round_id, limit=1)
    if page['status'] == 'running':
        if not failure.get('quarantined'):
            return None
        cycle.terminate(round_id=round_id, reason='actor_failed', error={
            'category': failure.get('category'), 'reason': failure.get('reason'),
            'attempts': failure.get('attempt_count')})
    return stage(state_dir, identity, round_id)


def queue_round(state_dir: Path | str, identity: str, cycle: GateCycle, answer: dict[str, Any]) -> dict[str, Any]:
    """Admit a started round as one side receipt; a failed admission releases the round."""
    from .side_intake_service import receive
    from .work_plan_tree import WorkPlanError
    from .work_workflow_prompts import effective
    packet = {key: answer[key] for key in ('round_id', 'total', 'instruction_epoch', 'trigger')}
    try:
        receipt = receive(state_dir, identity, effective(Path(state_dir), 'gate_idle_event') + '\n' + json.dumps(packet),
                          EVENT_PREFIX + 'round:' + answer['round_id'], admit=False,
                          route={'source_kind': 'gate_check', 'round_id': answer['round_id']})
        if not receipt.get('receipt_id'):
            raise WorkPlanError('gate inbox admission failed; retry after inspecting side status')
    except Exception:
        cycle.cancel(round_id=answer['round_id'])
        raise
    # A concurrent observation may have cancelled the round before its receipt
    # existed; that report is staged now that the receipt is there.
    stage(state_dir, identity, answer['round_id'])
    return {**answer, 'queued': True, 'receipt_id': receipt['receipt_id']}
