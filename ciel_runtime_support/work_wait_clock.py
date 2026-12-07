"""Persist wait-condition transitions at the common board write boundary."""
from __future__ import annotations


def condition(row):
    if row.get('status') in ('done', 'cancelled'):
        return None
    wait = str(row.get('waiting_on') or '').strip()
    blocked = row.get('status') == 'blocked'
    return [wait, blocked] if wait or blocked else None


def stamp_transitions(before, after, *, now):
    """Notes/progress preserve age; old unknown waits get no invented date."""
    prior = {row['id']: row for row in before.get('nodes', [])}
    for row in after.get('nodes', []):
        old = prior.get(row['id'], {})
        current = condition(row)
        if current is None:
            row.pop('wait_condition_since', None)
        elif current != condition(old):
            row['wait_condition_since'] = now
        elif 'wait_condition_since' in old:
            row['wait_condition_since'] = old['wait_condition_since']
        else:
            row.pop('wait_condition_since', None)
