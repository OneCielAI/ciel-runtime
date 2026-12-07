"""Idle gate re-check and live-item relay (user requirements 2026-11-15).

Real backend: the MCP dispatch (dispatch_work_tool) onto the real session Work
store and the durable side inbox in a temporary directory.
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_gate_check as gate
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.side_work_decision import apply, validate
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool
from ciel_runtime_support.work_plan_store import WorkPlanStore, session_work_plan_store

HOST = {'token': 'x' * 40}


class GateCheckUnitTests(unittest.TestCase):
    def test_source_binding_distinguishes_thread_and_conversation(self):
        from ciel_runtime_support.work_gate_threads import bind, source_bindings
        state = Path(self.tmp.name)
        for node, conversation, root in [('n1', 'room-a', '42'), ('n2', 'room-b', '42'), ('n3', 'room-a', '43')]:
            bind(state, 'claude:parent', node, conversation, root)
        self.assertEqual({'matches': ['n1'], 'excluded': ['n2', 'n3']}, source_bindings(
            state, 'claude:parent', {'conversation_id': 'room-a', 'root_id': '42'}))
        self.assertEqual({'matches': [], 'excluded': []}, source_bindings(
            state, 'claude:other', {'conversation_id': 'room-a', 'root_id': '42'}))

    def test_interval_default_off_and_bounds(self):
        # User 2026-11-19: the default is 10 minutes (was 5).
        config = {}
        self.assertEqual(10, gate.minutes(config))
        gate.set_minutes(config, '5')
        self.assertEqual({'work_gate_check': {'minutes': 5}}, config)
        gate.set_minutes(config, '10')
        self.assertEqual({}, config)
        gate.set_minutes(config, 'off')
        self.assertEqual(0, gate.minutes(config))
        gate.set_minutes(config, 'reset')
        self.assertEqual({}, config)
        for bad in ('1441', '-1', 'soon'):
            with self.assertRaises(ValueError):
                gate.set_minutes(config, bad)
        self.assertEqual(10, gate.minutes({'work_gate_check': {'minutes': 99999}}))
        self.assertEqual(10, gate.minutes({'work_gate_check': {'minutes': True}}))

    def test_default_interval_is_ten_minutes_and_no_gates_queue_nothing(self):
        # User 2026-11-19: no blocked or waiting item, no side check; 10 minutes apart.
        store, ids = self._doc()
        first = gate.due({}, store.read(), None, now=1000.0)
        state = {'at': first['at'], 'digest': first['digest']}
        self.assertEqual(10, first['interval_minutes'])
        self.assertIsNone(gate.due({}, store.read(), state, now=1000.0 + 599))
        self.assertIsNotNone(gate.due({}, store.read(), state, now=1000.0 + 600))
        for node_id in (ids['wait'], ids['blocked']):
            store.transaction(lambda d, n=node_id: tree.update_node(d, n, status='done', evidence='cleared'))
        self.assertEqual([], gate.gates(store.read()))
        for later in (1000.0 + 600, 1000.0 + 6000, 1000.0 + 86400):
            self.assertIsNone(gate.due({}, store.read(), state, now=later))

    def _doc(self):
        store = WorkPlanStore(Path(self.tmp.name) / 'board.json')
        doc, first = store.transaction(lambda d: tree.add_node(d, None, 'active goal'))
        doc, wait = store.transaction(lambda d: tree.add_node(d, first, 'deploy', waiting_on='CI run 42 green'))
        doc, other = store.transaction(lambda d: tree.add_node(d, None, 'queued goal'))
        doc, blocked = store.transaction(lambda d: tree.add_node(d, other, 'needs key'))
        store.transaction(lambda d: tree.update_node(d, blocked, status='blocked'))
        doc, done = store.transaction(lambda d: tree.add_node(d, first, 'old wait', waiting_on='x'))
        store.transaction(lambda d: tree.update_node(d, done, status='done', evidence='checked'))
        return store, {'first': first, 'wait': wait, 'other': other, 'blocked': blocked, 'done': done}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_blocker_instruction_matches_the_side_contract_and_reaches_main(self):
        # Stage 3, 2026-11-17: the event text asked for "action advise" while the
        # side instruction says "Legacy advise is not used" and a request must
        # create/update/prioritize; advise with kind request is refused.
        from ciel_runtime_support.side_intake_settings import DEFAULT_SIDE_INSTRUCTION
        store, ids = self._doc()
        text = gate.event_text(gate.gates(store.read()), 5)
        self.assertNotIn("action advise", text)
        self.assertNotIn("advise", DEFAULT_SIDE_INSTRUCTION)
        self.assertIn("읽기 전용", text)
        with self.assertRaisesRegex(tree.WorkPlanError, "a request must create, update or prioritize Work"):
            validate({"action": "advise", "kind": "request", "item_id": ids["blocked"], "summary": "s", "reply": "r"})
        key = hashlib.sha256(b"gate-blocker").hexdigest()
        result = apply(store, key, {"action": "update", "kind": "request", "item_id": ids["blocked"],
                                    "note": "key now issued (ticket 9)", "summary": "key issued",
                                    "reply": "Key issued; main can resume."}, store.read()["version"],
                       gate_check=True)
        # User 2026-11-18: a gated update no longer hands off to main.
        self.assertEqual("not_required", result["handoff"])
        self.assertEqual("blocked", next(n for n in store.read()["nodes"] if n["id"] == ids["blocked"])["status"])

    def test_each_gate_carries_its_latest_progress_note_and_update_time(self):
        # Andy 2026-11-23: a fresh side actor has no conversation, and the gate
        # line carried only the wait and the last evidence. It released n2582
        # on a narrower approval while main's progress said the rest stayed held.
        store, ids = self._doc()
        store.transaction(lambda d: tree.update_node(
            d, ids['wait'], progress='MAIN: only the 120px comparison is approved; the rest stays held',
            note='scope note: deploy after review 7'))
        row = next(row for row in gate.gates(store.read()) if row['id'] == ids['wait'])
        self.assertIn('rest stays held', row['progress'])
        self.assertGreater(row['updated_at'], 0)
        text = gate.event_text([row], 10)
        self.assertIn('  아이템 progress(최신): MAIN: only the 120px comparison is approved; the rest stays held', text)
        self.assertIn('  아이템 note(최신): scope note: deploy after review 7', text)
        self.assertIn('  마지막 갱신: ' + gate.time.strftime('%m-%d %H:%MZ', gate.time.gmtime(row['updated_at'])), text)

    def test_gates_list_waits_and_blocks_active_goal_first(self):
        store, ids = self._doc()
        rows = gate.gates(store.read())
        self.assertEqual([ids['wait'], ids['blocked']], [row['id'] for row in rows])
        self.assertEqual(('CI run 42 green', False, ids['first']),
                         (rows[0]['waiting_on'], rows[0]['blocked'], rows[0]['root_id']))
        self.assertTrue(rows[1]['blocked'])
        # A finished goal's leftover waits are not gates.
        store.transaction(lambda d: tree.update_node(d, ids['blocked'], status='done', evidence='checked'))
        store.transaction(lambda d: tree.update_node(d, ids['other'], status='done', evidence='checked'))
        self.assertEqual([ids['wait']], [row['id'] for row in gate.gates(store.read())])

    def test_gates_are_ordered_p0_then_p1_then_the_rest(self):
        # KOBE hotfix 2026-11-18: the active goal used to come first whatever its
        # priority. Effective priority now orders the gates; within a rank the
        # active goal leads, then board order.
        store = WorkPlanStore(Path(self.tmp.name) / 'prio.json')
        doc, active = store.transaction(lambda d: tree.add_node(d, None, 'active ordinary goal'))
        doc, a_wait = store.transaction(lambda d: tree.add_node(d, active, 'a', waiting_on='x'))
        doc, p1 = store.transaction(lambda d: tree.add_node(d, None, 'urgent goal', priority='P1'))
        doc, p1_wait = store.transaction(lambda d: tree.add_node(d, p1, 'b', waiting_on='approval from Kim'))
        doc, p0 = store.transaction(lambda d: tree.add_node(d, None, 'emergency goal'))
        doc, p0_wait = store.transaction(lambda d: tree.add_node(d, p0, 'c', waiting_on='approval from Lee'))
        self.assertEqual(active, store.read()['active_root'])
        canonical = gate.gates(store.read())
        self.assertEqual([p1_wait, a_wait, p0_wait], [row['id'] for row in canonical])
        # The P0 marker lives beside the ledger; the router passes its effective view.
        effective = gate.gates(store.read(), lambda goal: 'P0' if goal['id'] == p0 else str(goal.get('priority') or ''))
        self.assertEqual([p0_wait, p1_wait, a_wait], [row['id'] for row in effective])
        self.assertEqual(['P0', 'P1', ''], [row['priority'] for row in effective])
        event = gate.due({}, store.read(), None, now=1000.0,
                         priority=lambda goal: 'P0' if goal['id'] == p0 else str(goal.get('priority') or ''))
        self.assertEqual([p0_wait, p1_wait, a_wait], event['gates'])
        text = event['text']
        self.assertLess(text.index('[P0] ' + p0_wait), text.index('[P1] ' + p1_wait))
        self.assertLess(text.index('[P1] ' + p1_wait), text.index('- ' + a_wait))
        self.assertIn('메인이 바쁠 때도 동작', text)
        self.assertNotIn('while main is idle', text)
        self.assertIn('최신 원본', text)
        # A priority reader that fails keeps the canonical order.
        def broken(goal):
            raise OSError('ledger unreadable')
        self.assertEqual([p1_wait, a_wait, p0_wait], [row['id'] for row in gate.gates(store.read(), broken)])

    def test_due_now_then_strictly_after_interval(self):
        # User 2026-11-24: side-fresh gate re-check runs at most once per
        # configured interval (default 10 min); neither a changed gate digest
        # nor a main turn end bypasses the interval.
        store, ids = self._doc()
        config = {'work_gate_check': {'minutes': 5}}
        first = gate.due(config, store.read(), None, now=1000.0)
        self.assertTrue(first['event_key'].startswith('gate-check:' + first['digest'] + ':'))
        self.assertEqual([ids['wait'], ids['blocked']], first['gates'])
        self.assertIn('대기 조건: CI run 42 green', first['text'])
        self.assertNotIn('release_waits', first['text'])
        state = {'at': first['at'], 'digest': first['digest']}
        self.assertIsNone(gate.due(config, store.read(), state, now=1000.0 + 299))
        # A changed gate set inside the interval still waits for the interval.
        store.transaction(lambda d: tree.update_node(d, ids['wait'], waiting_on='CI run 43 green'))
        self.assertIsNone(gate.due(config, store.read(), state, now=1000.0 + 10))
        self.assertIsNone(gate.tick_rows(config, store.read(), state, now=1000.0 + 120, turn_end=True))
        later = gate.due(config, store.read(), state, now=1000.0 + 300)
        self.assertIsNotNone(later)
        self.assertNotEqual(first['digest'], later['digest'])
        self.assertNotEqual(first['event_key'], later['event_key'])
        # Default 10-minute interval also holds turn_end=True until 600 s elapse.
        ten_first = gate.due({}, store.read(), None, now=2000.0)
        ten_state = {'at': ten_first['at'], 'digest': ten_first['digest']}
        self.assertIsNone(gate.tick_rows({}, store.read(), ten_state, now=2000.0 + 599, turn_end=True))
        self.assertIsNotNone(gate.tick_rows({}, store.read(), ten_state, now=2000.0 + 600, turn_end=True))
        self.assertIsNone(gate.due({'work_gate_check': {'minutes': 0}}, store.read(), None, now=1.0))
        self.assertIsNone(gate.due(config, {'nodes': []}, None, now=1.0))


class GateBatchTests(unittest.TestCase):
    """Every gate is checked each interval (Walkie 2026-11-16: 270 gates, 24 checked)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = WorkPlanStore(Path(self.tmp.name) / 'board.json')
        doc, self.goal = self.store.transaction(lambda d: tree.add_node(d, None, 'goal'))
        self.ids = []
        for i in range(60):
            doc, node = self.store.transaction(lambda d, i=i: tree.add_node(d, self.goal, 'step %d' % i,
                                                                            waiting_on='signal %d' % i))
            self.ids.append(node)

    def test_sixty_gates_are_one_batch_covering_all(self):
        # Andy 2026-11-18 (user design): one tick is one batch for one fork; the
        # 24-gate split of 2026-11-16 gave one fork per 24 gates.
        event = gate.due({}, self.store.read(), None, now=1000.0)
        parts = event['events']
        self.assertEqual([60], [len(part['gates']) for part in parts])
        self.assertEqual(self.ids, parts[0]['gates'])
        self.assertIn('60 gate(s)', parts[0]['text'])
        self.assertEqual(60, parts[0]['text'].count('대기 조건: signal '))
        self.assertEqual(self.ids, event['gates'])

    def test_mcp_queues_one_receipt_per_tick(self):
        root = Path(self.tmp.name) / 'state'
        identity = 'claude:batch'
        store = session_work_plan_store(root, identity)
        store.transaction(lambda d: d.update(self.store.read()) or None)
        config = {'work_mode': True, 'work_side_intake': {'enabled': True}, 'work_parallel_host': {'token': 'x' * 40}}
        result = dispatch_work_tool(1, 'work_side_gate_check', {'idle': True, 'forks_running': 0,
                                    'session_id': identity, '_host': HOST},
                                    load_config=lambda: config, state_dir=root,
                                    respond=lambda _id, text, error=False: {'text': text, 'error': error})
        self.assertFalse(result['error'], result)
        body = json.loads(result['text'])
        self.assertEqual(1, body['events'])
        self.assertEqual(1, len(SideIntakeInbox(root, identity).pending()))


class GateCheckMcpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.identity = 'claude:parent'
        self.config = {'work_mode': True, 'work_side_intake': {'enabled': True},
                       'work_parallel_host': {'token': 'x' * 40}}
        self.store = session_work_plan_store(self.root, self.identity)

    def invoke(self, name, args, host=None):
        return dispatch_work_tool(1, name, {**args, 'session_id': self.identity, '_host': host or HOST},
                                  load_config=lambda: self.config, state_dir=self.root,
                                  respond=lambda _id, text, error=False: {'text': text, 'error': error})

    def check(self, **args):
        # Preserve legacy scheduling/report regression coverage with operator
        # fixture events. Automatic legacy admission is separately denied by
        # test_retired_gate_lane; never rewrite a persisted receipt's identity.
        from unittest.mock import patch
        original = gate.tick_event

        def manual_fixture(*a, **kw):
            result = original(*a, **kw)
            for event in result['events']:
                event['event_key'] = 'gate-check:manual:' + event['event_key'][11:]
            return result

        with patch.object(gate, 'tick_event', side_effect=manual_fixture):
            result = self.invoke('work_side_gate_check', {'idle': True, 'forks_running': 0, **args})
        self.assertFalse(result['error'], result)
        return json.loads(result['text'])

    def value(self, name, args, host=None):
        """One host result, reassembled when the router paged it (host_result_pages), as the mod does."""
        result = self.invoke(name, args, host)
        self.assertFalse(result['error'], result)
        body = json.loads(result['text'])
        if isinstance(body, dict) and 'paged' in body:
            body = json.loads(''.join(self.value('work_host_page', {'id': body['paged']['id'], 'part': part})['text']
                                      for part in range(body['paged']['parts'])))
        return body

    def claim(self, owner):
        """One side claim, reassembled when the router paged it."""
        return self.value('work_side_claim', {'owner': owner})['claim']

    def notice(self, receipt_id):
        result = self.invoke('work_side_wake', {'event_id': receipt_id, 'state': 'notice_prepare',
                                                'owner_nonce': 'host-1', 'text': 'notice'})
        self.assertFalse(result['error'], result)
        return json.loads(result['text'])

    def _waiting(self, waiting_on='CI run 42 green'):
        doc, goal = self.store.transaction(lambda d: tree.add_node(d, None, 'ship fix'))
        doc, wait = self.store.transaction(lambda d: tree.add_node(d, goal, 'deploy', waiting_on=waiting_on))
        return goal, wait

    def test_review_notice_uses_published_rows_not_all_submitted_items(self):
        from unittest.mock import patch, Mock
        self._waiting()
        fake = Mock()
        fake.read.return_value = {"leases": {
            "ready": {"scope": self.identity, "item_id": "ready-item", "state": "submitted", "created_at": 1},
            "unready": {"scope": self.identity, "item_id": "missing-review", "state": "submitted", "created_at": 2},
        }}
        reviews = Mock()
        reviews.read.return_value = {"reviews": {
            "ready": {"scope": self.identity, "item_id": "ready-item", "state": "pending", "decision": None},
        }}
        with patch("ciel_runtime_support.work_parallel_mcp.ledger", return_value=fake), \
                patch("ciel_runtime_support.work_parallel_mcp.finalization", return_value=reviews):
            queued = self.check()
        row = SideIntakeInbox(self.root, self.identity)._load(queued['receipt_ids'][0])
        self.assertIn("포크 결과 1건", row['text'])
        self.assertIn("ready-item", row['text'])
        self.assertNotIn("missing-review", row['text'])

    def test_conditions_gate_the_check(self):
        self.assertEqual('no_gates', self.check()['reason'])
        _, wait = self._waiting()
        # KOBE hotfix 2026-11-18 (lead requirement A): main's busy turn no longer
        # defers it (HEAD answered not_idle here); see test_main_busy_no_longer_defers_the_check.
        self.config['work_side_intake']['enabled'] = False
        self.config['work_gate_check'] = {'minutes': 1, 'enabled': False}
        self.assertEqual('off', self.check()['reason'])
        self.assertEqual([], SideIntakeInbox(self.root, self.identity).pending())
        self.config['work_gate_check']['enabled'] = True
        queued = self.check()
        self.assertTrue(queued['queued'])
        self.assertEqual([wait], queued['gates'])
        self.assertEqual(queued['receipt_id'], self.claim('gate-actor')['receipt_id'])
        self.config['work_side_intake']['enabled'] = True
        self.config['work_gate_check'] = {'minutes': 0}
        self.assertEqual({'interval_minutes': 0, 'queued': False, 'side_intake': True, 'reason': 'off'}, self.check())
        fork = self.invoke('work_side_gate_check', {'idle': True, 'forks_running': 0}, {**HOST, 'agent_id': 'a1'})
        self.assertTrue(fork['error'])

    def test_the_router_orders_by_effective_priority(self):
        # P1 by the board's own priority; P0 by the P0 marker the router reads
        # beside the ledger (work_parallel_p0.effective_priority).
        doc, plain = self.store.transaction(lambda d: tree.add_node(d, None, 'plain goal'))
        doc, plain_wait = self.store.transaction(lambda d: tree.add_node(d, plain, 'p', waiting_on='x'))
        doc, urgent = self.store.transaction(lambda d: tree.add_node(d, None, 'urgent', priority='P1'))
        doc, urgent_wait = self.store.transaction(lambda d: tree.add_node(d, urgent, 'u', waiting_on='y'))
        doc, emergency = self.store.transaction(lambda d: tree.add_node(d, None, 'emergency'))
        doc, emergency_wait = self.store.transaction(lambda d: tree.add_node(d, emergency, 'e', waiting_on='z'))
        from unittest import mock
        from ciel_runtime_support.work_parallel_p0 import WorkParallelP0Store
        def effective(store, scope, root, canonical_priority=None):
            self.assertEqual(self.identity, scope)
            return 'P0' if root['id'] == emergency else (canonical_priority or '')
        with mock.patch.object(WorkParallelP0Store, 'effective_priority', effective):
            queued = self.check(idle=False)
        self.assertEqual([emergency_wait, urgent_wait, plain_wait], queued['gates'])
        row = SideIntakeInbox(self.root, self.identity)._load(queued['receipt_ids'][0])
        self.assertLess(row['text'].index('[P0] ' + emergency_wait), row['text'].index('[P1] ' + urgent_wait))

    def test_the_contract_and_the_menu_say_it_runs_while_main_is_busy(self):
        from ciel_runtime_support.work_mcp_tools import work_tool_schemas
        from ciel_runtime_support.work_settings_menu import DESCRIPTIONS
        schema = next(row for row in work_tool_schemas(enabled=True) if row['name'] == 'work_side_gate_check')
        self.assertIn('main turn ended', schema['description'])
        self.assertIn('default 10 minutes', schema['description'])
        self.assertIn('maintenance_only', schema['description'])
        english, korean = DESCRIPTIONS['work_gate_check_minutes'][:2]
        self.assertIn('main turn ends', english)
        self.assertIn('no active or starting forks', english)
        self.assertIn('Repeats at this interval', english)
        self.assertIn('메인 턴 종료', korean)

    def test_main_busy_no_longer_defers_the_check(self):
        # KOBE 2026-11-18: main stayed busy and no check ran for over an hour. The
        # check backs up an approval lost on the network, so it runs while main is
        # busy, one round at a time.
        _, wait = self._waiting()
        busy = self.check(idle=False)
        self.assertEqual((True, False, [wait]), (busy['queued'], busy['main_idle'], busy['gates']))
        self.assertEqual(1, len(SideIntakeInbox(self.root, self.identity).pending()))
        held = self.check(idle=False)
        self.assertEqual(('previous_round_pending', False), (held['reason'], held['queued']))
        self.assertEqual(1, len(SideIntakeInbox(self.root, self.identity).pending()))

    def test_running_forks_no_longer_defer_the_check(self):
        # Stage 3 (2026-11-17): HEAD answered not_idle while any Work fork ran.
        _, wait = self._waiting()
        queued = self.check(forks_running=3)
        self.assertTrue(queued['queued'], queued)
        self.assertEqual([wait], queued['gates'])

    def test_host_round_claims_one_notice_per_changed_diagnosis_and_is_recorded(self):
        self._waiting()
        digest = 'a' * 16
        claim = {'claim': 'diagnosis', 'digest': digest}
        self.assertTrue(self.check(host_report=claim)['claimed'])
        self.assertFalse(self.check(host_report=claim)['claimed'])
        self.assertTrue(self.check(host_report={'claim': 'diagnosis', 'digest': 'b' * 16})['claimed'])
        self.assertTrue(self.check(host_report={'claim': 'discovery'})['claimed'])
        self.assertFalse(self.check(host_report={'claim': 'discovery'})['claimed'])
        recorded = self.check(forks_running=2, host_report={'round': {
            'repumped': True, 'attention': ['P2'], 'notified': True, 'summary': 'P2 0/2 no candidates'}})
        self.assertEqual((True, 2, ['P2'], True), (recorded['recorded'], recorded['host_round']['forks_running'],
                                                   recorded['host_round']['attention'],
                                                   recorded['host_round']['repumped']))
        # The side round queued next keeps the host record (no host round due yet).
        queued = self.check()
        self.assertEqual((True, False), (queued['queued'], queued['host_due']))
        self.assertFalse(self.check(host_report={'claim': 'diagnosis', 'digest': 'b' * 16})['claimed'])
        # An empty attention ends the notified diagnosis: the same state later is new again.
        self.check(host_report={'round': {'repumped': True, 'attention': []}})
        self.assertTrue(self.check(host_report={'claim': 'diagnosis', 'digest': 'b' * 16})['claimed'])
        bad = self.invoke('work_side_gate_check', {'idle': True, 'forks_running': 0,
                                                   'host_report': {'claim': 'diagnosis', 'digest': 'XYZ'}})
        self.assertTrue(bad['error'])

    def test_due_check_is_one_durable_side_event_without_source_reply(self):
        goal, wait = self._waiting()
        queued = self.check()
        self.assertTrue(queued['queued'])
        self.assertEqual(10, queued['interval_minutes'])
        self.assertEqual([wait], queued['gates'])
        inbox = SideIntakeInbox(self.root, self.identity)
        row = inbox._load(queued['receipt_id'])
        self.assertTrue(row['event_key'].startswith('gate-check:'))
        self.assertEqual({'source_kind': 'gate_check', 'gate_pins': {
            wait: gate.wait_pin('CI run 42 green', None, False)}}, row['route'])
        self.assertIsNone(row['item_id'])
        self.assertEqual('previous_round_pending', self.check()['reason'])
        self.assertEqual(1, len(inbox.pending()))

        claimed = self.claim('actor')
        self.assertEqual(queued['receipt_id'], claimed['receipt_id'])
        self.assertIn('대기 조건: CI run 42 green', claimed['text'])
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation'],
                'work_digest': claimed['work_digest']}
        resolved = self.invoke('work_side_resolve', {'decision': {
            'action': 'update', 'kind': 'request', 'item_id': wait, 'summary': 'CI run 42 passed',
            'note': 'gh run 42 conclusion success', 'reply': 'released',
            'release_waits': [{'id': wait, 'waiting_on': 'CI run 42 green'}]},
            'expected_version': claimed['workload']['version']}, host)
        self.assertFalse(resolved['error'], resolved)
        result = json.loads(resolved['text'])['result']
        self.assertTrue(result['ask_main'])
        self.assertNotIn('released_waits', result)
        doc = self.store.read()
        self.assertEqual('CI run 42 green', next(n for n in doc['nodes'] if n['id'] == wait)['waiting_on'])
        # No person sent it: no side review row for main, and no source reply.
        self.assertNotIn(claimed['receipt_id'], doc.get('side_reviews', {}))
        prepared = json.loads(self.invoke('work_side_reply', {'receipt_id': claimed['receipt_id'],
                                                              'state': 'prepare'})['text'])
        self.assertEqual('not_applicable', prepared['state'])
        # The released wait reaches main through one host notice claim.
        notice = self.notice(claimed['receipt_id'])
        self.assertEqual('claimed', notice['state'])
        self.assertTrue(self.notice(claimed['receipt_id'])['state'].startswith('already_'))
        self.assertFalse(self.check()['queued'])

    def test_gate_cannot_release_a_wait_whose_hint_changed_after_scheduling(self):
        _, item = self._waiting()
        self.check()
        claimed = self.claim('actor')
        self.store.transaction(lambda d: tree.update_node(d, item, release_hint={
            'condition': 'CI attempt 2 passes', 'lookup': 'Read attempt 2'}))
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation']}
        result = self.value('work_side_resolve', {'decision': {
            'action': 'update', 'kind': 'request', 'item_id': item, 'summary': 'attempt 1 passed',
            'reply': 'checked', 'release_waits': [{'id': item, 'waiting_on': 'CI run 42 green'}]},
            'expected_version': claimed['workload']['version']}, host)['result']
        self.assertTrue(result['ask_main'])
        self.assertNotIn('released_waits', result)
        self.assertEqual('CI run 42 green', next(n for n in self.store.read()['nodes'] if n['id'] == item)['waiting_on'])

    def test_next_round_waits_for_the_last_and_then_the_interval(self):
        import time as clock
        self._waiting()
        first = self.check()
        self.assertTrue(first['queued'])
        self.assertEqual('previous_round_pending', self.check()['reason'])
        claimed = self.claim('actor')
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation'],
                'work_digest': claimed['work_digest']}
        self.invoke('work_side_resolve', {'decision': {'action': 'answer', 'kind': 'status', 'summary': 'no change',
                    'reply': 'checked'}, 'expected_version': claimed['workload']['version']}, host)
        self.assertEqual('not_due', self.check()['reason'])
        record = next(Path(self.root, 'sessions').glob('*/gate-check.json'))
        row = json.loads(record.read_text(encoding='utf-8'))
        row['at'] = clock.time() - gate.DEFAULT_MINUTES * 60 - 1
        record.write_text(json.dumps(row), encoding='utf-8')
        self.assertTrue(self.check()['queued'])

    def test_quarantined_or_retrying_rows_end_or_hold_the_round(self):
        import time as clock
        self._waiting()
        first = self.check()
        claimed = self.claim('actor')
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation']}
        # A retryable failure keeps the round open (the side retries it).
        # The failure answer carries the event text, so the router may page it.
        retry = self.value('work_side_fail', {'category': 'turn_error', 'model': 'valid'}, host)
        self.assertFalse(retry['receipt']['side_failure']['quarantined'])
        self.assertEqual('previous_round_pending', self.check()['reason'])
        # A quarantined row is finished: it never blocks later rounds. (The
        # backoff is skipped so the retry is claimable now.)
        inbox = SideIntakeInbox(self.root, self.identity)
        stored = inbox._load(first['receipt_id'])
        stored['side_failure']['retry_not_before'] = 0
        inbox._save_file(inbox._event_path('pending', first['receipt_id']), stored)
        again = self.claim('actor2')
        self.assertEqual(first['receipt_id'], again['receipt_id'])
        host = {**HOST, 'receipt_id': again['receipt_id'], 'generation': again['generation']}
        failed = self.value('work_side_fail', {'category': 'invalid_answer', 'model': 'main'}, host)
        self.assertTrue(failed['receipt']['side_failure']['quarantined'])
        record = next(Path(self.root, 'sessions').glob('*/gate-check.json'))
        row = json.loads(record.read_text(encoding='utf-8'))
        row['at'] = clock.time() - gate.DEFAULT_MINUTES * 60 - 1
        record.write_text(json.dumps(row), encoding='utf-8')
        self.assertTrue(self.check()['queued'])

    def test_no_change_report_does_not_edit_board(self):
        self._waiting()
        queued = self.check()
        claimed = self.claim('actor')
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation'],
                'work_digest': claimed['work_digest']}
        resolved = self.invoke('work_side_resolve', {'decision': {
            'action': 'answer', 'kind': 'status', 'summary': 'no change',
            'reply': 'gh run 42 still in_progress'}, 'expected_version': claimed['workload']['version']}, host)
        self.assertFalse(resolved['error'], resolved)
        result = json.loads(resolved['text'])['result']
        self.assertTrue(result['ask_main'])
        self.assertNotIn('released_waits', result)
        doc = self.store.read()
        self.assertNotIn(queued['receipt_id'], doc.get('side_reviews', {}))
        self.assertNotIn(queued['receipt_id'], doc.get('side_handoffs', {}))

    def test_manual_gate_report_at_zero_interval_only_queues_current_waits(self):
        _, wait = self._waiting()
        self.config['work_gate_check'] = {'minutes': 0, 'enabled': False}
        self.config['work_side_intake']['enabled'] = False
        before = self.store.read()
        inbox = SideIntakeInbox(self.root, self.identity)
        external = inbox.receive('Normal external message', 'walkie:external')['receipt_id']
        near_match = inbox.receive('Not a server gate event', 'walkie:malformed',
                                   route={'source_kind': 'gate_check'})['receipt_id']
        seen = set()
        for prompt in ('List exact CI attempt.', 'Verify the head SHA.'):
            queued = gate.request_report(self.identity, before, self.config, {'prompt': prompt}, receive=inbox.receive)
            self.assertTrue(queued['queued'])
            self.assertEqual(1, queued['gate_count'])
            receipt = queued['receipt_id']
            self.assertNotIn(receipt, seen)
            seen.add(receipt)
            answer = self.value('work_side_claim', {'owner': 'actor'})
            self.assertTrue(all(not answer[k] for k in ('handoff_replies', 'main_wakes', 'main_forwards',
                                                        'pending_acks', 'pending_replies')))
            claimed = answer['claim']
            self.assertEqual(receipt, claimed['receipt_id'])
            self.assertIn(prompt, claimed['text'])
            self.assertIn(wait, claimed['text'])
            host = {**HOST, 'receipt_id': receipt, 'generation': claimed['generation'],
                    'work_digest': claimed['work_digest']}
            decision = {'action': 'answer', 'kind': 'info', 'summary': prompt, 'reply': prompt}
            args = {'decision': decision, 'expected_version': claimed['workload']['version']}
            proposal = self.value('work_side_understanding', {**args, 'state': 'prepare',
                                  'understanding': 'Verify the recorded wait.'}, host)
            self.assertFalse(proposal.get('arguments'))
            resolution = self.value('work_side_resolve', args, host)['result']
            self.assertTrue(resolution['ask_main'])
            self.assertIn(prompt, resolution['reply'])
            self.assertEqual('claimed', self.notice(receipt)['state'])
        for receipt in (external, near_match):
            self.assertEqual('received', inbox._load(receipt)['stage'])
            self.assertFalse(inbox._load(receipt).get('processing'))
            self.assertTrue(self.invoke('work_side_wake', {'event_id': receipt, 'state': 'notice_prepare'}, HOST)['error'])
            self.assertTrue(self.invoke('work_side_reply', {'receipt_id': receipt, 'state': 'prepare'}, HOST)['error'])
        self.assertIsNone(self.claim('actor'))
        self.assertEqual(before, self.store.read())
        self.assertEqual(0, gate.minutes(self.config))
        self.config['work_mode'] = False
        with self.assertRaisesRegex(tree.WorkPlanError, 'Work must be enabled'):
            gate.request_report(self.identity, before, self.config, {}, receive=inbox.receive)

    def test_settings_row_and_set_on_shared_path(self):
        from ciel_runtime_support.work_live_settings import known_keys, settings
        self.assertIn('work_gate_check_minutes', known_keys())
        row = next(r for r in settings(self.config, {}, None)['settings'] if r['key'] == 'work_gate_check_minutes')
        self.assertEqual((10, 'number'), (row['value'], row['kind']))
        saved = []
        written = settings(self.config, {'key': 'work_gate_check_minutes', 'value': '15'}, saved.append)
        row = next(r for r in written['settings'] if r['key'] == 'work_gate_check_minutes')
        self.assertEqual(15, row['value'])
        self.assertEqual(15, gate.minutes(self.config))
        self.assertEqual(1, len(saved))
        with self.assertRaises(tree.WorkPlanError):
            settings(self.config, {'key': 'work_gate_check_minutes', 'value': '2000'}, saved.append)
        self.assertEqual(15, gate.minutes(self.config))
        self.assertIn('work_gate_check_enabled', known_keys())
        written = settings(self.config, {'key': 'work_gate_check_enabled', 'value': 'off'}, saved.append)
        row = next(r for r in written['settings'] if r['key'] == 'work_gate_check_enabled')
        self.assertEqual((False, 'boolean'), (row['value'], row['kind']))
        self.assertEqual(15, gate.minutes(self.config))
        self.assertTrue(self.config['work_side_intake']['enabled'])
        # Through MCP, as the web dashboard, REST and ctl reach it.
        result = dispatch_work_tool(1, 'work_live_settings', {'key': 'work_gate_check_minutes', 'value': 'off',
                                                               'session_id': self.identity, '_host': HOST},
                                    load_config=lambda: self.config, state_dir=self.root, save_config=saved.append,
                                    respond=lambda _id, text, error=False: {'text': text, 'error': error})
        self.assertFalse(result['error'], result)
        self.assertEqual(0, gate.minutes(self.config))
        self.assertEqual('off', self.check()['reason'])

    def test_relay_reaches_main_once_with_the_item(self):
        doc, goal = self.store.transaction(lambda d: tree.add_node(d, None, 'implement export'))
        doc, step = self.store.transaction(lambda d: tree.add_node(d, goal, 'write csv writer'))
        inbox = SideIntakeInbox(self.root, self.identity)
        receipt = inbox.receive('the csv delimiter must be a semicolon', 'walkie:relay')['receipt_id']
        claimed = self.claim('actor')
        self.assertEqual(receipt, claimed['receipt_id'])
        host = {**HOST, 'receipt_id': receipt, 'generation': claimed['generation'],
                'work_digest': claimed['work_digest']}
        resolved = self.invoke('work_side_resolve', {'decision': {
            'action': 'update', 'kind': 'request', 'item_id': step, 'summary': 'delimiter is ;',
            'note': 'csv delimiter must be ;', 'reply': 'forwarded', 'relay': True},
            'expected_version': claimed['workload']['version']}, host)
        self.assertFalse(resolved['error'], resolved)
        result = json.loads(resolved['text'])['result']
        self.assertEqual({'item_id': step}, result['relay'])
        self.assertEqual('write csv writer', result['title'])
        self.assertEqual('claimed', self.notice(receipt)['state'])
        self.assertTrue(self.notice(receipt)['state'].startswith('already_'))


class RelayDecisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = WorkPlanStore(Path(self.tmp.name) / 'board.json')
        self.key = hashlib.sha256(b'relay').hexdigest()
        doc, self.goal = self.store.transaction(lambda d: tree.add_node(d, None, 'implement export'))
        doc, self.step = self.store.transaction(lambda d: tree.add_node(d, self.goal, 'write csv writer'))
        self.base = {'action': 'update', 'kind': 'request', 'item_id': self.step,
                     'summary': 'use semicolons', 'note': 'delimiter must be ;', 'reply': 'noted'}

    def test_update_with_relay_names_the_item(self):
        result = apply(self.store, self.key, {**self.base, 'relay': True}, self.store.read()['version'])
        self.assertEqual({'item_id': self.step}, result['relay'])
        self.assertEqual('write csv writer', result['title'])
        self.assertIn('delimiter must be ;', next(n for n in self.store.read()['nodes']
                                                   if n['id'] == self.step)['note'])

    def test_relay_only_on_update_and_must_be_boolean(self):
        result = apply(self.store, self.key, {**self.base, 'relay': False}, self.store.read()['version'])
        self.assertNotIn('relay', result)
        other = hashlib.sha256(b'answer').hexdigest()
        answered = apply(self.store, other, {'action': 'answer', 'kind': 'status', 'item_id': self.step,
                                             'summary': 's', 'reply': 'r', 'relay': True},
                         self.store.read()['version'])
        self.assertNotIn('relay', answered)
        with self.assertRaises(tree.WorkPlanError):
            validate({**self.base, 'relay': 'yes'})

    def test_plain_update_is_not_a_notice(self):
        from ciel_runtime_support import side_notice
        state = Path(self.tmp.name) / 'state'
        inbox = SideIntakeInbox(state, 'claude:parent')
        receipt = inbox.receive('please use semicolons', 'relay-event')['receipt_id']
        with self.assertRaises(tree.WorkPlanError):
            side_notice.prepare(inbox, receipt, 'host-1')


if __name__ == '__main__':
    unittest.main()
