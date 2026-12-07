import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ciel_runtime_support import work_live_settings, work_mcp_tools, work_turn_investigation as inv
from ciel_runtime_support.work_plan_store import session_work_plan_store


SECRET = 'inv-host-secret-' * 3
ANDY = 'claude:andy-exact'
OTHER = 'claude:other-session'


def _config(scopes=None, *, minutes=10, side_on=True):
    return {
        'work_mode': True,
        'work_side_intake': {'enabled': side_on},
        'work_gate_check': {'minutes': minutes},
        'work_turn_investigation': {'enabled_scopes': list(scopes or [])},
        'work_parallel_host': {'token': SECRET, 'capability_ready': True},
    }


def _seed_board(state_dir: Path, scope: str, nodes=None):
    store = session_work_plan_store(state_dir, scope)
    if nodes is None:
        nodes = [
            {'id': 'root', 'parent_id': None, 'title': 'Goal', 'status': 'in_progress',
             'note': 'Goal scope', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '100',
             'refs': ['100'], 'urgent': False, 'created_at': 1.0, 'updated_at': 1.0,
             'phase': 'executing', 'priority': 'P1'},
            {'id': 'n1', 'parent_id': 'root', 'title': 'Waiting item', 'status': 'pending',
             'note': 'Check PR', 'progress': '', 'evidence': '', 'waiting_on': 'CI pass', 'ref': '101',
             'refs': ['101'], 'urgent': False, 'created_at': 2.0, 'updated_at': 2.0},
            {'id': 'n2', 'parent_id': 'root', 'title': 'Blocked item', 'status': 'blocked',
             'note': 'Need review', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '102',
             'refs': ['102'], 'urgent': False, 'created_at': 3.0, 'updated_at': 3.0, 'blocked': True},
            {'id': 'n_done', 'parent_id': 'root', 'title': 'Completed', 'status': 'done',
             'note': '', 'progress': '', 'evidence': 'ok', 'waiting_on': '', 'ref': '',
             'refs': [], 'urgent': False, 'created_at': 4.0, 'updated_at': 4.0},
        ]
    store.transaction(lambda doc: doc.update(phase='executing', active_root='root', nodes=nodes))
    return store


