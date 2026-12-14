"""The gate checker's persistent cycle: observations, main's instructions, rounds and report pages."""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from .channel_message_repository import exclusive_file_lock
from .work_gate_check_record import GateCheckRecord
from .work_gate_policy import LIVE_FORK_STATES, due, forks_known, observe, waiting_items
from .work_plan_tree import WorkPlanError

_LISTED = 20


def _shape(value: Any) -> str:
    """How a refused value arrived, in JSON terms (a model reads it)."""
    if value is None:
        return 'nothing'
    if isinstance(value, str):
        return 'a string'
    if isinstance(value, list):
        return 'an empty array' if not value else 'an array'
    if isinstance(value, dict):
        return 'an object'
    return 'a ' + ('boolean' if isinstance(value, bool) else 'number' if isinstance(value, (int, float)) else 'value')


def _label(ident: Any) -> str:
    if isinstance(ident, str):
        return ident[:60] if ident else 'an empty item_id'
    if isinstance(ident, (int, float)) and not isinstance(ident, bool):
        return 'item_id ' + json.dumps(ident)
    return 'item_id ' + _shape(ident)


def _listed(rows: list[str], separator: str) -> str:
    shown = separator.join(rows[:_LISTED])
    return shown + (separator + 'and %d more' % (len(rows) - _LISTED) if len(rows) > _LISTED else '')



# Each finding names where it was looked up, when, and what was seen (user
# 2026-12-11: Grant's checker repeated earlier conclusions without fresh
# external lookups). A failed lookup reports the exact error as `observed`.
PROVENANCE = ('source', 'checked_at', 'observed')


def _checked_at(value: Any) -> float | None:
    """An ISO-8601 time with a timezone, as epoch seconds; None if it is not one."""
    from datetime import datetime
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00').replace('z', '+00:00'))
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _provenance_problem(entry: dict[str, Any]) -> str:
    missing = [key for key in PROVENANCE if not (isinstance(entry.get(key), str) and entry[key].strip())]
    if missing:
        return ('needs nonempty ' + ', '.join(missing) + ' (source: what was looked up, checked_at: ISO-8601 '
                'time with timezone, observed: the raw value seen or the exact lookup error)')
    if _checked_at(entry['checked_at']) is None:
        return 'checked_at must be an ISO-8601 time with a timezone, e.g. 2026-12-11T20:01:00Z'
    return ''


def _stored(entry: dict[str, Any], cycle: dict[str, Any]) -> dict[str, Any]:
    """The entry as stored: a lookup older than this round is marked stale, not refused."""
    row = copy.deepcopy(entry)
    row.pop('stale', None)
    at = _checked_at(row.get('checked_at'))
    if at is not None and isinstance(cycle.get('at'), (int, float)) and at < cycle['at']:
        row['stale'] = True
    return row


