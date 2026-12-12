"""The gate checker through the router's MCP dispatch: one tool, one round at a time."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool


def _entry(ident, finding='f', evidence='e', **extra):
    """A gate report entry with the required provenance (source, checked_at, observed)."""
    return {'item_id': ident, 'finding': finding, 'evidence': evidence, 'source': 'fixture lookup',
            'checked_at': '2099-01-01T00:00:00Z', 'observed': 'fixture value', **extra}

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
                      entries=[_entry(item['id'], 'still red', 'run 7 failed')])
            self.assertTrue(self.call(operation='finish', round_id=ready['round_id'])['coverage_complete'])
            report = self.call(operation='report-page', round_id=ready['round_id'])
            self.assertEqual(['still red'], [row['finding'] for row in report['entries']])
        with patch('time.time', return_value=1600 + 599):
            self.assertEqual('not_due', self.poll()['state'])
        with patch('time.time', return_value=1600 + 600):
            # User 2026-12-09: nothing released, no fork ran: the next round runs.
            self.assertEqual('ready', self.poll()['state'])

    def finished_round(self):
        """One gate round investigated to the end, claimed as the side actor."""
        self.seed()
        with patch('time.time', return_value=1000):
            self.poll()
        with patch('time.time', return_value=1600):
            self.poll()
            status = self.call(operation='status')
            self.call(operation='instructions', epoch=status['instruction_epoch'],
                      text='Read the fixture CI run.', expected_version=status['version'])
            ready = self.poll()
        claimed = json.loads(self.dispatch('work_side_claim', {'owner': 'actor'})['text'])['claim']
        self.assertEqual(ready['receipt_id'], claimed['receipt_id'])
        item = self.call(operation='page', round_id=ready['round_id'])['items'][0]
        self.call(operation='report', round_id=ready['round_id'],
                  entries=[_entry(item['id'], '미조회', 'lookup not attempted')])
        self.call(operation='finish', round_id=ready['round_id'])
        return claimed

    def resolve(self, claimed):
        host = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation']}
        response = self.dispatch('work_side_resolve', {'decision': {
            'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': 'nothing found',
            'reply': 'round finished: nothing to act on'}}, host=host)
        self.assertFalse(response['error'], response)
        return json.loads(response['text'])['result']['reply']

    def test_the_report_asks_main_to_recheck_when_the_checker_found_nothing(self):
        # User 2026-12-10 (Betty): the checker often ends with "nothing" because
        # its investigation fell short; main checks once more before compacting.
        from ciel_runtime_support.work_workflow_prompts import DEFAULTS
        notice = self.resolve(self.finished_round())
        self.assertIn(DEFAULTS['gate_idle_report'], notice)
        self.assertIn(DEFAULTS['gate_idle_recheck'], notice)
        self.assertLess(notice.index(DEFAULTS['gate_idle_report']), notice.index(DEFAULTS['gate_idle_recheck']))
        for phrase in ('메인이 직접 한 번 더 확인', '최신 원본', '다시 확인해도 할 일이 없을 때만', 'compact'):
            self.assertIn(phrase, DEFAULTS['gate_idle_recheck'])

    def test_an_edited_recheck_prompt_applies_to_the_next_report_without_a_restart(self):
        from ciel_runtime_support.work_http_controller import WorkHttpController, WorkHttpServices
        from ciel_runtime_support.work_workflow_prompts import DEFAULTS, fingerprint
        controller = WorkHttpController(WorkHttpServices(self.root, lambda: self.config, lambda: IDENTITY,
                                                         lambda _identity: {}, lambda *a, **k: None, 'test'))
        listing = controller._operator_effect(IDENTITY, 'workflow_prompt_set', {
            'name': 'gate_idle_recheck', 'value': 'EDITED RECHECK RULE',
            'expected_fingerprint': fingerprint(DEFAULTS['gate_idle_recheck'])})
        self.assertFalse(listing.get('using_default'), listing)
        notice = self.resolve(self.finished_round())
        self.assertIn('EDITED RECHECK RULE', notice)
        self.assertNotIn(DEFAULTS['gate_idle_recheck'], notice)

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
            first = self.call(operation='poll', idle=True, forks=[], host_start=True, **restarted)
            self.assertEqual(('not_idle_long_enough', 601), (first['state'], first['due_in']))
        with patch('time.time', return_value=2301):
            ready = self.call(operation='poll', idle=True, forks=[], **restarted)
            self.assertEqual(('ready', 0, True), (ready['state'], ready['instruction_epoch'], ready['queued']))

    def test_a_restarted_host_without_instructions_asks_main_once(self):
        self.seed()
        with patch('time.time', return_value=1000):
            self.call(operation='poll', idle=True, activity_epoch='1', fork_epoch='0', forks=[], host_start=True)
        with patch('time.time', return_value=1601):
            asked = self.call(operation='poll', idle=True, activity_epoch='1', fork_epoch='0', forks=[])
            self.assertEqual(('instructions_required', 1), (asked['state'], asked['total']))
            self.assertEqual(0, self.call(operation='status')['instructions_requested'])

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
