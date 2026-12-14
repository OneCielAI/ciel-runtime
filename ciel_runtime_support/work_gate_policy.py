"""Pure policy for the gate checker.

The checker runs after main's turn ended, with no native Work fork running and
no activity for the configured interval, when at least one item waits or is
blocked (user 2026-12-06, 2026-12-08, 2026-12-09). The host sends observations
at its boundaries (turn end, fork end, turn start, spawn); the caller persists
the returned state with its existing session store transaction.
"""
from __future__ import annotations

import copy
from typing import Any

DEFAULT_IDLE_MINUTES = 10
LIVE_FORK_STATES = frozenset(('pending', 'starting', 'running', 'resuming'))
IDLE_FORK_STATES = frozenset(('waiting', 'idle', 'completed', 'failed', 'killed'))


def forks_known(forks):
    """A failed or future engine status is unknown, not proof of zero work."""
    return isinstance(forks, list) and all(isinstance(row, dict)
        and isinstance(row.get('status'), str)
        and row['status'] in LIVE_FORK_STATES | IDLE_FORK_STATES for row in forks)


def waiting_items(board: dict[str, Any]) -> list[dict[str, Any]]:
    """An exhaustive inventory; never use continuation previews or rotation.

    A recorded wait or a blocked status is a gate. A pending item with only a
    release hint is not: Work dispatch runs it. An item under a goal carries that
    goal's id, title, priority and refs (its source thread), as the gate rows of
    the removed rounds did.
    """
    nodes = board.get('nodes', [])
    by_id = {row.get('id'): row for row in nodes}

    def goal_of(row):
        seen = set()
        while row.get('parent_id') in by_id and row.get('id') not in seen:
            seen.add(row.get('id'))
            row = by_id[row['parent_id']]
        return row

    items = []
    for row in nodes:
        if row.get('status') in ('done', 'cancelled') or not (
                str(row.get('waiting_on') or '').strip() or row.get('status') == 'blocked'):
            continue
        item = copy.deepcopy(row)
        goal = goal_of(row)
        if goal is not row:
            item['goal'] = {'id': goal.get('id'), 'title': goal.get('title', ''),
                            'priority': goal.get('priority', ''), 'refs': list(goal.get('refs') or [])}
        items.append(item)
    return items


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
    changed_existing = any(
        ident in inventory and (inventory[ident]['condition'] != value['condition']
                                or (inventory[ident]['age_basis'] == value.get('age_basis') == 'transition'
                                    and inventory[ident]['since'] != value.get('since')))
        for ident, value in old.items())
    removed_ids = [ident for ident in old if ident not in inventory]
    released = any(ident not in inventory or inventory[ident]['condition'] != value['condition']
                   or (inventory[ident]['age_basis'] == value.get('age_basis') == 'transition'
                       and inventory[ident]['since'] != value['since'])
                   for ident, value in old.items())
    live_now = forks_known(forks) and any(row['status'] in LIVE_FORK_STATES for row in forks)
    fork_changed = ((out.get('fork_epoch') is not None and out['fork_epoch'] != fork_epoch)
                    or (live_now and not out.get('forks_active', False)))
    out['forks_active'] = live_now
    # New targets and changed waits need an explicit scope confirmation from
    # main; silently reusing instructions written for a smaller inventory can
    # miss them. Items that only LEFT the waiting inventory narrow the same
    # scope, so the stored instructions stay valid without a rewrite (Celly
    # 2026-12-14: a single release forced main to reread all 32 items).
    added_ids = sorted(set(inventory) - set(old))
    added = bool(added_ids) and (
        bool(out.get('instructions')) or 'instructions_requested' in out)
    if fork_changed or added or changed_existing:
        out['instruction_epoch'] = int(out.get('instruction_epoch', 0)) + 1
        if added and not removed_ids and not changed_existing and not fork_changed and out.get('instructions'):
            out['instructions_to_supplement'] = copy.deepcopy(out['instructions'])
            out['instruction_added_ids'] = added_ids
        else:
            out.pop('instructions_to_supplement', None)
            out.pop('instruction_added_ids', None)
        out.pop('instructions', None)
        out.pop('instructions_requested', None)
    elif removed_ids:
        out.pop('instructions_to_supplement', None)
        out.pop('instruction_added_ids', None)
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
    """Whether a round starts now. ``due_in`` (seconds) tells the host when to ask again.

    After a round the same instructions run again once another interval passed,
    as long as no fork ran and nothing was released (either one advances the
    instruction epoch in ``observe`` and main is asked again).
    """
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
    if not state.get('inventory'):
        return {'state': 'no_waiting_items'}
    since = state.get('idle_since')
    if since is None or now - since < idle_minutes * 60:
        start = now if since is None else since
        return {'state': 'not_idle_long_enough', 'due_in': max(1, int(start + idle_minutes * 60 - now) + 1)}
    if state.get('active_round'):
        return {'state': 'in_flight'}
    last = state.get('last_trigger_at')
    if last is not None and now - last < idle_minutes * 60:
        return {'state': 'not_due', 'due_in': max(1, int(last + idle_minutes * 60 - now) + 1)}
    epoch = int(state.get('instruction_epoch', 0))
    instructions = state.get('instructions') or {}
    if instructions.get('epoch') != epoch or not str(instructions.get('text') or '').strip():
        return {'state': 'awaiting_instructions' if state.get('instructions_requested') == epoch
                else 'instructions_required', 'instruction_epoch': epoch}
    return {'state': 'ready', 'instruction_epoch': epoch, 'item_ids': list(state.get('inventory', {}))}