def _mcp(state_dir: Path, config: dict, name: str, args: dict):
    result = work_mcp_tools.dispatch_work_tool(
        1, name, args, state_dir=state_dir, load_config=lambda: config,
        save_config=lambda c: config.update(c),
        respond=lambda _id, text, is_error=False: {'text': text, 'is_error': is_error},
    )
    return result


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.board = {'nodes': [{'id': 'root', 'parent_id': None, 'title': 'Goal', 'status': 'pending', 'created_at': 1},
                                {'id': 'task', 'parent_id': 'root', 'title': 'Task', 'status': 'pending', 'created_at': 2}]}

    def test_scopes_are_default_off_and_exact(self):
        self.assertFalse(inv.enabled({}, ANDY))
        cfg = {'work_turn_investigation': {'enabled_scopes': [ANDY]}}
        self.assertTrue(inv.enabled(cfg, ANDY))
        self.assertFalse(inv.enabled(cfg, OTHER))

    def test_missing_instructions_requested_once_and_contract_pinned(self):
        service = inv.InvestigationStore(self.root, ANDY)
        first = service.prepare(self.board, interval=600, now=1000)
        self.assertEqual('instructions_required', first['state'])
        self.assertEqual('awaiting_instructions', service.prepare(self.board, interval=600, now=1001)['state'])
        entries = [{'item_id': row['item_id'], 'item_pin': row['item_pin'], 'objective': 'Check actual state',
                    'lookup': 'Read exact fixture source', 'criteria': 'Compare fixture condition', 'limits': 'Read only'}
                   for row in first['items']]
        service.instructions(self.board, entries, expected_version=first['version'])
        ready = service.prepare(self.board, interval=600, now=1002)
        self.assertEqual('ready', ready['state'])
        self.assertEqual('in_flight', service.prepare(self.board, interval=600, now=1003)['state'])
        self.assertEqual(2, len(ready['items']))
        report = [{'item_id': r['item_id'], 'facts': 'Observed fixture', 'sources': 'fixture:1',
                   'delta': 'none', 'unknowns': '', 'decision_needed': 'main decides'} for r in ready['items']]
        result = service.report(self.board, ready['round_id'], report)
        self.assertFalse(result['stale'])
        self.assertEqual('not_due', service.prepare(self.board, interval=600, now=1004)['state'])

    def test_mutation_and_wrong_item_report_refused(self):
        service = inv.InvestigationStore(self.root, ANDY)
        with self.assertRaises(ValueError):
            service.report(self.board, 'missing', [{'item_id': 'task', 'release_waits': ['task']}])

    def test_semantic_pin_ignores_progress_but_tracks_task_scope(self):
        row = self.board['nodes'][1]
        before = inv.item_pin(self.board, row)
        row['progress'] = 'ordinary progress'
        self.assertEqual(before, inv.item_pin(self.board, row))
        row['note'] = 'different assignment'
        self.assertNotEqual(before, inv.item_pin(self.board, row))

    def test_large_board_rotates_batches_without_starvation(self):
        nodes = [{'id': 'root', 'parent_id': None, 'title': 'Root', 'status': 'in_progress', 'priority': 'P1', 'created_at': 1}]
        nodes += [{'id': f'n{i:02d}', 'parent_id': 'root', 'title': f'Item {i}', 'status': 'pending', 'created_at': i + 2}
                  for i in range(20)]
        board = {'nodes': nodes}
        service = inv.InvestigationStore(self.root, ANDY)
        all_open = inv.open_items(board)
        self.assertEqual(21, len(all_open))
        entries = [{'item_id': r['item_id'], 'item_pin': r['item_pin'], 'objective': 'o',
                    'lookup': 'l', 'criteria': 'c', 'limits': 'read only'} for r in all_open]
        service.instructions(board, entries, expected_version=0)
        first = service.prepare(board, interval=60, now=1000)
        self.assertEqual('ready', first['state'])
        self.assertEqual(inv.BATCH, len(first['items']))
        service.report(board, first['round_id'], [
            {'item_id': r['item_id'], 'facts': 'f', 'sources': 's', 'delta': '', 'unknowns': '', 'decision_needed': 'none'}
            for r in first['items']])
        second = service.prepare(board, interval=60, now=1061)
        self.assertEqual('ready', second['state'])
        covered = {r['item_id'] for r in first['items']} | {r['item_id'] for r in second['items']}
        self.assertEqual({r['item_id'] for r in all_open}, covered)

    def test_stale_report_flagged_when_board_changes_mid_round(self):
        service = inv.InvestigationStore(self.root, ANDY)
        first = service.prepare(self.board, interval=60, now=1000)
        entries = [{'item_id': r['item_id'], 'item_pin': r['item_pin'], 'objective': 'o',
                    'lookup': 'l', 'criteria': 'c', 'limits': 'read only'} for r in first['items']]
        service.instructions(self.board, entries, expected_version=first['version'])
        ready = service.prepare(self.board, interval=60, now=1001)
        self.board['nodes'][1]['note'] = 'changed mid-investigation'
        report = service.report(self.board, ready['round_id'], [
            {'item_id': r['item_id'], 'facts': 'f', 'sources': 's', 'delta': 'd', 'unknowns': '', 'decision_needed': 'm'}
            for r in ready['items']])
        self.assertTrue(report['stale'])
        self.assertIn('[STALE:', inv.format_report_notice('sum', report))

    # The separate turn-end investigator lane was retired by the unified idle
    # gate (2026-12-06). These tests pin the retirement: an enabled scope list
    # queues no investigator event, and its setting is refused with guidance.
    def _tick(self, cfg, scope):
        result = _mcp(self.root, cfg, 'work_side_gate_check',
                      {'session_id': scope, '_host': {'token': SECRET}, 'idle': True,
                       'forks_running': 0, 'turn_end': True})
        self.assertFalse(result['is_error'], result['text'])
        return json.loads(result['text'])

    def _no_investigation_receipts(self, scope):
        from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
        rows = SideIntakeInbox(self.root, scope).pending(limit=50)
        kinds = [((r.get('route') or {}).get('source_kind')) for r in rows]
        self.assertNotIn('turn_investigation', kinds)
        return rows

    def test_enabled_scope_queues_no_investigator_with_side_on(self):
        cfg = _config([ANDY], side_on=True)
        _seed_board(self.root, ANDY)
        payload = self._tick(cfg, ANDY)
        self.assertNotIn('investigation_lane', payload)
        self.assertNotIn('investigation', payload)
        self.assertIn('gate_lane', payload)
        self._no_investigation_receipts(ANDY)

    def test_enabled_scope_queues_no_investigator_with_side_off(self):
        cfg = _config([ANDY], side_on=False)
        _seed_board(self.root, ANDY)
        _seed_board(self.root, OTHER)
        for scope in (ANDY, OTHER):
            payload = self._tick(cfg, scope)
            self.assertNotIn('investigation_lane', payload)
            self._no_investigation_receipts(scope)

    def test_gate_round_is_the_only_side_event_of_a_tick(self):
        cfg = _config([ANDY], side_on=False)
        _seed_board(self.root, ANDY)
        payload = self._tick(cfg, ANDY)
        rows = self._no_investigation_receipts(ANDY)
        if payload['gate_lane'].get('queued'):
            self.assertEqual({payload['gate_lane']['receipt_id']}, {r['receipt_id'] for r in rows})
        # A legacy main tool call for the old lane still answers (history readable).
        status = _mcp(self.root, cfg, 'work_side_investigation',
                      {'session_id': ANDY, '_host': {'token': SECRET}, 'operation': 'status'})
        self.assertFalse(status['is_error'], status['text'])

    def test_retired_scope_setting_is_refused_with_recovery_and_kept(self):
        cfg = _config([ANDY])
        with self.assertRaises(Exception) as raised:
            work_live_settings.settings(cfg, {'key': 'work_turn_investigation_scopes',
                                              'value': json.dumps([OTHER])}, lambda c: cfg.update(c))
        text = str(raised.exception)
        for hint in ('retired', 'work_gate_check_minutes', 'work_gate_check_enabled',
                     'work_side_investigation', 'unified=true', 'report-page'):
            self.assertIn(hint, text)
        self.assertEqual([ANDY], cfg['work_turn_investigation']['enabled_scopes'])
