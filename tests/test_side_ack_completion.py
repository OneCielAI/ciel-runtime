"""166788 H5/H6 (Daniel 167049): receipt observations and when completed is owed.

A pure answer (answer + status/info, not ask_main/relay/complaint) whose public
reply Walkie accepted owes a completed status on the message the host ACKed
and read back. create, update, prioritize, ask_main and relay stay at the ACK.
The receipt keeps the ACK target, its read-back time, the public reply's own
message id, when main got the original, and when completed was written.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import side_notice
from ciel_runtime_support.side_forward import offered
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.side_intake_processing import claim, fail, finish
from ciel_runtime_support.side_reply_outbox import pending, prepare, record

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = 'claude:ack-completion'
ROOM = '256a28fd-f1c3-443a-9782-19405288a8d3'
TARGET = {'conversation_id': ROOM, 'message_id': '172058'}


def walkie_event(message_id='172036'):
    return json.dumps({'type': 'com.ciel.walkie.support.message', 'data': {
        'conversation': ROOM, 'message_id': message_id, 'thread_root_id': message_id,
        'text': 'is the export done?', 'agent_context': {
            'work_ack': {'required': True, 'message_id': '172058', 'conversation_id': ROOM}}}})


class SideAckCompletionTests(unittest.TestCase):
    def setUp(self):
        self.raw = tempfile.TemporaryDirectory()
        self.root = Path(self.raw.name)
        self.inbox = SideIntakeInbox(self.root, IDENTITY)
        self.route = {'source_kind': 'external_event', 'channel': 'external:default',
                      'sender_id': 'http://walkie.invalid/conversations/' + ROOM}

    def tearDown(self):
        self.raw.cleanup()

    def settle(self, result, key='event'):
        # One source message per event: the claim serializes events of one source.
        self.serial = getattr(self, 'serial', 172036) + 1
        receipt = self.inbox.receive(walkie_event(str(self.serial)), key, route=self.route)['receipt_id']
        leased = claim(self.root, IDENTITY, 'actor')
        finish(self.root, IDENTITY, receipt, leased['generation'], {
            'summary': 's', 'reply': 'The export finished at 10:00.', 'delivery': 'pending',
            'work_ack_target': TARGET, 'ack_state': 'written', 'ack_verified_at': 1.0, **result})
        return receipt

    def send(self, receipt, message_id='172099'):
        out = prepare(self.root, IDENTITY, receipt, config={})
        self.assertEqual('submitting', out['state'], out)
        return record(self.root, IDENTITY, receipt, 'submitted', attempt_id=out['attempt_id'],
                      message_id=message_id, config={})

    def test_a_pure_answer_owes_completed_on_the_acked_message_after_its_reply_is_sent(self):
        receipt = self.settle({'action': 'answer', 'kind': 'status'})
        self.assertIsNone(self.inbox._load(receipt).get('source_status'), 'nothing owed before the send')
        recorded = self.send(receipt)
        self.assertTrue(recorded['source_status_owed'])
        row = self.inbox._load(receipt)
        self.assertEqual('172099', row['result']['public_reply_message_id'])
        job = prepare(self.root, IDENTITY, receipt, config={}, source_status=True)
        status = job['source_status']
        self.assertEqual(('completed', TARGET, True, True),
                         (status['phase'], status['target'], status['after_ack'], status['send']))
        record(self.root, IDENTITY, receipt, 'submitted', attempt_id=job['attempt_id'], source_status=True)
        row = self.inbox._load(receipt)
        self.assertEqual('submitted', row['source_status']['state'])
        self.assertIsInstance(row['source_status']['completed_at'], float)
        summary = SideIntakeInbox._public_summary(receipt, row, now=2.0)
        self.assertEqual((ROOM + '/172058', 1.0, '172099'),
                         (summary['work_ack_target'], summary['ack_verified_at'], summary['public_reply_message_id']))
        self.assertEqual(row['source_status']['completed_at'], summary['completed_at'])
        self.assertEqual([], pending(self.root, IDENTITY))

    def test_create_ask_main_and_relay_stay_at_the_ack(self):
        for index, result in enumerate((
                {'action': 'answer', 'kind': 'info', 'ask_main': True},
                {'action': 'update', 'kind': 'request', 'item_id': 'n1', 'relay': {'item_id': 'n1'}},
                {'action': 'create', 'kind': 'request', 'item_id': 'n2'},
                {'action': 'answer', 'kind': 'status', 'complaint': True})):
            with self.subTest(result=result):
                receipt = self.settle(result, key='event-%d' % index)
                recorded = self.send(receipt)
                self.assertNotIn('source_status_owed', recorded)
                status = self.inbox._load(receipt).get('source_status') or {}
                self.assertNotEqual('completed', status.get('phase'))

    def test_no_verified_ack_target_means_no_completed(self):
        receipt = self.inbox.receive(walkie_event(), 'no-ack', route=self.route)['receipt_id']
        leased = claim(self.root, IDENTITY, 'actor')
        finish(self.root, IDENTITY, receipt, leased['generation'], {
            'action': 'answer', 'kind': 'status', 'summary': 's', 'reply': 'r', 'delivery': 'pending'})
        recorded = self.send(receipt)
        self.assertNotIn('source_status_owed', recorded)
        self.assertIsNone(self.inbox._load(receipt).get('source_status'))

    def test_a_failed_or_uncertain_send_owes_nothing(self):
        for index, state in enumerate(('failed', 'uncertain')):
            receipt = self.settle({'action': 'answer', 'kind': 'status'}, key='unsent-%d' % index)
            out = prepare(self.root, IDENTITY, receipt, config={})
            recorded = record(self.root, IDENTITY, receipt, state, attempt_id=out['attempt_id'],
                              message_id='172099', config={})
            self.assertNotIn('source_status_owed', recorded)
            row = self.inbox._load(receipt)
            self.assertIsNone(row.get('source_status'))
            self.assertNotIn('public_reply_message_id', row['result'])

    def test_main_forward_time_is_recorded_when_the_original_reaches_main(self):
        receipt = self.inbox.receive(walkie_event(), 'quarantined', route=self.route)['receipt_id']
        leased = claim(self.root, IDENTITY, 'actor')
        fail(self.root, IDENTITY, receipt, leased['generation'], {
            'category': 'invalid_answer', 'reason': 'host ACK unconfirmed after a re-check',
            'held_decision': '{"action":"answer","kind":"status","summary":"s","reply":"r"}'})
        forward = offered(self.inbox)[0]
        self.assertIn('"action":"answer"', forward['text'], 'main gets the held decision')
        self.assertIn('ACK를 다시 읽어 확인하지 못해', forward['text'])
        self.assertIsNone(self.inbox._load(receipt).get('main_forward_at'))
        claimed = side_notice.prepare(self.inbox, receipt, 'owner', text=forward['text'][:8000])
        side_notice.record(self.inbox, receipt, 'appended', claimed['attempt_id'], owner_nonce='owner')
        row = self.inbox._load(receipt)
        self.assertIsInstance(row['main_forward_at'], float)
        self.assertEqual(row['main_forward_at'], SideIntakeInbox._public_summary(receipt, row, now=2.0)['main_forward_at'])


@unittest.skipUnless(shutil.which('node'), 'node required')
class SideAnswerCompletionModTests(unittest.TestCase):
    def run_harness(self, mode):
        hooks = ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks'
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)
            (path / 'package.json').write_text('{"type":"module"}')
            shutil.copyfile(ROOT / 'tests/side_answer_completion_harness.mjs', path / 'test.mjs')
            for name in ('side-intake.js', 'texts.generated.js'):
                shutil.copyfile(hooks / name, path / name)
            done = subprocess.run(['node', str(path / 'test.mjs'), mode], capture_output=True, text=True,
                                  encoding='utf8', check=True, timeout=60)
        return json.loads(done.stdout)

    def test_the_host_passes_the_reply_id_and_writes_completed_after_the_ack(self):
        row = self.run_harness('answer')
        self.assertEqual('172099', row['replyMessageId'])
        self.assertEqual([{'conversation_id': ROOM, 'message_id': '172058', 'version': 1,
                           'state': 'completed', 'client_id': 'complete-key'}], row['statusWrites'])
        self.assertEqual((['submitted'], 'completed'), (row['statusRecords'], row['finalState']))

    def test_nothing_is_written_when_the_router_owes_no_completed(self):
        row = self.run_harness('not_owed')
        self.assertEqual('172099', row['replyMessageId'])
        self.assertEqual(([], [], 'ack'), (row['statusWrites'], row['statusRecords'], row['finalState']))


if __name__ == '__main__':
    unittest.main()
