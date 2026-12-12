"""Versioned, explicit wait checks; pure observations, never wait release or approval.

Legacy condition/lookup text is intentionally opaque. Only an explicitly typed
internal check can produce a release proposal, which main must recheck against
the current board before using the existing wait-clear path.
"""
from __future__ import annotations

import copy
from typing import Any

KINDS = ('external', 'item_done', 'capacity_available', 'urgent_released', 'all')
MAX_CHECKS = 16


def normalize_check(value: Any, *, nested: bool = False) -> dict[str, Any]:
    from .work_plan_tree import WorkPlanError

    def fail():
        raise WorkPlanError('invalid release_hint.check; use version 1 and an exact typed target')

    if type(value) is not dict or type(value.get('version')) is not int or value['version'] != 1:
        fail()
    kind = value.get('kind')
    fields = {
        'external': {'source', 'target'}, 'item_done': {'item_id'},
        'capacity_available': {'priority'}, 'urgent_released': {'root_id'}, 'all': {'checks'},
    }
    if type(kind) is not str or kind not in fields or set(value) != {'version', 'kind'} | fields[kind]:
        fail()
    if kind == 'all':
        checks = value['checks']
        if nested or type(checks) is not list or not 1 <= len(checks) <= MAX_CHECKS:
            fail()
        return {'version': 1, 'kind': kind,
                'checks': [normalize_check(check, nested=True) for check in checks]}
    for field in fields[kind]:
        text = value[field]
        limit = 1200 if field == 'target' else 200
        if (type(text) is not str or not text.strip() or len(text) > limit
                or '\x00' in text or text != ' '.join(text.split())):
            fail()
    if kind == 'capacity_available' and value['priority'] not in ('P1', 'P2', 'P3', 'P4', 'P5'):
        fail()
    return copy.deepcopy(value)


def check_schema() -> dict[str, Any]:
    """The same additive JSON contract for every release_hint tool surface.

    Flat (no oneOf, which no other tool schema here uses); the per-kind exact
    field set is enforced by ``normalize_check`` on every write.
    """
    def text(limit):
        return {'type': 'string', 'minLength': 1, 'maxLength': limit}

    def shape(kinds, extra):
        return {'type': 'object', 'additionalProperties': False, 'required': ['version', 'kind'],
                'properties': {'version': {'type': 'integer', 'enum': [1]},
                               'kind': {'type': 'string', 'enum': list(kinds)},
                               'source': text(200), 'target': text(1200), 'item_id': text(200),
                               'priority': {'type': 'string', 'enum': ['P1', 'P2', 'P3', 'P4', 'P5']},
                               'root_id': text(200), **extra}}

    single = shape(KINDS[:-1], {})
    return shape(KINDS, {'checks': {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHECKS, 'items': single}})


def release_hint_schema() -> dict[str, Any]:
    return {'type': 'object', 'additionalProperties': False,
            'required': ['condition', 'lookup'], 'properties': {
                'condition': {'type': 'string', 'maxLength': 600},
                'lookup': {'type': 'string', 'maxLength': 600},
                'prompt': {'type': 'string', 'maxLength': 400},
                'check': {**check_schema(), 'description': (
                    'Optional version-1 typed check. external: source + exact target (URL, message/run ID or file '
                    'path). item_done: item_id. capacity_available: priority. urgent_released: root_id. all: checks '
                    '(each one of the above). An internal check must cover the whole release condition; an '
                    'external or unknown part keeps it unverified. A met check is a proposal for main, never a '
                    'release, approval or permission to run.')}}}


def _evaluate(check, board, *, ledger, scope, total_limit, excluded_lease_ids):
    kind = check['kind']
    by_id = {node['id']: node for node in board.get('nodes', [])}
    if kind == 'external':
        return None, {'reason': 'external lookup required', 'source': check['source'], 'target': check['target']}
    if kind == 'item_done':
        node = by_id.get(check['item_id'])
        return (None if node is None else node.get('status') == 'done'), {
            'item_id': check['item_id'], 'status': node.get('status') if node else None}
    if kind == 'urgent_released':
        from . import work_plan_tree as tree
        root = by_id.get(check['root_id'])
        if root is None or root.get('parent_id') is not None:
            return None, {'root_id': check['root_id'], 'reason': 'exact root unavailable'}
        holding = False
        if board.get('active_root') == root['id'] and root.get('urgent') is True and root['status'] != 'done':
            roots, available, _, _ = tree._runnable_by_root(board, by_id)
            holding = any(row['id'] == root['id'] and candidates for row, candidates in zip(roots, available))
        return not holding, {'root_id': root['id'], 'active_root': board.get('active_root'),
                             'urgent': root.get('urgent') is True, 'status': root['status'], 'holding': bool(holding)}
    if kind == 'capacity_available':
        # A missing observation (including the P0 sidecar) is not zero usage.
        if (not isinstance(ledger, dict) or not isinstance(scope, str) or not scope
                or type(total_limit) is not int or total_limit < 1
                or type(excluded_lease_ids) not in (set, frozenset)
                or any(type(ident) is not str for ident in excluded_lease_ids)):
            return None, {'reason': 'exact ledger, scope, total limit and P0 exclusions required'}
        from .work_parallel import WorkParallelError, active_by_priority, validate
        try:
            validate(ledger)
        except (WorkParallelError, KeyError, TypeError, ValueError):
            return None, {'reason': 'ledger observation invalid'}
        counts = active_by_priority(ledger['leases'], scope=scope, excluded_lease_ids=excluded_lease_ids)
        policy = ledger['policy']
        priority = check['priority']
        met = (policy['enabled'] and not policy['paused'] and counts[priority] < policy['priority_limits'][priority]
               and sum(counts.values()) < total_limit)
        return met, {'ledger_version': ledger['version'], 'scope': scope, 'priority': priority,
                     'active': counts[priority], 'limit': policy['priority_limits'][priority],
                     'total_active': sum(counts.values()), 'total_limit': total_limit,
                     'enabled': policy['enabled'], 'paused': policy['paused'],
                     'excluded_lease_ids': sorted(excluded_lease_ids)}
    results = [_evaluate(child, board, ledger=ledger, scope=scope, total_limit=total_limit,
                         excluded_lease_ids=excluded_lease_ids) for child in check['checks']]
    met = None if any(result[0] is None for result in results) else all(result[0] for result in results)
    return met, {'checks': [{'check': child, 'met': result[0], 'evidence': result[1]}
                            for child, result in zip(check['checks'], results)]}


