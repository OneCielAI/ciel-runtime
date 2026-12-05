import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ciel_runtime_support import side_intake_mcp, work_live_settings, work_mcp_tools, work_turn_investigation as inv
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

    def test_end_to_end_mcp_gate_investigator_is_report_only_and_exact_scoped(self):
        self._investigator_report_flow(side_on=True)

    def test_investigator_runs_and_reports_with_external_sse_side_disabled(self):
        self._investigator_report_flow(side_on=False)

    def test_same_tick_queues_gate_and_investigator_independently(self):
        cfg = _config([ANDY], side_on=False)
        store = _seed_board(self.root, ANDY)
        service = inv.InvestigationStore(self.root, ANDY)
        items = inv.open_items(store.read())
        service.instructions(store.read(), [
            {'item_id': r['item_id'], 'item_pin': r['item_pin'], 'objective': 'Verify',
             'lookup': 'fixture', 'criteria': 'exact evidence', 'limits': 'read only'}
            for r in items], expected_version=0)
        result = _mcp(self.root, cfg, 'work_side_gate_check',
                      {'session_id': ANDY, '_host': {'token': SECRET}, 'idle': True,
                       'forks_running': 0, 'turn_end': True})
        self.assertFalse(result['is_error'], result['text'])
        payload = json.loads(result['text'])
        self.assertTrue(payload['gate_lane']['queued'])
        self.assertTrue(payload['investigation_lane']['queued'])
        self.assertNotEqual(payload['gate_lane']['receipt_id'], payload['investigation_lane']['receipt_id'])
        from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
        inbox = SideIntakeInbox(self.root, ANDY)
        external = inbox.receive('external SSE stays disabled', 'sse:disabled')
        claims = [side_intake_mcp.run('work_side_claim', {'owner': 'host', '_host': {'token': SECRET}},
                                     cfg, self.root, ANDY, store)['claim'] for _ in range(3)]
        self.assertEqual({payload['gate_lane']['receipt_id'], payload['investigation_lane']['receipt_id']},
                         {c['receipt_id'] for c in claims if c})
        self.assertIsNone(claims[-1])
        self.assertIsNone(inbox._load(external['receipt_id']).get('processing'))

    def _investigator_report_flow(self, *, side_on):
        cfg = _config([ANDY], minutes=10, side_on=side_on)
        store = _seed_board(self.root, ANDY)
        _seed_board(self.root, OTHER)
        host = {'token': SECRET}

        # Other session is NOT enabled for investigator even in same workspace config.
        other_res = _mcp(self.root, cfg, 'work_side_gate_check',
                         {'session_id': OTHER, '_host': host, 'idle': True, 'forks_running': 0, 'turn_end': True})
        self.assertFalse(other_res['is_error'])
        other_payload = json.loads(other_res['text'])
        self.assertNotIn('investigation', other_payload)
        self.assertTrue(other_payload['gate_lane']['queued'])
        self.assertFalse(other_payload['investigation_lane']['queued'])
        self.assertEqual('scope_disabled', other_payload['investigation_lane']['reason'])

        # Forged worker cannot write investigation instructions.
        forged = _mcp(self.root, cfg, 'work_side_investigation',
                      {'session_id': ANDY, '_host': {**host, 'agent_id': 'worker-1'}, 'operation': 'status'})
        self.assertTrue(forged['is_error'])

        # First Andy gate check asks main for instructions covering all open items (done excluded),
        # while the periodic gate checker runs in its own lane without being replaced.
        ask = _mcp(self.root, cfg, 'work_side_gate_check',
                   {'session_id': ANDY, '_host': host, 'idle': True, 'forks_running': 0, 'turn_end': True})
        self.assertFalse(ask['is_error'])
        ask_payload = json.loads(ask['text'])
        self.assertFalse(ask_payload['investigation_lane']['queued'])
        self.assertTrue(ask_payload['gate_lane']['queued'])
        gate_receipt_id = ask_payload['gate_lane']['receipt_id']
        self.assertEqual('instructions_required', ask_payload['investigation']['state'])
        ids = {r['item_id'] for r in ask_payload['investigation']['items']}
        self.assertEqual({'root', 'n1', 'n2'}, ids)

        # Main writes instructions.
        entries = [{'item_id': r['item_id'], 'item_pin': r['item_pin'], 'objective': 'Verify status',
                    'lookup': 'Read fixture thread', 'criteria': 'Report exact delta', 'limits': 'Read only'}
                   for r in ask_payload['investigation']['items']]
        saved = _mcp(self.root, cfg, 'work_side_investigation',
                     {'session_id': ANDY, '_host': host, 'operation': 'instructions',
                      'entries': entries, 'expected_version': ask_payload['investigation']['version']})
        self.assertFalse(saved['is_error'], saved['text'])

        # Next gate check queues one turn_investigation event even while the
        # gate lane's previous round is still pending.
        queued = _mcp(self.root, cfg, 'work_side_gate_check',
                      {'session_id': ANDY, '_host': host, 'idle': True, 'forks_running': 0, 'turn_end': True})
        self.assertFalse(queued['is_error'])
        queued_payload = json.loads(queued['text'])
        self.assertTrue(queued_payload['queued'])
        self.assertTrue(queued_payload['investigation_lane']['queued'])
        self.assertFalse(queued_payload['gate_lane']['queued'])
        self.assertEqual('previous_round_pending', queued_payload['gate_lane']['reason'])
        receipt_id = queued_payload['investigation_lane']['receipt_id']

        # Gate and investigator claim concurrently in separate lanes.
        first_claim = side_intake_mcp.run('work_side_claim', {'owner': 'actor-gate', '_host': host}, cfg, self.root, ANDY, store)
        second_claim = side_intake_mcp.run('work_side_claim', {'owner': 'actor-inv', '_host': host}, cfg, self.root, ANDY, store)
        claims_by_id = {c['claim']['receipt_id']: c for c in (first_claim, second_claim) if c.get('claim')}
        self.assertEqual({gate_receipt_id, receipt_id}, set(claims_by_id))
        claim = claims_by_id[receipt_id]
        self.assertEqual(['action', 'kind', 'summary', 'reply', 'ask_main', 'investigation_report'],
                         claim['claim']['decision_fields'])
        self.assertIn('조사원', claim['settings']['gate_instruction'])
        gen = claim['claim']['generation']

        # Any mutation decision is refused at understanding and resolve without mutating board.
        board_before = store.read()
        with self.assertRaisesRegex(Exception, 'report-only'):
            side_intake_mcp.run('work_side_understanding', {
                '_host': {**host, 'receipt_id': receipt_id, 'generation': gen}, 'state': 'prepare',
                'understanding': 'Attempted wait release', 'expected_version': board_before['version'],
                'decision': {'action': 'update', 'kind': 'request', 'item_id': 'n1', 'summary': 's', 'reply': 'r',
                             'release_waits': [{'id': 'n1', 'waiting_on': 'CI pass'}]},
            }, cfg, self.root, ANDY, store)
        self.assertEqual(board_before['version'], store.read()['version'])

        # Valid report-only proposal succeeds, preserves board untouched, and produces clean main notice.
        report_entries = [{'item_id': r['item_id'], 'facts': 'Verified ' + r['item_id'], 'sources': 'walkie:100',
                           'delta': 'unchanged', 'unknowns': '', 'decision_needed': 'main review'}
                          for r in ask_payload['investigation']['items']]
        decision = {'action': 'answer', 'kind': 'info', 'ask_main': True,
                    'summary': 'Checked 3 open items', 'reply': 'Summary for main',
                    'investigation_report': report_entries}
        prep = side_intake_mcp.run('work_side_understanding', {
            '_host': {**host, 'receipt_id': receipt_id, 'generation': gen}, 'state': 'prepare',
            'understanding': 'Investigating 3 open items for main review', 'expected_version': board_before['version'],
            'decision': decision,
        }, cfg, self.root, ANDY, store)
        self.assertNotIn('arguments', prep)  # No external Walkie message sent.
        resolved = side_intake_mcp.run('work_side_resolve', {
            '_host': {**host, 'receipt_id': receipt_id, 'generation': gen},
            'decision': decision, 'expected_version': board_before['version'],
        }, cfg, self.root, ANDY, store)
        self.assertEqual(board_before['version'], store.read()['version'])
        self.assertIn('[Ciel Turn Investigation]', resolved['main_notice'])
        self.assertIn('Verified n1', resolved['main_notice'])
        # Notice append updates the report delivery field from pending -> appended.
        ev_id = resolved['receipt']['receipt_id']
        wake_host = {'_host': {**host}}
        prep_wake = side_intake_mcp.run('work_side_wake', {**wake_host, 'event_id': ev_id, 'state': 'notice_prepare',
                                                           'owner_nonce': 'own-1', 'text': resolved['main_notice']},
                                        cfg, self.root, ANDY, store)
        aid = prep_wake['attempt_id']
        side_intake_mcp.run('work_side_wake', {**wake_host, 'event_id': ev_id, 'state': 'notice_appended',
                                               'attempt_id': aid, 'owner_nonce': 'own-1', 'receipt': 'rcpt-1'},
                            cfg, self.root, ANDY, store)
        self.assertEqual('appended', inv.InvestigationStore(self.root, ANDY).read()['reports'][-1]['delivery'])

    def test_live_setting_validates_and_persists_exact_scopes(self):
        cfg = _config()
        applied = work_live_settings.settings(cfg, {'key': 'work_turn_investigation_scopes', 'value': json.dumps([ANDY])}, lambda c: cfg.update(c))
        self.assertTrue(inv.enabled(cfg, ANDY))
        self.assertFalse(inv.enabled(cfg, OTHER))
        rows = {row['key']: row for row in applied['settings']}
        self.assertEqual(json.dumps([ANDY]), rows['work_turn_investigation_scopes']['value'])
        with self.assertRaises(Exception):
            work_live_settings.settings(cfg, {'key': 'work_turn_investigation_scopes', 'value': 'not-json'}, lambda c: cfg.update(c))
        with self.assertRaises(Exception):
            work_live_settings.settings(cfg, {'key': 'work_turn_investigation_scopes', 'value': json.dumps(['invalid'])}, lambda c: cfg.update(c))
        self.assertIsNotNone(applied)
