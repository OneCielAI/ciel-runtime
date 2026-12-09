"""Gate checker settings, Walkie thread bindings and live-item relay.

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
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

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
        poll = self.value('work_side_gate_check', {'operation': 'poll', 'idle': True, 'activity_epoch': 'a',
                                                   'fork_epoch': 'f', 'forks': []})
        self.assertEqual('disabled', poll['state'])
        # The operator run is an operation, not a setting.
        self.assertIn('work_gate_check_run', known_keys())
        with self.assertRaises(tree.WorkPlanError):
            settings(self.config, {'key': 'work_gate_check_run', 'value': 'x'}, saved.append)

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