def evaluate_waits(board: dict[str, Any], *, ledger=None, scope=None, total_limit=None,
                   excluded_lease_ids=None) -> list[dict[str, Any]]:
    """Return exhaustive typed/legacy wait observations and bounded CAS proposals.

    ``met=None`` means unverified, not false or released. The evaluator performs
    no external I/O and never interprets condition, lookup, note or waiting_on.
    Capacity proves slot room only, not every dispatch gate or a slot reservation.
    """
    from .work_gate_policy import waiting_items
    from .work_plan_tree import WorkPlanError
    rows = []
    for node in waiting_items(board):
        raw = (node.get('release_hint') or {}).get('check')
        check, met, evidence = None, None, {'reason': 'legacy text requires explicit verification'}
        if raw is not None:
            try:
                check = normalize_check(raw)
                met, evidence = _evaluate(check, board, ledger=ledger, scope=scope, total_limit=total_limit,
                                          excluded_lease_ids=excluded_lease_ids)
            except WorkPlanError:
                evidence = {'reason': 'unsupported or invalid typed check; explicit verification required'}
        row = {'item_id': node['id'], 'waiting_on': node.get('waiting_on', ''),
               'board_version': board.get('version'), 'check': check, 'met': met, 'evidence': evidence}
        if met is True:
            row['release_proposal'] = {'id': node['id'], 'waiting_on': node.get('waiting_on', ''),
                                       'status': node['status'], 'release_hint': copy.deepcopy(node['release_hint']),
                                       'expected_version': board.get('version')}
        rows.append(row)
    return rows


def _kinds(check: Any) -> set[str]:
    if type(check) is not dict:
        return set()
    return {check.get('kind'), *(kind for child in check.get('checks') or [] for kind in _kinds(child))}


def host_wait_checks(board: dict[str, Any], config: Any, identity: str) -> list[dict[str, Any]]:
    """``evaluate_waits`` with this session's ledger, read only when a capacity check needs it.

    An unreadable ledger leaves capacity unverified (``met=None``). An
    unavailable P0 sidecar excludes nothing, so P0 forks then count as busy:
    that can only withhold a proposal, never make one.
    """
    from .work_gate_policy import waiting_items
    if not any('capacity_available' in _kinds((row.get('release_hint') or {}).get('check'))
               for row in waiting_items(board)):
        return evaluate_waits(board)
    settings = config if isinstance(config, dict) else None
    try:
        from .work_parallel import _p0_active_lease_ids
        from .work_parallel_mcp import ledger
        from .work_parallel_total import limit
        store = ledger(settings)
        observed = dict(ledger=store.read(), excluded_lease_ids=_p0_active_lease_ids(store.path),
                        total_limit=limit(settings))
    except Exception:  # noqa: BLE001 - an unreadable ledger is an unverified capacity check
        observed = {}
    return evaluate_waits(board, scope=identity, **observed)


def annotate(items: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gate inventory items, each with its ``wait_check`` observation; nothing else changes."""
    by_id = {row['item_id']: row for row in rows}
    out = []
    for item in items:
        row = by_id.get(item.get('id'))
        out.append({**item, 'wait_check': {key: copy.deepcopy(row[key]) for key in (
            'board_version', 'check', 'met', 'evidence', 'release_proposal') if key in row}} if row else item)
    return out


def summary(items: list[dict[str, Any]], limit: int = 20) -> dict[str, Any]:
    """Counts of a round's wait checks and the first item ids with a release proposal."""
    checks = [(item.get('id'), item['wait_check']) for item in items if isinstance(item.get('wait_check'), dict)]
    proposals = [ident for ident, check in checks if check.get('met') is True]
    return {'met': len(proposals), 'unmet': sum(check.get('met') is False for _, check in checks),
            'unverified': sum(check.get('met') is None for _, check in checks),
            'proposals': proposals[:limit]}