def _items(board: dict[str, Any], wait_checks: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The exhaustive waiting inventory, each item with its typed wait check observation.

    ``wait_checks`` are the host's ``work_wait_checks.host_wait_checks`` rows of
    this same board; without them only board facts are evaluated. An
    observation is never a release: main confirms a proposal on the current
    board through the existing clear path.
    """
    from .work_wait_checks import annotate, evaluate_waits
    return annotate(waiting_items(board), evaluate_waits(board) if wait_checks is None else wait_checks)


def _wait_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    from .work_wait_checks import summary
    return summary(items)


# Typed waits whose truth the router evaluates locally from the board/ledger.
# An actor would only repeat that observation, so they are kept as router
# checks (release proposals still reach main) and left out of the AI manifest.
AUTO_CHECK_KINDS = frozenset(("item_done", "urgent_released", "capacity_available"))


def _check_kinds(check: Any) -> frozenset[str]:
    if not isinstance(check, dict):
        return frozenset()
    kinds = set()
    kind = check.get("kind")
    if isinstance(kind, str) and kind != "all":
        kinds.add(kind)
    children = check.get("checks")
    if isinstance(children, list):
        for child in children:
            kinds.update(_check_kinds(child))
    return frozenset(kinds)


def _is_auto_checked(item: dict[str, Any]) -> bool:
    wait_check = item.get("wait_check") if isinstance(item.get("wait_check"), dict) else {}
    if wait_check.get("met") is None or not isinstance(wait_check.get("check"), dict):
        return False
    kinds = _check_kinds(wait_check["check"])
    return bool(kinds) and kinds <= AUTO_CHECK_KINDS


def _split_items(board: dict[str, Any], wait_checks: list[dict[str, Any]] | None):
    """(manifest for the checker actor, router-evaluated waits kept for main)."""
    items = _items(board, wait_checks)
    return ([item for item in items if not _is_auto_checked(item)],
            [item for item in items if _is_auto_checked(item)])


def _round(state: dict[str, Any], round_id: Any) -> dict[str, Any]:
    if not isinstance(round_id, str):
        return {}
    current = state.get('round') or {}
    return current if current.get('id') == round_id else (state.get('rounds') or {}).get(round_id, {})


def _outcome(state: dict[str, Any], cycle: dict[str, Any]) -> dict[str, Any]:
    """A round's report status. ``coverage_complete`` counts stored entries and
    says nothing about status: a cancelled round may have every entry and a
    running one none; only ``finished`` is a complete, finished report."""
    total, reported = len(cycle.get('items', [])), len(cycle.get('reports', {}))
    status = _status(state, cycle)
    return {'status': status, 'total': total, 'reported': reported,
            'coverage_complete': reported == total, 'finished': status == 'finished',
            'cancelled': status == 'cancelled', 'reason': cycle.get('reason'),
            'trigger': 'manual' if cycle.get('manual') is True else 'idle'}


def _end(state: dict[str, Any], cycle: dict[str, Any], status: str, reason: str | None = None,
         *, report: bool = True, error: dict[str, Any] | None = None):
    """End ``cycle`` as finished, cancelled (normal) or incomplete (its actor ended early or failed)."""
    if state.get('active_round') == cycle['id']:
        state.pop('active_round')
    cycle.update(status=status, finished=status == 'finished', report_pending=report)
    if reason:
        cycle['reason'] = reason
    if error:
        cycle['error'] = error
    if status == 'cancelled':
        state['last_cancelled_round'] = cycle['id']


def _status(state: dict[str, Any], cycle: dict[str, Any]) -> str:
    if state.get('active_round') == cycle.get('id'):
        return 'running'
    if cycle.get('status'):
        return cycle['status']
    # Recorded before rounds carried a status (2026-12-11).
    return 'finished' if cycle.get('finished') else 'cancelled'


def _archive(state: dict[str, Any]):
    """Keep the ending current round before a new one replaces it."""
    cycle = state.get('round')
    if not cycle:
        return
    if not cycle.get('status'):
        cycle['status'] = _status(state, cycle)
    state.setdefault('rounds', {})[cycle['id']] = cycle


def _inactive(state: dict[str, Any], round_id: Any) -> str:
    """Why a round id is not the active round, in words the actor can act on.

    Grant 2026-12-11 (a18f23a8): a finish sent without round_id was answered
    "no longer active" while the round was still active with 11/11 reported;
    the actor stopped and the round never finished. A missing or unknown id
    now says exactly that, and nothing was changed.
    """
    if not isinstance(round_id, str) or not round_id:
        return ('gate round_id missing (got %s); nothing was changed. Pass round_id exactly as this '
                "round's event gives it and call again." % _shape(round_id))
    cycle = _round(state, round_id)
    if not cycle:
        return ('gate round_id %s is not a recorded gate round; nothing was changed. Pass round_id exactly '
                "as this round's event gives it and call again." % round_id[:80])
    status = _status(state, cycle)
    if status == 'finished':
        return 'gate round %s is already finished; nothing more to report. End with the decision JSON.' % round_id
    if status == 'cancelled':
        return ('gate round no longer active: it was cancelled (%s); its findings so far are kept and '
                'reach main. Stop this investigation.' % (cycle.get('reason') or 'main or a Work fork became active'))
    return ('gate round %s already ended %s (%s); its findings so far are kept and reach main. '
            'Stop this investigation.' % (round_id, status, cycle.get('reason') or 'no reason recorded'))


class GateCycle:
    def __init__(self, state_dir: Path | str, identity: str):
        if not isinstance(identity, str) or not identity.startswith('claude:') or not identity[7:]:
            raise WorkPlanError('exact Claude conversation required')
        scope = hashlib.sha256(identity.encode()).hexdigest()[:24]
        self.record = GateCheckRecord(state_dir, scope)

    # The record keeps the checker's state under "unified" (its storage key
    # since 2026-12-06); a write keeps nothing else.
    def _change(self, fn):
        with exclusive_file_lock(self.record.lock_path):
            record = self.record.read() or {}
            state = copy.deepcopy(record.get('unified') or {})
            result = fn(state)
            if state != record.get('unified'):
                state['version'] = int((record.get('unified') or {}).get('version', 0)) + 1
                self.record.write({'unified': state})
            return {**result, 'version': state.get('version', 0)}

    def poll(self, board: dict[str, Any], *, now: float, activity_epoch: str,
             fork_epoch: str, main_idle: bool, forks: list[dict[str, Any]] | None,
             idle_minutes: int = 10, enabled: bool = True, host_start: bool = False,
             wait_checks: list[dict[str, Any]] | None = None):
        """One host observation.

        ``host_start``: the first observation of a new host process. Its epochs
        count from zero again; read against the previous process's epochs they
        looked like activity and a fork run, so main's stored instructions were
        dropped and main was asked again after every restart (Ganti 2026-12-09).
        They are taken as they are, the idle window starts again, and a round the
        previous process was running ends with it (its actor ended with it).
        """
        def change(state):
            if host_start:
                state['activity_epoch'] = activity_epoch
                state['fork_epoch'] = fork_epoch
                state['idle_since'] = None
                if state.get('active_round'):
                    _end(state, state['round'], 'cancelled', 'host_restarted')
            previous_epoch = int(state.get('instruction_epoch', 0))
            activity_changed = state.get('activity_epoch') not in (None, activity_epoch)
            observed = observe(state, board, now=now, activity_epoch=activity_epoch,
                               fork_epoch=fork_epoch, main_idle=main_idle, forks=forks)
            state.clear()
            state.update(observed)
            # A running round cannot retain authority across resumed work. The
            # setting stops automatic rounds only; an operator's run ignores it.
            manual = (state.get('round') or {}).get('manual') is True
            if ((not enabled and not manual) or not main_idle or activity_changed or not forks_known(forks)
                    or any(f.get('status') in LIVE_FORK_STATES for f in forks)
                    or int(state.get('instruction_epoch', 0)) != previous_epoch):
                if state.get('active_round'):
                    reason = ('automatic_disabled' if not enabled and not manual else
                              'main_resumed' if not main_idle or activity_changed else
                              'fork_state_unknown' if not forks_known(forks) else
                              'fork_resumed' if any(f.get('status') in LIVE_FORK_STATES for f in forks) else
                              'instruction_epoch_changed')
                    _end(state, state['round'], 'cancelled', reason)
            result = due(state, now=now, idle_minutes=idle_minutes, enabled=enabled,
                         main_idle=main_idle, forks=forks)
            if result['state'] in ('instructions_required', 'ready'):
                manifest, auto_items = _split_items(board, wait_checks)
                if not manifest:
                    # Only router-evaluated structured waits remain: there is
                    # nothing for an AI checker to investigate. Proposals stay
                    # visible through status.wait_checks.
                    state['instruction_items'] = []
                    state['instruction_auto_items'] = auto_items
                    if state.get('instructions_requested') == result.get('instruction_epoch'):
                        state.pop('instructions_requested', None)
                    return {'state': 'auto_checked_only',
                            'instruction_epoch': int(state.get('instruction_epoch', 0)),
                            'auto_checked': len(auto_items),
                            'wait_checks': _wait_summary(auto_items)}
            if result['state'] == 'instructions_required':
                state['instructions_requested'] = result['instruction_epoch']
                manifest, auto_items = _split_items(board, wait_checks)
                state['instruction_items'] = manifest
                state['instruction_auto_items'] = auto_items
                result['total'] = len(manifest)
                result['auto_checked'] = len(auto_items)
            elif result['state'] == 'ready':
                _archive(state)
                ident = uuid.uuid4().hex
                manifest, auto_items = _split_items(board, wait_checks)
                state['active_round'] = ident
                state['round'] = {'id': ident, 'epoch': result['instruction_epoch'],
                                  'items': manifest, 'auto_items': auto_items, 'reports': {}, 'at': now,
                                  'instructions': state['instructions']['text']}
                state['last_trigger_at'] = now
                result.update(round_id=ident, total=len(manifest), auto_checked=len(auto_items),
                              trigger='idle')
            return result
        return self._change(change)

    def run(self, board: dict[str, Any], *, now: float, prompt: str = '',
            wait_checks: list[dict[str, Any]] | None = None):
        """An operator's run (REST, web, ctl, menu), regardless of the setting.

        It uses main's current instructions with the operator's prompt added, or
        the prompt alone; with neither there is nothing to investigate with. It
        never moves the automatic schedule (``last_trigger_at``).
        """
        if not isinstance(prompt, str) or len(prompt) > 2000 or '\x00' in prompt:
            raise WorkPlanError('gate check prompt must be at most 2000 characters')

        def change(state):
            if state.get('active_round'):
                return {'state': 'in_flight', 'round_id': state['active_round']}
            items, auto_items = _split_items(board, wait_checks)
            if not items:
                return {'state': 'auto_checked_only' if auto_items else 'no_waiting_items',
                        'auto_checked': len(auto_items)}
            epoch = int(state.get('instruction_epoch', 0))
            stored = state.get('instructions') or {}
            current = str(stored.get('text') or '').strip() if stored.get('epoch') == epoch else ''
            extra = prompt.strip()
            if not current and not extra:
                raise WorkPlanError('gate check needs instructions: pass a prompt, or let main store its instructions first')
            text = '\n\n'.join(part for part in (
                current, ('Operator instructions for this run: ' + extra) if current and extra else extra) if part)
            _archive(state)
            ident = uuid.uuid4().hex
            state['active_round'] = ident
            state['round'] = {'id': ident, 'epoch': epoch, 'items': items, 'auto_items': auto_items,
                              'reports': {}, 'at': now, 'instructions': text, 'manual': True}
            return {'state': 'ready', 'round_id': ident, 'total': len(items),
                    'auto_checked': len(auto_items), 'instruction_epoch': epoch, 'trigger': 'manual'}
        return self._change(change)

    def manual(self, round_id: str) -> bool:
        """Whether ``round_id`` is the current round and an operator started it."""
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            return _round(state, round_id).get('manual') is True

    def cancel(self, *, round_id: str):
        """Release a cycle whose durable inbox admission failed, permitting retry."""
        def change(state):
            # No receipt was admitted, so no actor ran and no notice can carry a
            # report: nothing is owed to main, also when the round had already
            # ended (a poll cancelled it before the admission failed).
            if state.get('active_round') == round_id:
                _end(state, state['round'], 'cancelled', 'inbox_admission_failed', report=False)
                if (state.get('round') or {}).get('manual') is not True:
                    state.pop('last_trigger_at', None)
            else:
                _round(state, round_id).pop('report_pending', None)
            return {'cancelled': True}
        return self._change(change)

    def instruction_page(self, *, epoch: int, offset: int = 0, limit: int = 20):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise WorkPlanError('gate page requires offset >= 0 and limit between 1 and 100')
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            if epoch != int(state.get('instruction_epoch', 0)) or state.get('instructions_requested') != epoch:
                raise WorkPlanError('gate instruction inventory changed; reread status and use its instruction_epoch')
            items = state.get('instruction_items', [])
            end = min(offset + limit, len(items))
            added_ids = set(state.get('instruction_added_ids', []) or [])
            return {'instruction_epoch': epoch, 'items': copy.deepcopy(items[offset:end]),
                    'offset': offset, 'next_offset': end if end < len(items) else None,
                    'total': len(items), 'version': state.get('version', 0),
                    'auto_checked': len(state.get('instruction_auto_items', [])),
                    'added_item_ids': sorted(added_ids),
                    'added_items': copy.deepcopy([row for row in items if row.get('id') in added_ids]),
                    'previous_instructions': copy.deepcopy(state.get('instructions_to_supplement'))}

    def instructions(self, *, epoch: int, text: str, expected_version: int):
        if not isinstance(text, str) or not text.strip():
            raise WorkPlanError('nonempty gate investigation instructions required')
        def change(state):
            if type(epoch) is not int or type(expected_version) is not int:
                raise WorkPlanError('gate instructions require integer epoch and expected_version; read status first')
            if state.get('version', 0) != expected_version:
                raise WorkPlanError('gate state changed; reread status and retry with its version')
            if epoch != int(state.get('instruction_epoch', 0)):
                raise WorkPlanError('gate instruction epoch changed; reread status')
            incoming = text.strip()
            previous = state.get('instructions_to_supplement') or {}
            previous_text = str(previous.get('text') or '').strip() if isinstance(previous, dict) else ''
            # Additions-only epochs keep the prior instructions and accept a
            # supplement for the new items; a full rewrite that already embeds
            # the previous text is stored unchanged.
            stored = previous_text + '\n\n' + incoming if previous_text and previous_text not in incoming else incoming
            state['instructions'] = {'epoch': epoch, 'text': stored}
            state.pop('instructions_to_supplement', None)
            state.pop('instruction_added_ids', None)
            return {'stored': True, 'instruction_epoch': epoch, 'merged_previous': bool(previous_text)}
        return self._change(change)

    def status(self):
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            cycle = state.get('round') or {}
            wait_items = ((cycle.get('items') or []) + (cycle.get('auto_items') or [])
                          if cycle else (state.get('instruction_items') or [])
                          + (state.get('instruction_auto_items') or []))
            # version and instruction_epoch are always present: main stores its
            # instructions with exactly these two values (gate_idle_instructions).
            return {key: copy.deepcopy(state[key]) for key in (
                'instructions', 'idle_since', 'last_trigger_at') if key in state} | {
                    'version': state.get('version', 0), 'instruction_epoch': int(state.get('instruction_epoch', 0)),
                    'round_id': state.get('active_round'), 'report_round_id': cycle.get('id'),
                    'manual': cycle.get('manual') is True,
                    **(_outcome(state, cycle) if cycle else {'total': 0, 'reported': 0}),
                    'instruction_total': len(state.get('instruction_items', [])),
                    'instructions_requested': state.get('instructions_requested'),
                    'added_item_ids': copy.deepcopy(state.get('instruction_added_ids', [])),
                    'auto_checked': len(cycle.get('auto_items') or []) if cycle
                                    else len(state.get('instruction_auto_items') or []),
                    # The round's typed wait checks (work_wait_checks): proposals, not releases.
                    'wait_checks': _wait_summary(wait_items)}

    def report_page(self, *, round_id: str, offset: int = 0, limit: int = 20):
        """Main can read full findings after finish; no lossy notice is the record."""
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise WorkPlanError('gate page requires offset >= 0 and limit between 1 and 100')
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            cycle = _round(state, round_id)
            if not cycle:
                raise WorkPlanError('gate report round unavailable; reread status for its round_id')
            ids = [row['id'] for row in cycle['items']]
            checks = {row['id']: row['wait_check'] for row in cycle['items'] if 'wait_check' in row}
            end = min(offset + limit, len(ids))
            # Each entry also shows its item's typed wait check as observed when
            # the round started (target, met, evidence, release_proposal); main
            # confirms a proposal on the current board before any clear.
            return {'round_id': round_id, 'entries': [{**copy.deepcopy(cycle['reports'].get(
                ident, {'item_id': ident, 'pending': True})), **(
                    {'wait_check': copy.deepcopy(checks[ident])} if ident in checks else {})}
                for ident in ids[offset:end]],
                'offset': offset, 'next_offset': end if end < len(ids) else None,
                'auto_wait_checks': [{'item_id': row['id'], 'wait_check': copy.deepcopy(row['wait_check'])}
                                     for row in cycle.get('auto_items', [])
                                     if isinstance(row.get('wait_check'), dict)],
                **_outcome(state, cycle),
                'error': copy.deepcopy(cycle.get('error'))}

    def page(self, *, round_id: str, offset: int = 0, limit: int = 20):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise WorkPlanError('gate page requires offset >= 0 and limit between 1 and 100')
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            if state.get('active_round') != round_id:
                raise WorkPlanError(_inactive(state, round_id))
            cycle = state['round']
            items = cycle['items']
            end = min(offset + limit, len(items))
            return {'round_id': round_id, 'items': copy.deepcopy(items[offset:end]),
                    'offset': offset, 'next_offset': end if end < len(items) else None,
                    'total': len(items), 'instructions': cycle['instructions']}

    def report(self, *, round_id: str, entries: list[dict[str, Any]]):
        # Every refusal names its items (Betty 2026-12-11: the actor saw only
        # "refused", resent the same rejected entries for 15 minutes and never
        # finished). A refused report stores nothing.
        if not isinstance(entries, list) or not entries:
            raise WorkPlanError('gate report entries must be a nonempty JSON array of {item_id, finding, evidence, source, checked_at, observed} '
                                'objects; got ' + _shape(entries) + '; nothing stored')
        def change(state):
            if state.get('active_round') != round_id:
                raise WorkPlanError(_inactive(state, round_id))
            cycle = state['round']
            ids = {row['id'] for row in cycle['items']}
            incoming = set()
            problems = []
            for entry in entries:
                ident = entry.get('item_id') if isinstance(entry, dict) else None
                if not isinstance(entry, dict):
                    problems.append(_shape(entry) + ': not an {item_id, finding, evidence, source, checked_at, observed} object')
                elif not isinstance(ident, str) or ident not in ids:
                    problems.append(_label(ident) + ": not in this round's manifest")
                elif ident in incoming:
                    problems.append(_label(ident) + ': listed more than once')
                elif not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ('finding', 'evidence')):
                    problems.append(_label(ident) + ': needs nonempty finding and evidence strings '
                                    '(or the explicit lookup failure)')
                elif _provenance_problem(entry):
                    problems.append(_label(ident) + ': ' + _provenance_problem(entry))
                elif cycle['reports'].get(ident) not in (None, _stored(entry, cycle)):
                    problems.append(_label(ident) + ': already reported in this round with different content')
                if isinstance(ident, str):
                    incoming.add(ident)
            if problems:
                raise WorkPlanError('gate report refused, nothing stored: ' + _listed(problems, '; ')
                                    + '. Resend only items from this round\'s manifest that are not reported yet, '
                                      'each once.')
            cycle['reports'].update({entry['item_id']: _stored(entry, cycle) for entry in entries})
            return {'reported': len(cycle['reports']), 'total': len(ids),
                    'coverage_complete': len(cycle['reports']) == len(ids)}
        return self._change(change)

    def finish(self, *, round_id: str):
        def change(state):
            cycle = _round(state, round_id)
            # A repeated finish of the finished round answers as the first one
            # did (Prody 2026-12-10: 13 repeats, each refused as inactive).
            if state.get('active_round') != round_id and cycle.get('id') == round_id and cycle.get('finished'):
                return {'coverage_complete': True, 'reported': len(cycle['reports']), 'already_finished': True}
            if state.get('active_round') != round_id:
                raise WorkPlanError(_inactive(state, round_id))
            cycle = state['round']
            if len(cycle['reports']) != len(cycle['items']):
                missing = [row['id'] for row in cycle['items'] if row['id'] not in cycle['reports']]
                raise WorkPlanError('gate coverage incomplete: %d of %d items not reported (%s); report them, then '
                                    'finish' % (len(missing), len(cycle['items']), _listed(missing, ', ')))
            _end(state, cycle, 'finished')
            return {'coverage_complete': True, 'reported': len(cycle['reports'])}
        return self._change(change)

    def terminate(self, *, round_id: str, reason: str, error: dict[str, Any] | None = None):
        """The host observed the actor end, not proof of complete coverage.

        A cancelled/finished snapshot is immutable, including when its actor
        reports late or the next round has already started.
        """
        def change(state):
            cycle = _round(state, round_id)
            if not cycle:
                raise WorkPlanError('gate report round unavailable; reread status for its round_id')
            if state.get('active_round') == round_id:
                _end(state, cycle, 'incomplete', reason, error=error)
            return {'round_id': round_id, **_outcome(state, cycle)}
        return self._change(change)

    def pending_reports(self):
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            return [cycle['id'] for cycle in [*(state.get('rounds') or {}).values(), state.get('round') or {}]
                    if cycle.get('report_pending')]

    def report_staged(self, *, round_id: str):
        """The durable notice receipt owns delivery now; never clear before that write."""
        def change(state):
            cycle = _round(state, round_id)
            if cycle:
                cycle.pop('report_pending', None)
            return {'staged': bool(cycle)}
        return self._change(change)
