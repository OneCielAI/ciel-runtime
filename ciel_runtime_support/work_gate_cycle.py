"""The gate checker's persistent cycle: observations, main's instructions, rounds and report pages."""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from .channel_message_repository import exclusive_file_lock
from .work_gate_check import EVENT_PREFIX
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



def _inactive(state: dict[str, Any], round_id: Any) -> str:
    """Why a round id is not the active round, in words the actor can act on."""
    cycle = state.get('round') or {}
    if cycle.get('id') == round_id and cycle.get('finished'):
        return 'gate round %s is already finished; nothing more to report. End with the decision JSON.' % round_id
    if state.get('last_cancelled_round') == round_id:
        return ('gate round no longer active: it was cancelled because main or a Work fork became active; '
                'stop this investigation')
    return 'gate round no longer active; stop this investigation'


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
             idle_minutes: int = 10, enabled: bool = True, host_start: bool = False):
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
                    state['last_cancelled_round'] = state.pop('active_round')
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
                    state['last_cancelled_round'] = state.pop('active_round')
            result = due(state, now=now, idle_minutes=idle_minutes, enabled=enabled,
                         main_idle=main_idle, forks=forks)
            if result['state'] == 'instructions_required':
                state['instructions_requested'] = result['instruction_epoch']
                state['instruction_items'] = waiting_items(board)
                result['total'] = len(state['instruction_items'])
            elif result['state'] == 'ready':
                ident = uuid.uuid4().hex
                state['active_round'] = ident
                state['round'] = {'id': ident, 'epoch': result['instruction_epoch'],
                                  'items': waiting_items(board), 'reports': {}, 'at': now,
                                  'instructions': state['instructions']['text']}
                state['last_trigger_at'] = now
                result.update(round_id=ident, total=len(state['round']['items']), trigger='idle')
            return result
        return self._change(change)

    def run(self, board: dict[str, Any], *, now: float, prompt: str = ''):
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
            items = waiting_items(board)
            if not items:
                return {'state': 'no_waiting_items'}
            epoch = int(state.get('instruction_epoch', 0))
            stored = state.get('instructions') or {}
            current = str(stored.get('text') or '').strip() if stored.get('epoch') == epoch else ''
            extra = prompt.strip()
            if not current and not extra:
                raise WorkPlanError('gate check needs instructions: pass a prompt, or let main store its instructions first')
            text = '\n\n'.join(part for part in (
                current, ('Operator instructions for this run: ' + extra) if current and extra else extra) if part)
            ident = uuid.uuid4().hex
            state['active_round'] = ident
            state['round'] = {'id': ident, 'epoch': epoch, 'items': items, 'reports': {}, 'at': now,
                              'instructions': text, 'manual': True}
            return {'state': 'ready', 'round_id': ident, 'total': len(items), 'instruction_epoch': epoch,
                    'trigger': 'manual'}
        return self._change(change)

    def manual(self, round_id: str) -> bool:
        """Whether ``round_id`` is the current round and an operator started it."""
        with exclusive_file_lock(self.record.lock_path):
            cycle = ((self.record.read() or {}).get('unified') or {}).get('round') or {}
            return cycle.get('id') == round_id and cycle.get('manual') is True

    def cancel(self, *, round_id: str):
        """Release a cycle whose durable inbox admission failed, permitting retry."""
        def change(state):
            if state.get('active_round') == round_id:
                state['last_cancelled_round'] = state.pop('active_round')
                if (state.get('round') or {}).get('manual') is not True:
                    state.pop('last_trigger_at', None)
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
            return {'instruction_epoch': epoch, 'items': copy.deepcopy(items[offset:end]),
                    'offset': offset, 'next_offset': end if end < len(items) else None,
                    'total': len(items), 'version': state.get('version', 0),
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
            state['instructions'] = {'epoch': epoch, 'text': text.strip()}
            state.pop('instructions_to_supplement', None)
            return {'stored': True, 'instruction_epoch': epoch}
        return self._change(change)

    def status(self):
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            cycle = state.get('round') or {}
            # version and instruction_epoch are always present: main stores its
            # instructions with exactly these two values (gate_idle_instructions).
            return {key: copy.deepcopy(state[key]) for key in (
                'instructions', 'idle_since', 'last_trigger_at') if key in state} | {
                    'version': state.get('version', 0), 'instruction_epoch': int(state.get('instruction_epoch', 0)),
                    'round_id': state.get('active_round'), 'report_round_id': cycle.get('id'),
                    'manual': cycle.get('manual') is True,
                    'total': len(cycle.get('items', [])), 'reported': len(cycle.get('reports', {})),
                    'instruction_total': len(state.get('instruction_items', [])),
                    'instructions_requested': state.get('instructions_requested')}

    def report_page(self, *, round_id: str, offset: int = 0, limit: int = 20):
        """Main can read full findings after finish; no lossy notice is the record."""
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise WorkPlanError('gate page requires offset >= 0 and limit between 1 and 100')
        with exclusive_file_lock(self.record.lock_path):
            state = (self.record.read() or {}).get('unified') or {}
            cycle = state.get('round') or {}
            if cycle.get('id') != round_id:
                raise WorkPlanError('gate report round unavailable; reread status for its round_id')
            ids = [row['id'] for row in cycle['items']]
            end = min(offset + limit, len(ids))
            return {'round_id': round_id, 'entries': [copy.deepcopy(cycle['reports'].get(
                ident, {'item_id': ident, 'pending': True})) for ident in ids[offset:end]],
                'next_offset': end if end < len(ids) else None, 'total': len(ids),
                'cancelled': state.get('last_cancelled_round') == round_id,
                'finished': cycle.get('finished', False)}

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
            raise WorkPlanError('gate report entries must be a nonempty JSON array of {item_id, finding, evidence} '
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
                    problems.append(_shape(entry) + ': not an {item_id, finding, evidence} object')
                elif not isinstance(ident, str) or ident not in ids:
                    problems.append(_label(ident) + ": not in this round's manifest")
                elif ident in incoming:
                    problems.append(_label(ident) + ': listed more than once')
                elif not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ('finding', 'evidence')):
                    problems.append(_label(ident) + ': needs nonempty finding and evidence strings '
                                    '(or the explicit lookup failure)')
                elif cycle['reports'].get(ident) not in (None, entry):
                    problems.append(_label(ident) + ': already reported in this round with different content')
                if isinstance(ident, str):
                    incoming.add(ident)
            if problems:
                raise WorkPlanError('gate report refused, nothing stored: ' + _listed(problems, '; ')
                                    + '. Resend only items from this round\'s manifest that are not reported yet, '
                                      'each once.')
            cycle['reports'].update({entry['item_id']: copy.deepcopy(entry) for entry in entries})
            return {'reported': len(cycle['reports']), 'total': len(ids),
                    'coverage_complete': len(cycle['reports']) == len(ids)}
        return self._change(change)

    def finish(self, *, round_id: str):
        def change(state):
            cycle = state.get('round') or {}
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
            state.pop('active_round')
            cycle['finished'] = True
            return {'coverage_complete': True, 'reported': len(cycle['reports'])}
        return self._change(change)


def queue_round(state_dir: Path | str, identity: str, cycle: GateCycle, answer: dict[str, Any]) -> dict[str, Any]:
    """Admit a started round as one side receipt; a failed admission releases the round."""
    from .side_intake_service import receive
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
    return {**answer, 'queued': True, 'receipt_id': receipt['receipt_id']}
