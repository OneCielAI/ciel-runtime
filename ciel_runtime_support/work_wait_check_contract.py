"""The versioned release_hint.check contract: validation and JSON schema only.

A leaf module (no support imports). The board (work_plan_tree), question
receipts (work_parallel_receipts) and tool schemas validate with it, while the
evaluator (work_wait_checks) reads the board and ledger; keeping the contract
here keeps the support import graph acyclic.
"""
from __future__ import annotations

import copy
from typing import Any

KINDS = ('external', 'item_done', 'capacity_available', 'urgent_released', 'all')
MAX_CHECKS = 16
INVALID = 'invalid release_hint.check; use version 1 and an exact typed target'


class CheckError(ValueError):
    """A release_hint.check outside the version-1 contract."""


def normalize_check(value: Any, *, nested: bool = False) -> dict[str, Any]:
    def fail():
        raise CheckError(INVALID)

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
