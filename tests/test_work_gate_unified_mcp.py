"""The gate checker through the router's MCP dispatch: one tool, one round at a time."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool

HOST = {'token': 'x' * 40, 'agent_id': None}
IDENTITY = 'claude:gate-test'


class GateCheckerMcpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}

    def dispatch(self, name, args, host=HOST):
        return dispatch_work_tool(1, name, {'session_id': IDENTITY, **({'_host': host} if host else {}), **args},
                                  load_config=lambda: self.config, state_dir=self.root,
                                  respond=lambda _id, text, error=False: {'text': text, 'error': error})

    def call(self, **args):
        response = self.dispatch('work_side_gate_check', args)
        self.assertFalse(response['error'], response)
        return json.loads(response['text'])

    def poll(self, **extra):
        return self.call(operation='poll', idle=True, activity_epoch='a', fork_epoch='f', forks=[], **extra)

    def seed(self, waiting=True):
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        from ciel_runtime_support import work_plan_tree as tree
        board = session_work_plan_store(self.root, IDENTITY)

        def change(doc):
            tree.set_plan(doc, {'title': 'Fixture', 'children': [
                {'title': 'Ready'}, *([{'title': 'Waiting', 'waiting_on': 'fixture CI'}] if waiting else [])]}, None)
        board.transaction(change)

    def test_observe_request_instructions_and_finish_one_round(self):
        self.seed()
        with patch('time.time', return_value=1000):
            first = self.poll()
            self.assertEqual(('not_idle_long_enough', 601, 10), (first['state'], first['due_in'], first['interval_minutes']))
        with patch('time.time', return_value=1600):
            request = self.poll()
            self.assertEqual(('instructions_required', 1), (request['state'], request['total']))
            page = self.call(operation='instruction-page', epoch=0)
            self.assertEqual(['Waiting'], [row['title'] for row in page['items']])
            # Main follows gate_idle_instructions: status gives version and
            # instruction_epoch, also before the epoch ever advanced (E2E 2026-12-09:
            # status omitted instruction_epoch 0 and main's store was refused).
            status = self.call(operation='status')
            self.assertEqual(0, status['instruction_epoch'])
            self.call(operation='instructions', epoch=status['instruction_epoch'],
                      text='Read the fixture CI run and report evidence.', expected_version=status['version'])
            ready = self.poll()
            self.assertEqual(('ready', True, 'idle'), (ready['state'], ready['queued'], ready['trigger']))
            receipt = SideIntakeInbox(self.root, IDENTITY)._load(ready['receipt_id'])
            self.assertEqual({'source_kind': 'gate_check', 'round_id': ready['round_id']}, receipt['route'])
            self.assertEqual('gate-check:round:' + ready['round_id'], receipt['event_key'])
            self.assertEqual('in_flight', self.poll()['state'])
            item = self.call(operation='page', round_id=ready['round_id'])['items'][0]
            self.call(operation='report', round_id=ready['round_id'],
                      entries=[{'item_id': item['id'], 'finding': 'still red', 'evidence': 'run 7 failed'}])
            self.assertTrue(self.call(operation='finish', round_id=ready['round_id'])['coverage_complete'])
            report = self.call(operation='report-page', round_id=ready['round_id'])
            self.assertEqual(['still red'], [row['finding'] for row in report['entries']])
        with patch('time.time', return_value=1600 + 599):
            self.assertEqual('not_due', self.poll()['state'])
        with patch('time.time', return_value=1600 + 600):
            # User 2026-12-09: nothing released, no fork ran: the next round runs.
            self.assertEqual('ready', self.poll()['state'])

    def test_a_restarted_host_continues_the_cycle_without_asking_main(self):
        # Ganti 2026-12-09: after a restart the host's epochs count from zero.
        self.seed()
        with patch('time.time', return_value=1000):
            self.poll()
        with patch('time.time', return_value=1600):
            self.poll()
            status = self.call(operation='status')
            self.call(operation='instructions', epoch=0, text='Read the fixture CI run.',
                      expected_version=status['version'])
        restarted = dict(activity_epoch='1', fork_epoch='0')
        with patch('time.time', return_value=1700):
            first = self.call(operation='poll', idle=True, forks=[], host_start=True, resume=True, **restarted)
            self.assertEqual(('not_idle_long_enough', 601), (first['state'], first['due_in']))
        with patch('time.time', return_value=2301):
            ready = self.call(operation='poll', idle=True, forks=[], resume=True, **restarted)
            self.assertEqual(('ready', 0, True), (ready['state'], ready['instruction_epoch'], ready['queued']))

    def test_a_session_start_check_never_asks_main(self):
        self.seed()
        with patch('time.time', return_value=1000):
            self.call(operation='poll', idle=True, activity_epoch='1', fork_epoch='0', forks=[],
                      host_start=True, resume=True)
        with patch('time.time', return_value=1601):
            resumed = self.call(operation='poll', idle=True, activity_epoch='1', fork_epoch='0', forks=[], resume=True)
            self.assertEqual('resume_without_instructions', resumed['state'])
            self.assertIsNone(self.call(operation='status')['instructions_requested'])
        self.assertEqual([], SideIntakeInbox(self.root, IDENTITY).pending())

    def test_no_waiting_items_means_no_round(self):
        self.seed(waiting=False)
        with patch('time.time', return_value=1000):
            self.poll()
        with patch('time.time', return_value=5000):
            self.assertEqual('no_waiting_items', self.poll()['state'])
        self.assertEqual([], SideIntakeInbox(self.root, IDENTITY).pending())

    def test_disabled_setting_stops_automatic_rounds_only(self):
        self.seed()
        self.config['work_gate_check'] = {'minutes': 0, 'enabled': False}
        self.assertEqual('disabled', self.poll()['state'])
        from ciel_runtime_support.work_http_controller import WorkHttpController, WorkHttpServices
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        controller = WorkHttpController(WorkHttpServices(self.root, lambda: self.config, lambda: IDENTITY,
                                                         lambda _identity: {}, lambda *a, **k: None, 'test'))
        controller._store = lambda identity: session_work_plan_store(self.root, identity)
        run = controller._operator_effect(IDENTITY, 'gate_check_run', {'prompt': 'Check the fixture CI run.'})
        self.assertEqual(('ready', True, 'manual'), (run['state'], run['queued'], run['trigger']))
        status = self.call(operation='status')
        self.assertEqual((run['round_id'], True), (status['round_id'], status['manual']))
        self.assertEqual('in_flight', controller._operator_effect(IDENTITY, 'gate_check_run', {})['state'])
        # The setting being off does not cancel it; main or fork activity does.
        self.assertEqual('disabled', self.poll()['state'])
        self.assertEqual(run['round_id'], self.call(operation='status')['round_id'])
        self.call(operation='poll', idle=False, activity_epoch='b', fork_epoch='f', forks=None)
        self.assertIsNone(self.call(operation='status')['round_id'])

    def test_an_operator_run_without_instructions_or_prompt_is_refused(self):
        self.seed()
        from ciel_runtime_support.work_gate_cycle import GateCycle
        from ciel_runtime_support.work_plan_tree import WorkPlanError
        with self.assertRaises(WorkPlanError):
            GateCycle(self.root, IDENTITY).run({'nodes': [{'id': 'n1', 'status': 'blocked'}]}, now=time.time())

    def test_unknown_forks_are_never_zero(self):
        self.seed()
        result = self.call(operation='poll', idle=True, activity_epoch='a', fork_epoch='f', forks=None)
        self.assertEqual('fork_state_unknown', result['state'])

    def test_retired_shapes_are_refused(self):
        # The 60-second tick's call and the investigation tool are gone.
        refused = self.dispatch('work_side_gate_check', {'idle': True, 'forks_running': 0, 'maintenance_only': True})
        self.assertTrue(refused['error'])
        self.assertIn('unknown gate check operation', refused['text'])
        gone = self.dispatch('work_side_investigation', {'operation': 'status'})
        self.assertTrue(gone['error'])

    def test_the_coordinator_host_is_required(self):
        response = self.dispatch('work_side_gate_check', {'operation': 'status'}, host=None)
        self.assertTrue(response['error'])
        self.assertIn('host required', response['text'])


if __name__ == '__main__':
    unittest.main()
