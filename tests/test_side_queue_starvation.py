"""Side queue starvation (Andy and KOBE, 2026-11-19).

Agent status echoes filled the side queue (Andy: 2,728 unclaimed events, 1,700
in six hours on four threads); requests waited behind the echoes; ask_main never
reached the router because the mod dropped the field.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.side_intake_processing import claim, finish
from ciel_runtime_support.side_reply_outbox import prepare
from ciel_runtime_support.side_work_decision import apply, validate
from ciel_runtime_support.work_plan_store import session_work_plan_store

IDENTITY = 'claude:parent'
SIDE_JS = Path(__file__).resolve().parents[1] / 'ciel_runtime_support/claude_mods/ciel-work/hooks/side-intake.js'


def walkie(message, priority):
    return json.dumps({'data': {'conversation': 'c1', 'message_id': message, 'text': 'status echo',
                                'message_context': {'thread_task': {'priority': priority}}}})


def walkie_event(message, text):
    """A deliverable external event: the implicit Walkie reply route binds it."""
    return json.dumps({'type': 'com.ciel.walkie.support.message', 'data': {
        'conversation': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': message, 'event_type': 'message.created',
        'text': text, 'message_context': {'id': message, 'thread_task': {'priority': 2}}}})


class SideQueueStarvationTests(unittest.TestCase):
    def test_fresh_side_events_are_claimed_in_arrival_order_regardless_of_work_priority(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, IDENTITY)
            expected = []
            for n in range(5):
                with patch('ciel_runtime_support.side_intake_inbox.time.time', return_value=100 + n):
                    row = inbox.receive(walkie(str(100 + n), 1), f'echo:{n}', route={'source_kind': 'external_event'})
                expected.append(row['receipt_id'])
            with patch('ciel_runtime_support.side_intake_inbox.time.time', return_value=105):
                row = inbox.receive('gate text', 'gate-check:x', route={'source_kind': 'gate_check'})
            expected.append(row['receipt_id'])
            actual = [claim(root, IDENTITY, f'side-{n}', now=110)['receipt_id'] for n in range(len(expected))]
            self.assertEqual(expected, actual)

    def test_no_reply_is_recorded_and_nothing_is_posted(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, IDENTITY)
            store = session_work_plan_store(root, IDENTITY)
            key = inbox.receive(walkie('200', 3), 'echo:200', route={'source_kind': 'external_event', 'channel': 'external:default'})['receipt_id']
            leased = claim(root, IDENTITY, 'side-1')
            result = apply(store, key, {'action': 'answer', 'kind': 'status', 'summary': 'echo', 'reply': 'recorded only',
                                        'no_reply': True}, store.read()['version'])
            self.assertTrue(result['no_reply'])
            finish(root, IDENTITY, key, leased['generation'], result)
            config = {'work_side_intake': {'enabled': True, 'reply_connectors': [{
                'source': '*', 'receiver_id': 'default', 'server': 'walkie', 'tool': 'reply', 'arguments': {'message': '$reply'}}]}}
            sent = prepare(root, IDENTITY, key, config=config)
            self.assertEqual('not_applicable', sent['state'])
            self.assertNotIn('arguments', sent)

    def test_unaddressed_info_for_main_does_not_post_to_source(self):
        for mentioned in (False, True):
            with self.subTest(mentioned=mentioned), tempfile.TemporaryDirectory() as raw:
                root = Path(raw)
                inbox = SideIntakeInbox(root, IDENTITY)
                store = session_work_plan_store(root, IDENTITY)
                event = json.loads(walkie_event('210', 'status only'))
                event['data'].update(reply_to_message_id='209', sender_id='other-agent')
                event['data']['message_context']['mention_ids'] = ['main'] if mentioned else []
                key = inbox.receive(json.dumps(event), 'echo:210', route={'source_kind': 'external_event', 'channel': 'external:default'})['receipt_id']
                leased = claim(root, IDENTITY, 'side-1')
                result = apply(store, key, {'action': 'answer', 'kind': 'info', 'summary': 's',
                                           'reply': 'for main', 'ask_main': True}, store.read()['version'])
                self.assertTrue(result['ask_main'])
                finish(root, IDENTITY, key, leased['generation'], result)
                sent = prepare(root, IDENTITY, key, config={'work_side_intake': {'enabled': True}})
                if mentioned:
                    self.assertIn('arguments', sent)
                else:
                    self.assertEqual('not_applicable', sent['state'])
                    self.assertNotIn('arguments', sent)

    def test_no_reply_applies_only_when_nothing_reaches_anyone(self):
        asks = {'action': 'answer', 'kind': 'status', 'summary': 's', 'reply': 'r', 'no_reply': True, 'ask_main': True}
        validate(asks)
        self.assertNotIn('no_reply', asks)
        releasing = {'action': 'answer', 'kind': 'status', 'summary': 's', 'reply': 'r', 'no_reply': True,
                     'release_waits': [{'id': 'n1', 'waiting_on': 'approval'}]}
        validate(releasing)
        self.assertNotIn('no_reply', releasing)

    def test_a_forward_only_queue_decision_posts_nothing_to_the_thread(self):
        # Prody 154103, user decision 2026-11-20: a decision that only queues
        # or forwards the request leaves no message on another person's thread.
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, IDENTITY)
            store = session_work_plan_store(root, IDENTITY)
            config = {'work_side_intake': {'enabled': True, 'reply_connectors': []}}

            def settle(event_key, decision):
                key = inbox.receive(walkie_event(event_key, 'please handle this'), 'forward:' + event_key,
                                    route={'source_kind': 'external_event', 'channel': 'external:default'})['receipt_id']
                leased = claim(root, IDENTITY, 'side-1')
                result = apply(store, key, decision, store.read()['version'])
                finish(root, IDENTITY, key, leased['generation'], result)
                return result, prepare(root, IDENTITY, key, config=config)

            decision = {'action': 'create', 'kind': 'request', 'title': 'forwarded task',
                        'summary': 'forwarded to Work', 'reply': 'Queued for the owning session to handle.',
                        'refs': ['201'], 'no_reply': True}
            result, sent = settle('201', decision)
            self.assertTrue(result['no_reply'], result)
            self.assertEqual(['forwarded task'], [node['title'] for node in store.read()['nodes']])
            self.assertEqual('not_applicable', sent['state'], sent)
            self.assertNotIn('arguments', sent)
            # ask_main carries the result to main, so the source still gets its answer.
            asks, sent = settle('202', {**decision, 'title': 'asked task', 'ask_main': True})
            self.assertNotIn('no_reply', asks, asks)
            self.assertIn('arguments', sent, sent)
            # A complaint is rewritten to ask_main by validate, so it is never silent.
            complaint, sent = settle('203', {**decision, 'title': 'complained task', 'complaint': True})
            self.assertNotIn('no_reply', complaint, complaint)
            self.assertIn('arguments', sent, sent)

    def test_the_mod_keeps_ask_main_and_no_reply(self):
        source = SIDE_JS.read_text(encoding='utf-8')
        fields = source.split('const DECISION_FIELDS = new Set([', 1)[1].split('])', 1)[0]
        for name in ("'ask_main'", "'no_reply'", "'relay'"):
            self.assertIn(name, fields)



class ContextBeforeAckTests(unittest.TestCase):
    """An ACK needs the context first (user 2026-11-19: Andy and Celly acknowledged each other without end)."""

    ROUTE = {'source_kind': 'external_event', 'channel': 'external:default', 'receiver_id': 'default'}
    CONFIG = {'work_side_intake': {'enabled': True, 'reply_connectors': [{
        'preset': 'walkie', 'receiver_id': 'default', 'server': 'walkie', 'source': '*'}]}}

    def event(self, message, *, sender='agent-b', mentions=(), reply='100', requester='person-1'):
        return json.dumps({'data': {'event_type': 'message.created', 'conversation': 'c1', 'message_id': message,
                                    'sender': 'B', 'sender_id': sender, 'text': 'recorded as status',
                                    'reply_to_message_id': reply, 'thread_root_id': '90',
                                    'message_context': {'id': message, 'mention_ids': list(mentions),
                                                        'thread_task': {'status': 'complete', 'requester_id': requester,
                                                                        'priority': 3}}}}, ensure_ascii=False)

    def test_no_message_is_owed_a_receipt_ack(self):
        from ciel_runtime_support.side_intake_inbox import unaddressed_reply
        with tempfile.TemporaryDirectory() as raw:
            inbox = SideIntakeInbox(Path(raw), IDENTITY)
            cases = {'echo': self.event('200'), 'mention': self.event('201', mentions=('me',)),
                     'requester': self.event('202', sender='person-1'), 'root': self.event('203', reply=None)}
            owed = {name: inbox.ack_marker(inbox.receive(text, 'm:' + name, route=self.ROUTE)['receipt_id']).exists()
                    for name, text in cases.items()}
        # User 2026-11-19: one message per event, after it is read; no receipt ACK.
        self.assertEqual({'echo': False, 'mention': False, 'requester': False, 'root': False}, owed)
        self.assertTrue(unaddressed_reply(cases['echo']))
        self.assertFalse(unaddressed_reply('Ciel 게이트 재확인'))

    def flow(self, root, text, decision):
        from ciel_runtime_support.side_understanding_outbox import prepare as understanding, save_proposal
        inbox = SideIntakeInbox(root, IDENTITY)
        store = session_work_plan_store(root, IDENTITY)
        key = inbox.receive(text, 'm:' + text[:40], route=self.ROUTE)['receipt_id']
        leased = claim(root, IDENTITY, 'side-1')
        save_proposal(root, IDENTITY, key, leased['generation'],
                      {'understanding': 'B recorded my note as status and asks nothing.', 'decision': dict(decision),
                       'expected_version': store.read()['version']})
        said = understanding(root, IDENTITY, key, config=self.CONFIG)['state']
        result = apply(store, key, dict(decision), store.read()['version'])
        finish(root, IDENTITY, key, leased['generation'], result)
        return said, prepare(root, IDENTITY, key, config=self.CONFIG)['state']

    def test_a_status_answer_to_an_unaddressed_reply_posts_nothing(self):
        with tempfile.TemporaryDirectory() as raw:
            states = self.flow(Path(raw), self.event('300'),
                               {'action': 'answer', 'kind': 'status', 'summary': 'echo', 'reply': 'recorded'})
        self.assertEqual(('not_applicable', 'not_applicable'), states)

    def test_a_question_in_an_unaddressed_reply_is_still_answered(self):
        with tempfile.TemporaryDirectory() as raw:
            states = self.flow(Path(raw), self.event('301'),
                               {'action': 'answer', 'kind': 'info', 'summary': 'asked for the version', 'reply': '0.2.51'})
        # Not withheld: the host goes on to send it (no reply route exists in this fixture).
        self.assertNotEqual('not_applicable', states[1])

    def test_a_requesters_status_message_is_answered_as_before(self):
        with tempfile.TemporaryDirectory() as raw:
            states = self.flow(Path(raw), self.event('302', sender='person-1'),
                               {'action': 'answer', 'kind': 'status', 'summary': 'state asked', 'reply': 'it is running'})
        self.assertNotEqual('not_applicable', states[1])


if __name__ == '__main__':
    unittest.main()
