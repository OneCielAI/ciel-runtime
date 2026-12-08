"""Persistent unified checker cycles, instructions and exhaustive report pages."""
from __future__ import annotations

import copy
import hashlib
import uuid
from pathlib import Path
from typing import Any

from .channel_message_repository import exclusive_file_lock
from .work_gate_check_record import GateCheckRecord
from .work_gate_policy import due, forks_known, observe, waiting_items
from .work_plan_tree import WorkPlanError


class GateCycle:
    def __init__(self, state_dir: Path | str, identity: str):
        if not isinstance(identity, str) or not identity.startswith('claude:') or not identity[7:]:
            raise WorkPlanError('exact Claude conversation required')
        scope = hashlib.sha256(identity.encode()).hexdigest()[:24]
        self.record = GateCheckRecord(state_dir, scope)

    def _change(self, fn):
        with exclusive_file_lock(self.record.lock_path):
            record = self.record.read() or {}
            state = copy.deepcopy(record.get('unified') or {})
            result = fn(state)
            if state != record.get('unified'):
                state['version'] = int((record.get('unified') or {}).get('version', 0)) + 1
                self.record.write({**record, 'unified': state})
            return {**result, 'version': state.get('version', 0)}

    def poll(self, board: dict[str, Any], *, now: float, activity_epoch: str,
             fork_epoch: str, main_idle: bool, forks: list[dict[str, Any]] | None,
             idle_minutes: int = 10, enabled: bool = True):
        def change(state):
            previous_epoch = int(state.get('instruction_epoch', 0))
            activity_changed = state.get('activity_epoch') not in (None, activity_epoch)
            observed = observe(state, board, now=now, activity_epoch=activity_epoch,
                               fork_epoch=fork_epoch, main_idle=main_idle, forks=forks)
            state.clear()
            state.update(observed)
            # A running round cannot retain authority across resumed work.
            if (not enabled or not main_idle or activity_changed or not forks_known(forks)
                    or any(f.get('status') in ('pending', 'starting', 'running', 'resuming') for f in forks)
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
                result.update(round_id=ident, total=len(state['round']['items']))
            return result
        return self._change(change)

    def cancel(self, *, round_id: str):
        """Release a cycle whose durable inbox admission failed, permitting retry."""
        def change(state):
            if state.get('active_round') == round_id:
                state['last_cancelled_round'] = state.pop('active_round')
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
            return {key: copy.deepcopy(state[key]) for key in (
                'version', 'instruction_epoch', 'instructions', 'idle_since', 'last_trigger_at') if key in state} | {
                    'round_id': state.get('active_round'), 'report_round_id': cycle.get('id'),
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
                raise WorkPlanError('gate round no longer active; stop this investigation')
            cycle = state['round']
            items = cycle['items']
            end = min(offset + limit, len(items))
            return {'round_id': round_id, 'items': copy.deepcopy(items[offset:end]),
                    'offset': offset, 'next_offset': end if end < len(items) else None,
                    'total': len(items), 'instructions': cycle['instructions']}

    def report(self, *, round_id: str, entries: list[dict[str, Any]]):
        if not isinstance(entries, list) or not entries:
            raise WorkPlanError('gate report requires nonempty entries')
        def change(state):
            if state.get('active_round') != round_id:
                raise WorkPlanError('gate round no longer active; stop this investigation')
            cycle = state['round']
            ids = {row['id'] for row in cycle['items']}
            incoming = set()
            for entry in entries:
                ident = entry.get('item_id') if isinstance(entry, dict) else None
                if ident not in ids or ident in incoming:
                    raise WorkPlanError('gate report item missing from manifest or duplicated')
                if not all(isinstance(entry.get(k), str) and entry[k].strip()
                           for k in ('finding', 'evidence')):
                    raise WorkPlanError('each gate item needs finding and evidence or explicit lookup failure')
                prior = cycle['reports'].get(ident)
                if prior is not None and prior != entry:
                    raise WorkPlanError('gate report already stored with different content')
                incoming.add(ident)
            cycle['reports'].update({entry['item_id']: copy.deepcopy(entry) for entry in entries})
            return {'reported': len(cycle['reports']), 'total': len(ids),
                    'coverage_complete': len(cycle['reports']) == len(ids)}
        return self._change(change)

    def finish(self, *, round_id: str):
        def change(state):
            if state.get('active_round') != round_id:
                raise WorkPlanError('gate round no longer active; reread status')
            cycle = state['round']
            if len(cycle['reports']) != len(cycle['items']):
                raise WorkPlanError('gate coverage incomplete; read remaining manifest pages and report every item')
            state.pop('active_round')
            cycle['finished'] = True
            return {'coverage_complete': True, 'reported': len(cycle['reports'])}
        return self._change(change)
