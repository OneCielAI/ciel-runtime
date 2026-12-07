import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.work_mcp_tools import dispatch_work_tool

HOST = {'token': 'x' * 40, 'agent_id': None}


class UnifiedGateMcpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}

    def call(self, name='work_side_gate_check', **args):
        response = dispatch_work_tool(1, name, {
            'session_id': 'claude:unified-test', '_host': HOST,
            'unified': True, 'idle': True, 'forks_running': 0, **args},
            load_config=lambda: self.config, state_dir=Path(self.tmp.name),
            respond=lambda _id, text, error=False: {'text': text, 'error': error})
        self.assertFalse(response['error'], response)
        return json.loads(response['text'])

    def test_observe_request_instructions_and_complete_empty_round(self):
        observations = {'activity_epoch': 'a', 'fork_epoch': 'f', 'forks': []}
        with patch('time.time', return_value=1000):
            self.assertEqual('not_idle_long_enough', self.call(**observations)['state'])
        with patch('time.time', return_value=1600):
            request = self.call(**observations)
            self.assertEqual('instructions_required', request['state'])
            page = self.call('work_side_investigation', operation='instruction-page', epoch=0)
            self.assertEqual([], page['items'])
            self.call('work_side_investigation', operation='instructions', epoch=0,
                      text='Read every pending blocker and report evidence.', expected_version=request['version'])
            ready = self.call(**observations)
            self.assertEqual('ready', ready['state'])
            self.assertTrue(ready['queued'])
            from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
            receipt = SideIntakeInbox(Path(self.tmp.name), 'claude:unified-test')._load(ready['receipt_id'])
            self.assertTrue(receipt['route']['unified'])
            self.assertEqual(ready['round_id'], receipt['route']['round_id'])
            self.assertTrue(self.call(operation='finish', round_id=ready['round_id'])['coverage_complete'])

    def test_maintenance_never_queues_investigator_or_gate_when_disabled(self):
        self.config['work_gate_check'] = {'minutes': 0, 'enabled': False}
        self.config['work_turn_investigation'] = {'enabled_scopes': ['claude:unified-test']}
        result = self.call(unified=False, maintenance_only=True)
        self.assertFalse(result['queued'])
        self.assertEqual('maintenance_only', result['reason'])
        from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
        self.assertEqual([], SideIntakeInbox(Path(self.tmp.name), 'claude:unified-test').pending())

    def test_unknown_forks_never_interpreted_as_zero(self):
        result = self.call(activity_epoch='a', fork_epoch='f', forks=None)
        self.assertEqual('fork_state_unknown', result['state'])
