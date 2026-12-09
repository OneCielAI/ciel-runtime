import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.work_gate_cycle import GateCycle
from ciel_runtime_support.work_plan_tree import WorkPlanError


class GateCycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cycle = GateCycle(Path(self.tmp.name), 'claude:test-gate')
        self.board = {'nodes': [{'id': str(n), 'status': 'blocked'} for n in range(501)]}

    def poll(self, now, **kw):
        args = dict(now=now, activity_epoch='a', fork_epoch='f', main_idle=True, forks=[])
        args.update(kw)
        return self.cycle.poll(self.board, **args)

    def ready(self):
        self.poll(0)
        result = self.poll(600)
        self.assertEqual('instructions_required', result['state'])
        self.assertEqual(501, result['total'])
        self.assertNotIn('items', result)
        self.cycle.instructions(epoch=0, text='Read latest primary sources', expected_version=result['version'])
        return self.poll(601)

    def test_exhaustive_paging_and_coverage(self):
        result = self.ready()
        self.assertEqual('ready', result['state'])
        ident = result['round_id']
        offset = 0
        count = 0
        while offset is not None:
            page = self.cycle.page(round_id=ident, offset=offset)
            entries = [{'item_id': row['id'], 'finding': 'Still blocked', 'evidence': 'source unavailable'}
                       for row in page['items']]
            report = self.cycle.report(round_id=ident, entries=entries)
            count += len(entries)
            offset = page['next_offset']
        self.assertEqual(501, count)
        self.assertTrue(report['coverage_complete'])
        self.assertTrue(self.cycle.finish(round_id=ident)['coverage_complete'])
        saved = self.cycle.report_page(round_id=ident, offset=500)
        self.assertTrue(saved['finished'])
        self.assertEqual('500', saved['entries'][0]['item_id'])
        self.assertIsNone(saved['next_offset'])
        self.assertEqual('not_due', self.poll(1200)['state'])
        self.assertEqual('ready', self.poll(1201)['state'])

    def test_incomplete_report_cannot_finish(self):
        result = self.ready()
        with self.assertRaisesRegex(WorkPlanError, 'coverage incomplete'):
            self.cycle.finish(round_id=result['round_id'])

    def test_resumed_fork_cancels_old_round_and_instructions(self):
        result = self.ready()
        self.poll(602, fork_epoch='f2', forks=[{'status': 'resuming'}])
        with self.assertRaisesRegex(WorkPlanError, 'no longer active'):
            self.cycle.page(round_id=result['round_id'])
        self.assertNotIn('instructions', self.cycle.status())

    def test_unknown_native_status_cancels_round_and_restarts_idle_proof(self):
        result = self.ready()
        self.assertEqual('fork_state_unknown', self.poll(602, forks=[{'status': 'future'}])['state'])
        with self.assertRaisesRegex(WorkPlanError, 'no longer active'):
            self.cycle.page(round_id=result['round_id'])
        self.assertEqual('not_idle_long_enough', self.poll(1202)['state'])
        self.assertEqual('ready', self.poll(1802)['state'])

    def test_activity_between_polls_cancels_round_but_preserves_instructions(self):
        result = self.ready()
        self.poll(602, activity_epoch='next-turn')
        with self.assertRaisesRegex(WorkPlanError, 'no longer active'):
            self.cycle.page(round_id=result['round_id'])
        self.assertIn('instructions', self.cycle.status())
        self.assertTrue(self.cycle.report_page(round_id=result['round_id'])['cancelled'])

    def test_version_and_epoch_checks(self):
        self.poll(0)
        result = self.poll(600)
        with self.assertRaisesRegex(WorkPlanError, 'state changed'):
            self.cycle.instructions(epoch=0, text='read', expected_version=result['version'] - 1)
        with self.assertRaisesRegex(WorkPlanError, 'epoch changed'):
            self.cycle.instructions(epoch=9, text='read', expected_version=result['version'])

    def test_instruction_inventory_is_exhaustive_and_paged(self):
        self.poll(0)
        requested = self.poll(600)
        ids = []
        offset = 0
        while offset is not None:
            page = self.cycle.instruction_page(epoch=requested['instruction_epoch'], offset=offset, limit=100)
            ids.extend(row['id'] for row in page['items'])
            offset = page['next_offset']
        self.assertEqual(501, len(set(ids)))

    def test_added_target_invalidates_pending_instruction_inventory(self):
        self.poll(0)
        request = self.poll(600)
        self.board['nodes'].append({'id': 'new', 'status': 'blocked'})
        updated = self.poll(601)
        self.assertEqual('instructions_required', updated['state'])
        self.assertEqual(1, updated['instruction_epoch'])
        with self.assertRaisesRegex(WorkPlanError, 'inventory changed'):
            self.cycle.instruction_page(epoch=request['instruction_epoch'])

    def test_requested_once_and_disabled(self):
        self.poll(0)
        self.assertEqual('instructions_required', self.poll(600)['state'])
        self.assertEqual('awaiting_instructions', self.poll(1200)['state'])
        self.assertEqual('disabled', self.poll(1800, enabled=False)['state'])

    def finished_round(self):
        result = self.ready()
        ident = result['round_id']
        self.cycle.report(round_id=ident, entries=[
            {'item_id': str(n), 'finding': 'Still blocked', 'evidence': 'source unavailable'} for n in range(501)])
        self.cycle.finish(round_id=ident)
        return result

    def test_restarted_host_epochs_read_as_activity_without_host_start(self):
        # The defect Ganti showed on 2026-12-09: a new host process counts its
        # epochs from zero, and read against the previous process's epochs they
        # look like a fork run, so main's instructions are dropped and main is
        # asked again after every restart.
        self.finished_round()
        self.poll(700, activity_epoch='1', fork_epoch='0')
        asked = self.poll(1301, activity_epoch='1', fork_epoch='0')
        self.assertEqual('instructions_required', asked['state'])
        self.assertEqual(1, asked['instruction_epoch'])

    def test_host_start_keeps_instructions_and_repeats_after_the_interval(self):
        self.finished_round()
        first = self.poll(700, activity_epoch='1', fork_epoch='0', host_start=True, resume=True)
        self.assertEqual('not_idle_long_enough', first['state'])
        self.assertEqual(601, first['due_in'])
        self.assertEqual({'epoch': 0, 'text': 'Read latest primary sources'}, self.cycle.status()['instructions'])
        self.assertEqual('not_idle_long_enough', self.poll(1299, activity_epoch='1', fork_epoch='0', resume=True)['state'])
        again = self.poll(1301, activity_epoch='1', fork_epoch='0', resume=True)
        self.assertEqual('ready', again['state'])
        self.assertEqual(0, again['instruction_epoch'])
        self.assertEqual('Read latest primary sources', self.cycle.page(round_id=again['round_id'])['instructions'])

    def test_host_start_ends_the_previous_process_round(self):
        result = self.ready()
        self.poll(602, activity_epoch='1', fork_epoch='0', host_start=True)
        with self.assertRaisesRegex(WorkPlanError, 'no longer active'):
            self.cycle.page(round_id=result['round_id'])
        self.assertTrue(self.cycle.report_page(round_id=result['round_id'])['cancelled'])
        self.assertIn('instructions', self.cycle.status())

    def test_host_start_still_sees_a_fork_and_activity_after_it(self):
        self.finished_round()
        self.poll(700, activity_epoch='1', fork_epoch='0', host_start=True)
        self.poll(701, activity_epoch='1', fork_epoch='1', forks=[{'status': 'running'}])
        self.assertNotIn('instructions', self.cycle.status())

    def test_resume_never_asks_main_for_instructions(self):
        self.poll(0, host_start=True, resume=True)
        resumed = self.poll(600, resume=True)
        self.assertEqual({'state': 'resume_without_instructions', 'instruction_epoch': 0},
                         {key: resumed[key] for key in ('state', 'instruction_epoch')})
        self.assertIsNone(self.cycle.status()['instructions_requested'])
        self.assertEqual('instructions_required', self.poll(601)['state'])
        self.assertEqual('resume_without_instructions', self.poll(602, resume=True)['state'])
        self.assertEqual(0, self.cycle.status()['instructions_requested'])
