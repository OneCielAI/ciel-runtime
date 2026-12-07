"""The side host requires the Walkie ACK and note the event's guidance asks for.

Daniel 2026-11-27 (Walkie 162826/162830): side events finished as Work updates
with no ACK or memo on the source message (162787: three receipts, sent_via
null). When the guidance asks for messages.work.update state="ack" first, the
host reads this agent's own status back before a decision commits.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks'


class SideAckGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)
            (path / 'package.json').write_text('{"type":"module"}')
            shutil.copyfile(ROOT / 'tests' / 'side_ack_gate_harness.mjs', path / 'test.mjs')
            for name in ('side-intake.js', 'texts.generated.js'):
                shutil.copyfile(HOOKS / name, path / name)
            done = subprocess.run(['node', str(path / 'test.mjs')], capture_output=True, text=True,
                                  encoding='utf8', check=True, timeout=60)
        cls.result = json.loads(done.stdout)

    def test_a_missing_ack_memo_is_corrected_asking_only_for_the_memo_then_commits(self):
        # 166788: the side gate refuses side Walkie writes, so the correction
        # asks for ack_memo and never tells the actor to call messages.work.update.
        row = self.result['missing_then_acked']
        self.assertEqual([{'to': 'actor-missing_then_acked', 'ackText': True, 'asksMemo': True, 'namesMessage': True,
                           'allowsTools': True, 'namesClient': False, 'forbidsDirectWrite': True}], row['sends'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))
        self.assertEqual({'conversation_id': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '41'},
                         row['readbacks'][0])

    def test_a_second_missing_ack_still_commits_the_decision_and_logs_the_shortfall(self):
        # Andy 2026-11-27 9d0578fb1be6: the 163057 approval's release of
        # n2967/n2968 was dropped as invalid_answer because the ACK was missing.
        row = self.result['missing_twice']
        self.assertEqual(1, len(row['sends']))
        self.assertTrue(row['sends'][0]['ackText'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))
        self.assertTrue(any('ACK' in text for text in row['shortfallLogs']), row['shortfallLogs'])

    def test_an_ack_without_a_memo_is_not_the_required_ack(self):
        row = self.result['ack_without_memo']
        self.assertEqual(1, len(row['sends']))
        self.assertTrue(row['sends'][0]['ackText'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))

    def test_the_prompt_and_correction_carry_the_events_own_ack_client_id(self):
        # Andy 2026-11-27: actors invented textbook UUIDs (a1b2c3d4-e5f6-...,
        # 123e4567-e89b-...) as client_id; a reused key got 409 and no ACK.
        row = self.result['missing_then_acked']
        self.assertEqual({'conversation_id': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '41',
                          'client_id': 'eeeeeeee-eeee-4eee-aeee-eeeeeeeeeeee'},
                         {key: row['promptAck'][key] for key in ('conversation_id', 'message_id', 'client_id')})
        self.assertTrue(row['promptAck']['rule'])
        self.assertIsNone(self.result['no_guidance']['promptAck'])

    def test_a_gate_correction_leaves_the_shape_correction_available(self):
        row = self.result['ack_then_bad_summary']
        self.assertEqual(2, len(row['sends']))
        self.assertTrue(row['sends'][0]['ackText'])
        self.assertFalse(row['sends'][1]['ackText'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))

    def test_prose_after_a_gate_correction_commits_the_decision_the_gate_held(self):
        # Andy 2026-11-27 965d84239d22: the held decision was lost to prose.
        row = self.result['ack_then_prose']
        self.assertEqual(1, len(row['sends']))
        self.assertTrue(row['sends'][0]['ackText'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))
        self.assertTrue(any('ACK' in text for text in row['shortfallLogs']), row['shortfallLogs'])

    def test_a_recorded_ack_with_memo_commits_without_correction(self):
        row = self.result['acked']
        self.assertEqual(([], 1, []), (row['sends'], row['resolves'], row['failures']))

    def test_events_without_ack_guidance_are_not_read_back(self):
        row = self.result['no_guidance']
        self.assertEqual(([], [], 1), (row['readbacks'], row['sends'], row['resolves']))

    def test_an_expired_claim_still_owned_by_the_actor_does_not_lose_its_decision(self):
        row = self.result['expired_before_prepare']
        self.assertEqual(([], 1, []), (row['sends'], row['resolves'], row['failures']))

    def test_an_unreadable_ack_posts_and_commits_nothing_and_hands_the_decision_to_main(self):
        # 166788 H1/G1: "읽기 실패 ... 공개 전송·processed 처리하지 않으며, 1회 재확인
        # 뒤에도 같으면 메인에 원문 1회 인계". The decision rides with the original.
        row = self.result['readback_unavailable']
        self.assertEqual(([], 0), (row['writes'], row['resolves']))
        self.assertEqual(1, len(row['failures']))
        self.assertIn('could not be read', row['failures'][0]['reason'])
        self.assertIn('"action":"create"', row['failures'][0]['held'])

    # 166788 H1 (Daniel 167049): the host writes the ACK the actor cannot.
    def test_the_host_writes_the_first_ack_with_the_actors_memo_and_reads_it_back(self):
        row = self.result['host_first_ack']
        self.assertEqual([{'conversation_id': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '41',
                           'state': 'ack', 'version': 0, 'client_id': 'eeeeeeee-eeee-4eee-aeee-eeeeeeeeeeee',
                           'memo': 'CSV export 요청을 새 Work로 등록합니다'}], row['writes'])
        self.assertEqual(([], 1, []), (row['sends'], row['resolves'], row['failures']))
        # Read before the write and after it (readback), then the commit.
        self.assertEqual(2, len(row['readbacks']))
        self.assertEqual({'conversation_id': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '41'},
                         row['resolveAck']['target'])
        self.assertEqual('written', row['resolveAck']['state'])
        self.assertIsInstance(row['resolveAck']['verified_at'], (int, float))

    def test_the_ack_goes_to_the_work_ack_note_message(self):
        row = self.result['host_ack_note_target']
        self.assertEqual(['172058'], [write['message_id'] for write in row['writes']])
        self.assertEqual('172058', row['promptAck']['message_id'])
        self.assertEqual((1, []), (row['resolves'], row['failures']))

    def test_no_ack_when_work_ack_says_none_is_required(self):
        row = self.result['work_ack_not_required']
        self.assertEqual(([], [], None, 1), (row['writes'], row['readbacks'], row['promptAck'], row['resolves']))

    def test_an_unconfirmed_host_ack_posts_and_commits_nothing(self):
        row = self.result['host_ack_unconfirmed']
        self.assertEqual(1, len(row['writes']), 'written once, never blindly resent')
        self.assertEqual(0, row['resolves'])
        self.assertEqual(1, len(row['failures']))
        self.assertIn('host ACK unconfirmed', row['failures'][0]['reason'])
        # Not dropped: main gets the decision beside the original.
        self.assertIn('"title":"CSV export"', row['failures'][0]['held'])

    def test_a_read_that_throws_after_the_write_is_rechecked_then_handed_to_main(self):
        row = self.result['host_ack_read_throws']
        self.assertEqual(1, len(row['writes']), 'written once, never blindly resent')
        self.assertEqual((0, 1), (row['resolves'], len(row['failures'])))
        self.assertIn('host ACK unconfirmed after a re-check', row['failures'][0]['reason'])
        self.assertTrue(row['failures'][0]['held'])

    def test_a_409_from_a_concurrent_ack_with_memo_counts_as_present(self):
        # 166788 G5: Walkie answers 409 (version changed); the ACK main left
        # first is read back and stands. One write, no loop, the decision commits.
        row = self.result['host_ack_conflict_present']
        self.assertEqual(1, len(row['writes']))
        self.assertEqual((1, []), (row['resolves'], row['failures']))
        self.assertEqual('written', row['resolveAck']['state'])

    def test_a_memo_given_after_the_correction_is_written_then_commits(self):
        row = self.result['memo_after_correction']
        self.assertEqual(1, len(row['sends']))
        self.assertTrue(row['sends'][0]['asksMemo'])
        self.assertEqual(['ack'], [write['state'] for write in row['writes']])
        self.assertEqual((1, []), (row['resolves'], row['failures']))

    def test_the_actor_prompt_asks_for_ack_memo_and_forbids_direct_walkie_writes(self):
        text = self.result['host_first_ack']['promptInstruction']
        self.assertIn('"ack_memo"', text)
        self.assertIn('messages.work.update를 직접 부르지 마십시오', text)
        self.assertNotIn('complete(completed) 처리하십시오', text)


if __name__ == '__main__':
    unittest.main()
