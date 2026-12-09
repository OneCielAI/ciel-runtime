"""An approval SSE event is checked against the registered request message alone (user decision 2026-11-18).

The whole-thread read (200 replies a page, 8 pages) failed with "Source thread
exceeds page limit" on long Walkie threads (Andy: 134 side events). The mod part
runs under Node (tests/workflow_approval_read_harness.mjs); the router part uses
the real MCP dispatch, side inbox and session store. The periodic re-check that
also used this reader was deleted on 2026-12-09 (the approval SSE delivers it).
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_work_approval_workflow import CONVERSATION, REQUESTER, WorkflowCase, approval, approval_event

ROOT = Path(__file__).resolve().parents[1]


class ApprovalReadHarnessTests(unittest.TestCase):
    def run_harness(self, scenario):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)
            (path / 'package.json').write_text('{"type":"module"}')
            shutil.copyfile(ROOT / 'tests/workflow_approval_read_harness.mjs', path / 'test.mjs')
            shutil.copyfile(ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks/side-intake.js', path / 'side-intake.js')
            shutil.copyfile(ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js', path / 'texts.generated.js')
            done = subprocess.run(['node', str(path / 'test.mjs'), scenario], capture_output=True, text=True,
                                  encoding='utf8', check=True, timeout=60)
        return json.loads(done.stdout)

    def test_a_request_on_a_2000_reply_thread_is_checked_with_one_read(self):
        row = self.run_harness('long-thread')
        self.assertEqual((1, ['walkie_read_messages'], '9099'), (row['reads'], row['tools'], row['after']))
        self.assertEqual((1, 1, 1), (row['checks'], row['rows'], row['approvals']))

    def test_requests_of_one_conversation_are_batched_in_the_router_order(self):
        row = self.run_harness('batch')
        self.assertEqual(1, row['reads'])
        self.assertEqual(['p0', 'p1', 'p3'], row['order'])

    def test_a_row_without_approvals_reads_replies_after_its_cursor_only_when_changed(self):
        row = self.run_harness('no-approvals')
        # At most two reply pages, starting after the recorded cursor; the cursor advances.
        self.assertEqual((3, 2, '11000', '11400', 400), (row['firstReads'], row['firstReplyCalls'], row['firstReplyAfter'],
                                                        row['cursor'], row['replyRows']))
        # Unchanged since the last check: one read and nothing else.
        self.assertEqual((1, ['walkie_read_messages']), (row['unchangedReads'], row['unchangedTools']))

    def test_rows_outside_the_registered_thread_or_conversation_are_refused(self):
        row = self.run_harness('forged')
        self.assertEqual(0, row['checks'])
        self.assertEqual([('a', 'thread'), ('b', 'conversation'), ('c', 'thread')],
                         [(item['root_id'], item['reason']) for item in row['refused']])


def request_read(message_id, row, *replies):
    return {'source_context': 'verified_request', 'conversation_id': CONVERSATION, 'message_id': message_id,
            'messages': [row, *replies]}


class RouterRequestReadTests(WorkflowCase):
    def ready(self):
        root = self.create()
        self.submit(root)
        self.register(root, 1)
        return root

    def request_row(self, root, **extra):
        return {'id': '9100', 'thread_root_id': '9001', 'text': 'summary ' + self.code(root), 'approvers': [REQUESTER],
                **extra}

    def test_a_decision_recorded_as_a_reply_to_the_request_counts(self):
        root = self.ready()
        reply = {'id': '9150', 'thread_root_id': '9001', 'reply_to_message_id': '9100', 'approvals': [approval()]}
        done = self.sse(approval_event('9100', event_id='evt-reply'), 'walkie:evt-reply',
                        request_read('9100', self.request_row(root), reply))
        self.assertTrue(done['applied'], done)
        self.assertEqual('executing', self.state(root))

    def test_a_forged_row_outside_the_thread_or_conversation_is_refused(self):
        root = self.ready()
        forged = [
            request_read('9100', self.request_row(root, thread_root_id='7777', approvals=[approval()])),
            request_read('9100', self.request_row(root, thread_root_id=None, approvals=[approval()])),
            request_read('9100', self.request_row(root, conversation_id='99999999-2222-3333-4444-555555555555',
                                                  approvals=[approval()])),
            {**request_read('9100', self.request_row(root, approvals=[approval()])),
             'conversation_id': '99999999-2222-3333-4444-555555555555'},
            request_read('9999', self.request_row(root, id='9999', approvals=[approval()])),
            # A reply that approves another message does not approve the request.
            request_read('9100', self.request_row(root), {'id': '9150', 'thread_root_id': '9001',
                                                          'reply_to_message_id': '9101', 'approvals': [approval()]}),
        ]
        results = [self.sse(approval_event('9100', event_id='evt-forged-%d' % n), 'walkie:evt-forged-%d' % n, source)
                   for n, source in enumerate(forged)]
        self.assertEqual([False] * len(forged), [row['applied'] for row in results])
        self.assertEqual('awaiting_approval', self.state(root))
        self.assertEqual([], self.runnable(root))


if __name__ == '__main__':
    unittest.main()
