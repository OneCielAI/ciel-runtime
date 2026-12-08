"""Pure policy for the unified idle gate checker.

Observations, not polling, advance activity/instruction generations. The caller
persists the returned state with its existing session store transaction.
"""
from __future__ import annotations

import copy
from typing import Any

DEFAULT_IDLE_MINUTES = 10
AGED_WAIT_SECONDS = 30 * 60
LIVE_FORK_STATES = frozenset(('pending', 'starting', 'running', 'resuming'))
IDLE_FORK_STATES = frozenset(('waiting', 'idle', 'completed', 'failed', 'killed'))


def forks_known(forks):
    """A failed or future engine status is unknown, not proof of zero work."""
    return isinstance(forks, list) and all(isinstance(row, dict)
        and isinstance(row.get('status'), str)
        and row['status'] in LIVE_FORK_STATES | IDLE_FORK_STATES for row in forks)


def waiting_items(board: dict[str, Any]) -> list[dict[str, Any]]:
    """An exhaustive inventory; never use continuation previews or rotation."""
    return [copy.deepcopy(row) for row in board.get('nodes', [])
            if row.get('status') not in ('done', 'cancelled')
            and (str(row.get('waiting_on') or '').strip() or row.get('status') == 'blocked')]


def observe(state: dict[str, Any], board: dict[str, Any], *, now: float,
            activity_epoch: str, fork_epoch: str, main_idle: bool,
            forks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Record known inactivity and exact/first-observed blocked durations.

    ``None`` means unavailable native/ledger observations, never zero forks.
    Epochs are caller-owned observations; a poll must not manufacture an epoch.
    """
    out = copy.deepcopy(state)
    items = waiting_items(board)
    old = out.get('inventory', {})
    inventory = {}
    for row in items:
        ident = row['id']
        condition = [str(row.get('waiting_on') or ''), row.get('status') == 'blocked']
        prior = old.get(ident)
        stamp = row.get('wait_condition_since')
        known = type(stamp) in (int, float) and 0 <= stamp <= now
        transition_changed = (known and prior and prior.get('age_basis') == 'transition'
                              and prior.get('since') != stamp)
        if prior and prior.get('condition') == condition and not transition_changed:
            inventory[ident] = prior
        else:
            inventory[ident] = {'condition': condition, 'since': stamp if known else now,
                                'age_basis': 'transition' if known else 'first_observed'}
    released = any(ident not in inventory or inventory[ident]['condition'] != value['condition']
                   or (inventory[ident]['age_basis'] == value.get('age_basis') == 'transition'
                       and inventory[ident]['since'] != value['since'])
                   for ident, value in old.items())
    live_now = forks_known(forks) and any(row['status'] in LIVE_FORK_STATES for row in forks)
    fork_changed = ((out.get('fork_epoch') is not None and out['fork_epoch'] != fork_epoch)
                    or (live_now and not out.get('forks_active', False)))
    out['forks_active'] = live_now
    # New targets need an explicit scope confirmation from main; silently
    # reusing instructions written for a smaller inventory can miss them.
    added = bool(set(inventory) - set(old)) and (
        bool(out.get('instructions')) or 'instructions_requested' in out)
    if released or fork_changed or added:
        out['instruction_epoch'] = int(out.get('instruction_epoch', 0)) + 1
        if added and not released and not fork_changed and out.get('instructions'):
            out['instructions_to_supplement'] = copy.deepcopy(out['instructions'])
        else:
            out.pop('instructions_to_supplement', None)
        out.pop('instructions', None)
        out.pop('instructions_requested', None)
    activity_changed = out.get('activity_epoch') != activity_epoch
    live = not forks_known(forks) or any(row.get('status') in LIVE_FORK_STATES for row in forks)
    if not main_idle or live:
        out['idle_since'] = None
    elif activity_changed or fork_changed or out.get('idle_since') is None:
        out['idle_since'] = now
    out.update(inventory=inventory, activity_epoch=activity_epoch, fork_epoch=fork_epoch)
    return out


def due(state: dict[str, Any], *, now: float, idle_minutes: int = DEFAULT_IDLE_MINUTES,
        enabled: bool = True, main_idle: bool, forks: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Both trigger reasons share inactivity, zero-fork and single-flight gates."""
    if not enabled:
        return {'state': 'disabled'}
    if not main_idle:
        return {'state': 'main_active'}
    if not forks_known(forks):
        return {'state': 'fork_state_unknown'}
    if any(row.get('status') in LIVE_FORK_STATES for row in forks):
        return {'state': 'fork_active'}
    if type(idle_minutes) is not int or not 1 <= idle_minutes <= 1440:
        return {'state': 'invalid_interval'}
    since = state.get('idle_since')
    if since is None or now - since < idle_minutes * 60:
        return {'state': 'not_idle_long_enough'}
    if state.get('active_round'):
        return {'state': 'in_flight'}
    last = state.get('last_trigger_at')
    if last is not None and now - last < idle_minutes * 60:
        return {'state': 'not_due'}
    epoch = int(state.get('instruction_epoch', 0))
    instructions = state.get('instructions') or {}
    if instructions.get('epoch') != epoch or not str(instructions.get('text') or '').strip():
        return {'state': 'awaiting_instructions' if state.get('instructions_requested') == epoch
                else 'instructions_required', 'instruction_epoch': epoch}
    aged = any(now - row['since'] >= AGED_WAIT_SECONDS
               for row in state.get('inventory', {}).values())
    return {'state': 'ready', 'instruction_epoch': epoch,
            'reasons': ['idle', 'aged_wait'] if aged else ['idle'],
            'item_ids': list(state.get('inventory', {}))}
