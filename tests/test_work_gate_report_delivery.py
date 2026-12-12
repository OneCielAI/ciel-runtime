"""Every ended gate round's report reaches main as its receipt's durable notice (user 2026-12-11).

Grant 2026-12-10/11: rounds cancelled because main or a fork resumed, and rounds
whose actor answered before finish, lost their findings: work_side_resolve
refused the decision ("gate report is cancelled or incomplete") and the receipt
was quarantined as invalid_answer, and the next round replaced the only kept
round, so report-page could no longer read it.
"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_gate_cycle import GateCycle
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool
from ciel_runtime_support.work_workflow_prompts import DEFAULTS

HOST = {'token': 'x' * 40, 'agent_id': None}
IDENTITY = 'claude:gate-delivery-test'


def _entry(ident, finding='still waiting', evidence='run 7 failed'):
    return {'item_id': ident, 'finding': finding, 'evidence': evidence, 'source': 'fixture CI run 7',
            'checked_at': '2099-01-01T00:00:00Z', 'observed': 'conclusion=failure'}


class GateReportDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}

    def dispatch(self, name, args, host=HOST):
        return dispatch_work_tool(1, name, {'session_id': IDENTITY, **({'_host': host} if host else {}), **args},
                                  load_config=lambda: self.config, state_dir=self.root,
                                  respond=lambda _id, text, error=False: {'text': text, 'error': error})

    def ok(self, name, args, host=HOST):
        response = self.dispatch(name, args, host)
        self.assertFalse(response['error'], response)
        return json.loads(response['text'])

    def call(self, **args):
        return self.ok('work_side_gate_check', args)

    def poll(self, **extra):
        args = dict(operation='poll', idle=True, activity_epoch='a', fork_epoch='f', forks=[])
        args.update(extra)
        return self.call(**args)

    def seed(self):
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        from ciel_runtime_support import work_plan_tree as tree

        def change(doc):
            tree.set_plan(doc, {'title': 'Fixture', 'children': [
                {'title': 'Waiting A', 'waiting_on': 'fixture CI A'},
                {'title': 'Waiting B', 'waiting_on': 'fixture CI B'}]}, None)
        session_work_plan_store(self.root, IDENTITY).transaction(change)

    def start(self, at=1600):
        """A queued idle round of two waiting items."""
        self.seed()
        with patch('time.time', return_value=at - 600):
            self.poll()
        with patch('time.time', return_value=at):
            self.poll()
            status = self.call(operation='status')
            self.call(operation='instructions', epoch=status['instruction_epoch'],
                      text='Read the fixture CI runs.', expected_version=status['version'])
            ready = self.poll()
        self.assertEqual(('ready', True), (ready['state'], ready['queued']))
        return ready

    def claim(self):
        return self.ok('work_side_claim', {'owner': 'actor'})

    def actor_host(self, claimed):
        return {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation']}

    def items(self, round_id):
        return [row['id'] for row in self.call(operation='page', round_id=round_id)['items']]

    def receipt(self, receipt_id):
        return SideIntakeInbox(self.root, IDENTITY)._load(receipt_id)

    def assert_partial_notice(self, notice, status, reason, reported, total):
        self.assertTrue(notice.startswith('Ciel side asks main'), notice[:80])
        self.assertIn(DEFAULTS['gate_idle_report'], notice)
        self.assertIn(DEFAULTS['gate_idle_partial'], notice)
        # A partial report is never read as "the checker found nothing".
        self.assertNotIn(DEFAULTS['gate_idle_recheck'], notice)
        packet = json.loads(next(line for line in notice.splitlines() if line.startswith('{"round_id"')))
        self.assertEqual((status, reason, reported, total, False, False),
                         (packet['status'], packet['reason'], packet['reported'], packet['total'],
                          packet['coverage_complete'], packet['finished']))
        return packet

    def test_a_round_cancelled_by_main_activity_reaches_main_with_its_findings(self):
        ready = self.start()
        claimed = self.claim()['claim']
        self.assertEqual(ready['receipt_id'], claimed['receipt_id'])
        first, second = self.items(ready['round_id'])
        self.call(operation='report', round_id=ready['round_id'], entries=[_entry(first)])
        with patch('time.time', return_value=1700):
            cancelled = self.poll(idle=False, activity_epoch='b')
        self.assertEqual([{'round_id': ready['round_id'], 'status': 'cancelled'}], cancelled['reports_staged'])
        # Normal cancellation, not an error: the findings so far are kept.
        page = self.call(operation='report-page', round_id=ready['round_id'])
        self.assertEqual(('cancelled', 'main_resumed', None, True, False),
                         (page['status'], page['reason'], page['error'], page['cancelled'], page['finished']))
        self.assertEqual([('still waiting', None), (None, True)],
                         [(row.get('finding'), row.get('pending')) for row in page['entries']])
        # The receipt holds the report as its durable main notice.
        row = self.receipt(ready['receipt_id'])
        self.assertEqual('processed', row['stage'])
        self.assertEqual('pending', row['release_notice']['state'])
        packet = self.assert_partial_notice(row['release_notice']['text'], 'cancelled', 'main_resumed', 1, 2)
        self.assertEqual('idle', packet['trigger'])
        self.assertEqual(('answer', 'info', True, 'cancelled'),
                         (row['result']['action'], row['result']['kind'], row['result']['ask_main'],
                          row['result']['gate_report']['status']))
        # The host's next claim offers it (side intake off: gate only), and no actor starts.
        offered = self.claim()
        self.assertIsNone(offered['claim'])
        self.assertEqual([ready['receipt_id']], [notice['receipt_id'] for notice in offered['main_notices']])
        self.assertEqual(row['release_notice']['text'], offered['main_notices'][0]['text'])
        # The actor still running on the cancelled round changes nothing.
        late = self.dispatch('work_side_resolve', {'decision': {
            'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': 'late', 'reply': 'late'}},
            host=self.actor_host(claimed))
        self.assertTrue(late['error'])
        self.assertEqual(row['result'], self.receipt(ready['receipt_id'])['result'])
        with self.assertRaisesRegex(Exception, 'no longer active'):
            GateCycle(self.root, IDENTITY).report(round_id=ready['round_id'], entries=[_entry(second)])

    def test_the_notice_is_issued_once_through_the_existing_claim(self):
        ready = self.start()
        with patch('time.time', return_value=1700):
            self.poll(idle=False, activity_epoch='b')
        prepared = self.ok('work_side_wake', {'event_id': ready['receipt_id'], 'state': 'notice_prepare',
                                              'owner_nonce': 'host-1'})
        self.assertEqual('claimed', prepared['state'])
        again = self.ok('work_side_wake', {'event_id': ready['receipt_id'], 'state': 'notice_prepare',
                                           'owner_nonce': 'host-2'})
        self.assertEqual('already_issuing', again['state'])
        self.ok('work_side_wake', {'event_id': ready['receipt_id'], 'state': 'notice_appended',
                                   'attempt_id': prepared['attempt_id'], 'owner_nonce': 'host-1'})
        self.assertEqual([], self.claim()['main_notices'])

    def test_a_cancelled_round_with_every_entry_is_not_reported_as_finished(self):
        ready = self.start()
        self.call(operation='report', round_id=ready['round_id'],
                  entries=[_entry(ident) for ident in self.items(ready['round_id'])])
        with patch('time.time', return_value=1700):
            self.poll(idle=False, activity_epoch='b')
        notice = self.claim()['main_notices'][0]['text']
        packet = json.loads(next(line for line in notice.splitlines() if line.startswith('{"round_id"')))
        self.assertEqual(('cancelled', True, False, 2, 2), (packet['status'], packet['coverage_complete'],
                                                           packet['finished'], packet['reported'], packet['total']))
        self.assertIn(DEFAULTS['gate_idle_partial'], notice)
        self.assertNotIn(DEFAULTS['gate_idle_recheck'], notice)

    def test_a_round_cancelled_before_its_claim_settles_without_an_actor(self):
        ready = self.start()
        with patch('time.time', return_value=1700):
            self.poll(fork_epoch='f2', forks=[{'status': 'running'}])
        page = self.call(operation='report-page', round_id=ready['round_id'])
        self.assertEqual(('cancelled', 'fork_resumed', 0), (page['status'], page['reason'], page['reported']))
        offered = self.claim()
        self.assertIsNone(offered['claim'])
        self.assert_partial_notice(offered['main_notices'][0]['text'], 'cancelled', 'fork_resumed', 0, 2)

    def test_an_actor_answer_before_finish_is_an_incomplete_report_not_a_dropped_answer(self):
        ready = self.start()
        claimed = self.claim()['claim']
        first, _ = self.items(ready['round_id'])
        self.call(operation='report', round_id=ready['round_id'], entries=[_entry(first)])
        resolved = self.ok('work_side_resolve', {'decision': {
            'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': 'checked one item',
            'reply': 'B could not be read'}}, host=self.actor_host(claimed))
        notice = resolved['main_notice']
        self.assert_partial_notice(notice, 'incomplete', 'actor_ended_before_finish', 1, 2)
        self.assertTrue(notice.endswith('B could not be read'))
        self.assertEqual('incomplete', resolved['result']['gate_report']['status'])
        self.assertEqual('processed', self.receipt(ready['receipt_id'])['stage'])
        # The round ended: no in-flight round blocks the next one.
        self.assertIsNone(self.call(operation='status')['round_id'])
        with patch('time.time', return_value=2200):
            self.assertEqual('ready', self.poll()['state'])

    def test_a_retryable_actor_failure_keeps_the_round_and_a_terminal_one_reports_the_error(self):
        ready = self.start()
        claimed = self.claim()['claim']
        first, _ = self.items(ready['round_id'])
        self.call(operation='report', round_id=ready['round_id'], entries=[_entry(first)])
        retry = self.ok('work_side_fail', {'category': 'processing_error', 'reason': 'spawn refused'},
                        host=self.actor_host(claimed))
        self.assertNotIn('gate_report', retry)
        self.assertEqual('running', self.call(operation='report-page', round_id=ready['round_id'])['status'])
        self.assertEqual([], self.claim()['main_notices'])
        with patch('time.time', return_value=time.time() + 30):
            again = self.claim()['claim']
        self.assertEqual(ready['receipt_id'], again['receipt_id'])
        failed = self.ok('work_side_fail', {'category': 'invalid_answer', 'reason': 'no decision JSON'},
                         host=self.actor_host(again))
        self.assertEqual({'round_id': ready['round_id'], 'status': 'incomplete'}, failed['gate_report'])
        page = self.call(operation='report-page', round_id=ready['round_id'])
        self.assertEqual(('incomplete', 'actor_failed', 'invalid_answer', 2),
                         (page['status'], page['reason'], page['error']['category'], page['error']['attempts']))
        packet = self.assert_partial_notice(self.receipt(ready['receipt_id'])['release_notice']['text'],
                                            'incomplete', 'actor_failed', 1, 2)
        self.assertEqual('no decision JSON', packet['error']['reason'])

    def test_a_finished_round_whose_actor_vanished_is_reported_when_its_claim_lapses(self):
        ready = self.start()
        claimed = self.claim()['claim']
        self.call(operation='report', round_id=ready['round_id'],
                  entries=[_entry(ident) for ident in self.items(ready['round_id'])])
        self.call(operation='finish', round_id=ready['round_id'])
        # While its claim is live the actor commits the report itself.
        self.assertEqual([], self.claim()['main_notices'])
        self.assertEqual('received', self.receipt(ready['receipt_id'])['stage'])
        with patch('time.time', return_value=claimed['lease_until'] + 1):
            lapsed = self.claim()
        self.assertIsNone(lapsed['claim'])
        notice = lapsed['main_notices'][0]['text']
        self.assertIn(DEFAULTS['gate_idle_recheck'], notice)
        self.assertNotIn(DEFAULTS['gate_idle_partial'], notice)
        packet = json.loads(next(line for line in notice.splitlines() if line.startswith('{"round_id"')))
        self.assertEqual(('finished', True, True, 2), (packet['status'], packet['finished'],
                                                       packet['coverage_complete'], packet['reported']))

    def finish_all(self, round_id):
        self.call(operation='report', round_id=round_id, entries=[_entry(ident) for ident in self.items(round_id)])
        self.call(operation='finish', round_id=round_id)

    # Grant 2026-12-11 (8d973c70): finish OK at 19:42:53, the next round was
    # queued at 19:43:36, the actor's valid decision JSON came at 19:43:49, and
    # main never got the report (receipt left `received`).
    def test_a_finished_rounds_late_decision_still_reaches_main_after_the_next_round_starts(self):
        ready = self.start()
        claimed = self.claim()['claim']
        self.finish_all(ready['round_id'])
        with patch('time.time', return_value=2200):
            nxt = self.poll()
        self.assertEqual('ready', nxt['state'])
        host = self.actor_host(claimed)
        decision = {'action': 'answer', 'kind': 'info', 'ask_main': True,
                    'summary': 'round checked: 2 of 2', 'reply': 'both still waiting'}
        self.ok('work_side_understanding', {'state': 'prepare', 'decision': decision,
                                            'understanding': 'Gate round report for main.'}, host=host)
        resolved = self.ok('work_side_resolve', {'decision': decision}, host=host)
        self.assertEqual('finished', resolved['result']['gate_report']['status'])
        self.assertIn(DEFAULTS['gate_idle_recheck'], resolved['main_notice'])
        self.assertTrue(resolved['main_notice'].endswith('both still waiting'))
        self.assertEqual('processed', self.receipt(ready['receipt_id'])['stage'])
        offered = [row['receipt_id'] for row in self.claim()['main_notices']]
        self.assertIn(ready['receipt_id'], offered)
        # The new round is untouched.
        self.assertEqual((nxt['round_id'], 'running'), (self.call(operation='status')['round_id'],
                                                       self.call(operation='status')['status']))

    # Grant 2026-12-11 (fb3a922b): finish OK at 19:53:20, the actor was
    # interrupted before any decision JSON; the stored findings never reached main.
    def test_a_finished_round_whose_actor_sent_no_decision_is_delivered_by_the_host(self):
        ready = self.start()
        claimed = self.claim()['claim']
        self.finish_all(ready['round_id'])
        with patch('time.time', return_value=2200):
            self.poll()
        with patch('time.time', return_value=claimed['lease_until'] + 1):
            offered = self.claim()['main_notices']
        notice = next(row['text'] for row in offered if row['receipt_id'] == ready['receipt_id'])
        packet = json.loads(next(line for line in notice.splitlines() if line.startswith('{"round_id"')))
        self.assertEqual((ready['round_id'], 'finished', 2, 2), (packet['round_id'], packet['status'],
                                                                packet['reported'], packet['total']))

    def test_earlier_rounds_stay_readable_after_the_next_round_starts(self):
        ready = self.start()
        claimed = self.claim()['claim']
        self.call(operation='report', round_id=ready['round_id'],
                  entries=[_entry(ident) for ident in self.items(ready['round_id'])])
        self.call(operation='finish', round_id=ready['round_id'])
        resolved = self.ok('work_side_resolve', {'decision': {
            'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': 'all waiting',
            'reply': 'both still waiting'}}, host=self.actor_host(claimed))
        self.assertEqual('finished', resolved['result']['gate_report']['status'])
        self.assertIn(DEFAULTS['gate_idle_recheck'], resolved['main_notice'])
        with patch('time.time', return_value=2200):
            second = self.poll()
        self.assertEqual('ready', second['state'])
        old = self.call(operation='report-page', round_id=ready['round_id'])
        self.assertEqual(('finished', 2, ['still waiting', 'still waiting']),
                         (old['status'], old['reported'], [row['finding'] for row in old['entries']]))
        status = self.call(operation='status')
        self.assertEqual((second['round_id'], 'running'), (status['round_id'], status['status']))
        self.assertNotIn(ready['round_id'], GateCycle(self.root, IDENTITY).pending_reports())

    def test_cancelled_report_delivery_uses_migrated_sqlite_stores_too(self):
        ready = self.start()
        first, _ = self.items(ready['round_id'])
        self.call(operation='report', round_id=ready['round_id'], entries=[_entry(first)])
        from ciel_runtime_support.work_gate_check_record import migrate_storage
        migrate_storage(self.root, writers_quiesced=True)
        inbox = SideIntakeInbox(self.root, IDENTITY)
        inbox.migrate_storage(writers_quiesced=True)
        with patch('time.time', return_value=1700):
            self.poll(idle=False, activity_epoch='b')
        offered = self.claim()
        self.assertIsNone(offered['claim'])
        self.assert_partial_notice(offered['main_notices'][0]['text'], 'cancelled', 'main_resumed', 1, 2)
        # The legacy JSON remains import evidence, not the notice's authority.
        self.assertEqual('received', json.loads(inbox._event_path('pending', ready['receipt_id']).read_text(
            encoding='utf-8'))['stage'])
        self.assertEqual('processed', self.receipt(ready['receipt_id'])['stage'])

    def test_an_owed_cancelled_report_survives_a_new_manual_round_before_reconcile(self):
        ready = self.start()
        first, _ = self.items(ready['round_id'])
        self.call(operation='report', round_id=ready['round_id'], entries=[_entry(first)])
        cycle = GateCycle(self.root, IDENTITY)
        # A cancelled round ends, then an operator starts the next one before
        # any claim/reconcile ran. Its archive keeps the notice obligation too.
        board = {'nodes': [{'id': 'new', 'status': 'blocked'}]}
        cycle.poll(board, now=1700, activity_epoch='b', fork_epoch='f', main_idle=False, forks=[])
        new = cycle.run(board, now=1701, prompt='check the new item')
        self.assertNotEqual(ready['round_id'], new['round_id'])
        old = cycle.report_page(round_id=ready['round_id'])
        self.assertEqual(('cancelled', 'main_resumed', 1, 2),
                         (old['status'], old['reason'], old['reported'], old['total']))
        offered = self.claim()
        self.assertIsNone(offered['claim'])  # new manual round was not queued here
        self.assert_partial_notice(offered['main_notices'][0]['text'], 'cancelled', 'main_resumed', 1, 2)
        self.assertEqual(new['round_id'], cycle.status()['round_id'])
        self.assertEqual([], cycle.pending_reports())

    def test_a_lost_staging_write_is_recovered_by_the_next_claim(self):
        ready = self.start()
        # The round ends without the router's reconcile (a crash between writes).
        with patch('time.time', return_value=1700):
            GateCycle(self.root, IDENTITY).poll({'nodes': []}, now=1700, activity_epoch='b', fork_epoch='f',
                                                main_idle=True, forks=[])
        self.assertEqual([ready['round_id']], GateCycle(self.root, IDENTITY).pending_reports())
        self.assertEqual('received', self.receipt(ready['receipt_id'])['stage'])
        offered = self.claim()
        self.assertEqual([ready['receipt_id']], [row['receipt_id'] for row in offered['main_notices']])
        self.assertEqual([], GateCycle(self.root, IDENTITY).pending_reports())

    def test_a_crash_after_terminal_failure_write_is_recovered_by_the_next_claim(self):
        ready = self.start()
        claimed = self.claim()['claim']
        # fail() committed its terminal row, then the host died before
        # actor_failed() could end the round and stage its report.
        from ciel_runtime_support.side_intake_processing import fail
        fail(self.root, IDENTITY, claimed['receipt_id'], claimed['generation'],
             {'category': 'invalid_answer', 'reason': 'malformed decision'})
        self.assertEqual('running', self.call(operation='report-page', round_id=ready['round_id'])['status'])
        offered = self.claim()
        self.assertIsNone(offered['claim'])
        packet = self.assert_partial_notice(offered['main_notices'][0]['text'], 'incomplete', 'actor_failed', 0, 2)
        self.assertEqual('malformed decision', packet['error']['reason'])
        self.assertIsNone(self.call(operation='status')['round_id'])

    def test_a_failed_inbox_admission_owes_main_nothing(self):
        cycle = GateCycle(self.root, IDENTITY)
        run = cycle.run({'nodes': [{'id': 'n1', 'status': 'blocked'}]}, now=1000, prompt='check n1')
        cycle.cancel(round_id=run['round_id'])
        self.assertEqual([], cycle.pending_reports())
        page = cycle.report_page(round_id=run['round_id'])
        self.assertEqual(('cancelled', 'inbox_admission_failed', 'manual'),
                         (page['status'], page['reason'], page['trigger']))

    def test_a_record_from_before_round_status_reads_as_before(self):
        cycle = GateCycle(self.root, IDENTITY)
        legacy = {'id': 'old', 'items': [{'id': 'n1'}], 'reports': {'n1': _entry('n1')}, 'finished': True}
        cycle.record.write({'unified': {'round': legacy, 'version': 3}})
        page = cycle.report_page(round_id='old')
        self.assertEqual(('finished', True, False), (page['status'], page['finished'], page['cancelled']))
        self.assertEqual([], cycle.pending_reports())
        cycle.record.write({'unified': {'round': {**legacy, 'finished': False}, 'last_cancelled_round': 'old',
                                        'version': 4}})
        self.assertEqual('cancelled', cycle.report_page(round_id='old')['status'])


if __name__ == '__main__':
    unittest.main()
