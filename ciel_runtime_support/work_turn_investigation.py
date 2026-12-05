"""Main-authored, session-bound read-only investigation contracts and reports.

This store never receives a Work board writer or worker execution capability.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

from .channel_message_repository import exclusive_file_lock

MAX_BYTES = 2 * 1024 * 1024
BATCH = 16
SCOPE = re.compile(r'claude:[A-Za-z0-9_-]{1,200}\Z')
INSTRUCTION_FIELDS = {'item_id', 'item_pin', 'objective', 'lookup', 'criteria', 'limits'}
REPORT_FIELDS = {'item_id', 'facts', 'sources', 'delta', 'unknowns', 'decision_needed'}
_PRIORITY_ORDER = {'P0': 0, 'P1': 1, 'P2': 2, 'P3': 3, 'P4': 4, 'P5': 5}
_OPEN_LEASE_STATES = frozenset(('reserved', 'running', 'waiting_input', 'submitted',
                                'verifying', 'reviewing', 'accepted', 'cleanup_pending'))


def enabled(config, scope):
    section = config.get('work_turn_investigation') or {}
    return scope in section.get('enabled_scopes', [])


def item_pin(board, node):
    nodes = {row['id']: row for row in board.get('nodes', [])}
    chain, seen = [], set()
    while node is not None:
        if node['id'] in seen:
            raise ValueError('cyclic Work ancestry')
        seen.add(node['id'])
        chain.append({k: node.get(k) for k in ('id', 'parent_id', 'created_at', 'title', 'note', 'refs', 'ref', 'phase')})
        node = nodes.get(node.get('parent_id'))
    return hashlib.sha256(json.dumps(chain, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _root_for(nodes, node):
    seen = set()
    current = node
    while current is not None and current.get('parent_id') is not None:
        if current['id'] in seen:
            break
        seen.add(current['id'])
        parent = nodes.get(current.get('parent_id'))
        if parent is None:
            break
        current = parent
    return current


def open_items(board, *, leases=None, reviews=None, scope=None, priority=None):
    nodes = {row['id']: row for row in board.get('nodes', [])}
    leases_by_item = {}
    for ident, lease in (leases or {}).items():
        if not isinstance(lease, dict):
            continue
        if scope is not None and lease.get('scope') != scope:
            continue
        if lease.get('state') not in _OPEN_LEASE_STATES:
            continue
        leases_by_item.setdefault(lease.get('item_id'), []).append({
            'lease_id': lease.get('id') or ident, 'state': lease.get('state'),
            'slot': bool(lease.get('slot')), 'host_id': lease.get('host_id'),
            'role': lease.get('role'), 'rework': lease.get('rework', 0),
        })
    reviews_by_item = {}
    for ident, review in (reviews or {}).items():
        if not isinstance(review, dict):
            continue
        if scope is not None and review.get('scope') != scope:
            continue
        if review.get('state') not in ('pending', 'deciding'):
            continue
        reviews_by_item.setdefault(review.get('item_id'), []).append({
            'lease_id': review.get('lease_id') or ident,
            'state': review.get('state'), 'decision': review.get('decision'),
        })
    rows = []
    for row in board.get('nodes', []):
        if row.get('status') in ('done', 'cancelled'):
            continue
        root = _root_for(nodes, row)
        prio = ''
        if priority is not None and root is not None:
            try:
                prio = str(priority(root) or '')
            except Exception:
                prio = str((root or {}).get('priority') or '')
        elif root is not None:
            prio = str(root.get('priority') or '')
        entry = {
            'item_id': row['id'], 'parent_id': row.get('parent_id'), 'item_pin': item_pin(board, row),
            'priority': prio, 'title': str(row.get('title', ''))[:400], 'status': row.get('status'),
            'waiting_on': str(row.get('waiting_on', '') or '')[:200], 'blocked': bool(row.get('blocked', False)),
        }
        if row.get('ref'):
            entry['ref'] = str(row['ref'])[:120]
        if row.get('refs'):
            entry['refs'] = [str(x)[:120] for x in row['refs'][:10]]
        if isinstance(row.get('release_hint'), dict):
            entry['release_hint'] = {k: str(v)[:400] for k, v in row['release_hint'].items()
                                     if k in ('condition', 'lookup', 'prompt') and isinstance(v, str)}
        if row.get('note'):
            entry['note'] = str(row['note'])[:600]
        if row.get('progress'):
            entry['progress'] = str(row['progress'])[:400]
        if row['id'] in leases_by_item:
            entry['leases'] = leases_by_item[row['id']][:4]
        if row['id'] in reviews_by_item:
            entry['reviews'] = reviews_by_item[row['id']][:4]
        rows.append(entry)
    rows.sort(key=lambda item: (_PRIORITY_ORDER.get(item['priority'], 9), item['item_id']))
    return rows


def validate_decision(decision):
    allowed = {'action', 'kind', 'summary', 'reply', 'ask_main', 'investigation_report'}
    if (type(decision) is not dict or set(decision) - allowed
            or decision.get('action') != 'answer' or decision.get('kind') != 'info'
            or decision.get('ask_main') is not True
            or not isinstance(decision.get('investigation_report'), list)
            or any(not isinstance(decision.get(k), str) or not decision[k].strip() for k in ('summary', 'reply'))):
        raise ValueError('investigator is report-only; main decides and executes')


def format_report_notice(summary, report):
    stale = ' [STALE: board or instructions changed during investigation]' if report.get('stale') else ''
    header = f"[Ciel Turn Investigation] round={str(report.get('round_id') or '')[:12]}{stale}\n{str(summary).strip()[:1000]}"
    body = json.dumps(report.get('entries') or [], ensure_ascii=False)
    return header + '\n' + body + '\nMain decides and executes any wait release, fork recovery, rework, or review.'


class InvestigationStore:
    def __init__(self, state_dir, scope):
        if not isinstance(scope, str) or not SCOPE.fullmatch(scope):
            raise ValueError('exact Claude conversation required')
        self.path = Path(state_dir) / 'sessions' / hashlib.sha256(scope.encode()).hexdigest()[:24] / 'turn-investigation.json'
        self.scope = scope

    def _sqlite_location(self):
        return self.path.parent.parent.parent / 'work-state.db', self.path.parent.name

    def _sqlite_enabled(self):
        from .work_sqlite_store import is_sqlite_authoritative
        db, scope = self._sqlite_location()
        return is_sqlite_authoritative(db, 'turn_investigation:' + scope)

    def migrate_storage(self, *, writers_quiesced=False):
        from .work_sqlite_store import migrate_json_document
        db, scope = self._sqlite_location()
        result = migrate_json_document(db, 'turn_investigation', scope, self.path, self.read,
                                       writers_quiesced=writers_quiesced, authority_key='turn_investigation:' + scope)
        return result

    def read(self):
        if self._sqlite_enabled():
            from .work_sqlite_store import read_document
            db, scope = self._sqlite_location()
            doc = read_document(db, 'turn_investigation', scope)
            if doc is None:
                return {'schema': 1, 'scope': self.scope, 'version': 0, 'instructions': {},
                        'requested': '', 'cursor': 0, 'last_at': 0, 'round': None, 'reports': []}
            if doc.get('schema') != 1 or doc.get('scope') != self.scope:
                raise ValueError('invalid investigation state')
            return doc
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {'schema': 1, 'scope': self.scope, 'version': 0, 'instructions': {},
                    'requested': '', 'cursor': 0, 'last_at': 0, 'round': None, 'reports': []}
        if len(raw) > MAX_BYTES:
            raise ValueError('investigation byte limit')
        doc = json.loads(raw)
        if doc.get('schema') != 1 or doc.get('scope') != self.scope:
            raise ValueError('invalid investigation state')
        return doc

    def _change(self, apply, expected=None):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with exclusive_file_lock(self.path):
            doc = self.read()
            if expected is not None and doc['version'] != expected:
                raise ValueError('investigation changed; reread')
            before = copy.deepcopy(doc)
            result = apply(doc)
            if doc != before:
                doc['version'] += 1
                if self._sqlite_enabled():
                    from .work_sqlite_store import save_document
                    db, scope = self._sqlite_location()
                    save_document(db, 'turn_investigation', scope, doc, version=doc['version'])
                else:
                    raw = json.dumps(doc, ensure_ascii=False, allow_nan=False).encode()
                    if len(raw) > MAX_BYTES:
                        raise ValueError('investigation byte limit')
                    tmp = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
                    try:
                        tmp.write_bytes(raw)
                        os.replace(tmp, self.path)
                    finally:
                        tmp.unlink(missing_ok=True)
            return {**result, 'version': doc['version']}

    def status(self, board, *, leases=None, reviews=None, priority=None):
        doc = self.read()
        items = open_items(board, leases=leases, reviews=reviews, scope=self.scope, priority=priority)
        return {'version': doc['version'], 'scope': self.scope, 'items': items,
                'instructions': doc['instructions'], 'round': doc['round'], 'reports': doc['reports']}

    def instructions(self, board, entries, *, expected_version):
        if type(entries) is not list or not 1 <= len(entries) <= 64:
            raise ValueError('1-64 instruction entries required')
        current = {row['item_id']: row for row in open_items(board)}
        clean = {}
        for entry in entries:
            if type(entry) is not dict or set(entry) != INSTRUCTION_FIELDS:
                raise ValueError('exact investigation instruction fields required')
            if any(not isinstance(value, str) or not value.strip() or len(value) > 4000 for value in entry.values()):
                raise ValueError('bounded nonempty investigation instructions required')
            ident = entry['item_id']
            if ident in clean or current.get(ident, {}).get('item_pin') != entry['item_pin']:
                raise ValueError('instruction target changed or duplicated')
            clean[ident] = copy.deepcopy(entry)

        def apply(doc):
            for ident, entry in clean.items():
                doc['instructions'][ident] = {**entry, 'revision': doc['version'] + 1}
            doc['requested'] = ''
            return {'stored': sorted(clean)}
        return self._change(apply, expected_version)

    def record_receipt(self, round_id, receipt_id):
        if not isinstance(receipt_id, str) or not receipt_id:
            return {'recorded': False}

        def apply(doc):
            active = doc['round']
            if active and active.get('round_id') == round_id:
                active['receipt_id'] = receipt_id
                return {'recorded': True}
            return {'recorded': False}
        return self._change(apply)

    def prepare(self, board, *, interval, now=None, leases=None, reviews=None, priority=None, active_in_inbox=None):
        now = time.time() if now is None else now

        def apply(doc):
            active = doc['round']
            if active and active['state'] == 'pending':
                still_live = active_in_inbox is not False and (now - active['at'] < 1800)
                if still_live:
                    return {'state': 'in_flight', 'round_id': active['round_id']}
                active['state'] = 'expired'
            if interval <= 0 or now - doc['last_at'] < interval:
                return {'state': 'not_due'}
            items = open_items(board, leases=leases, reviews=reviews, scope=self.scope, priority=priority)
            if not items:
                return {'state': 'no_items'}
            cursor = doc['cursor'] % len(items)
            batch = (items[cursor:] + items[:cursor])[:BATCH]
            missing = [row for row in batch if doc['instructions'].get(row['item_id'], {}).get('item_pin') != row['item_pin']]
            if missing:
                key = hashlib.sha256(json.dumps(
                    [{'item_id': r['item_id'], 'item_pin': r['item_pin']} for r in missing],
                    sort_keys=True).encode()).hexdigest()
                if doc['requested'] == key:
                    return {'state': 'awaiting_instructions'}
                doc['requested'] = key
                return {'state': 'instructions_required', 'items': missing, 'total_open': len(items)}
            manifest = [{**row, 'instruction': doc['instructions'][row['item_id']]} for row in batch]
            round_id = uuid.uuid4().hex
            doc['round'] = {'round_id': round_id, 'at': now, 'state': 'pending', 'items': manifest}
            doc['last_at'] = now
            doc['cursor'] = (cursor + len(batch)) % len(items)
            return {'state': 'ready', 'round_id': round_id, 'items': manifest,
                    'total_open': len(items), 'batch_count': len(manifest)}
        return self._change(apply)

    def report(self, board, round_id, entries):
        if type(entries) is not list or not 1 <= len(entries) <= BATCH:
            raise ValueError('bounded investigation report required')
        for entry in entries:
            if type(entry) is not dict or set(entry) != REPORT_FIELDS:
                raise ValueError('report-only investigation fields required')
            if any(not isinstance(value, str) or len(value) > 4000 for value in entry.values()):
                raise ValueError('bounded investigation report text required')
            if not entry['facts'].strip() or not (entry['sources'].strip() or entry['unknowns'].strip()):
                raise ValueError('facts and evidence or explicit unknown required')

        def apply(doc):
            active = doc['round']
            if not active or active['round_id'] != round_id:
                raise ValueError('unknown investigation round')
            if active['state'] == 'reported':
                prior = next(row for row in doc['reports'] if row['round_id'] == round_id)
                if prior['entries'] != entries:
                    raise ValueError('investigation report changed')
                return prior
            if {r['item_id'] for r in entries} != {r['item_id'] for r in active['items']} or len(entries) != len(active['items']):
                raise ValueError('report must cover the exact investigation batch')
            current = {row['item_id']: row for row in open_items(board)}
            stale = any(current.get(r['item_id'], {}).get('item_pin') != r['item_pin']
                        or doc['instructions'].get(r['item_id']) != r['instruction'] for r in active['items'])
            result = {'round_id': round_id, 'entries': copy.deepcopy(entries), 'stale': stale,
                      'reported_at': time.time(), 'delivery': 'pending'}
            active['state'] = 'reported'
            doc['reports'] = (doc['reports'] + [result])[-16:]
            return result
        return self._change(apply)

    def mark_delivery(self, round_id, state):
        if state not in ('appended', 'read') or not isinstance(round_id, str) or not round_id:
            return {'updated': False}

        def apply(doc):
            for row in reversed(doc['reports']):
                if row.get('round_id') != round_id:
                    continue
                if row.get('delivery') == 'read' and state == 'appended':
                    return {'updated': False, 'delivery': 'read'}
                if row.get('delivery') == state:
                    return {'updated': False, 'delivery': state}
                row['delivery'] = state
                return {'updated': True, 'delivery': state}
            return {'updated': False}
        return self._change(apply)
