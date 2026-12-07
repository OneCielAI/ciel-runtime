import unittest

from ciel_runtime_support.work_wait_clock import stamp_transitions


class WaitClockTests(unittest.TestCase):
    def test_transition_note_and_release(self):
        before = {'nodes': [{'id': 'a', 'status': 'pending', 'waiting_on': ''}]}
        after = {'nodes': [{'id': 'a', 'status': 'blocked', 'waiting_on': ''}]}
        stamp_transitions(before, after, now=100)
        self.assertEqual(100, after['nodes'][0]['wait_condition_since'])
        changed = {'nodes': [{**after['nodes'][0], 'progress': 'a note'}]}
        stamp_transitions(after, changed, now=200)
        self.assertEqual(100, changed['nodes'][0]['wait_condition_since'])
        released = {'nodes': [{**changed['nodes'][0], 'status': 'pending'}]}
        stamp_transitions(changed, released, now=300)
        self.assertNotIn('wait_condition_since', released['nodes'][0])

    def test_old_wait_does_not_fabricate_historical_age(self):
        before = {'nodes': [{'id': 'a', 'status': 'blocked', 'updated_at': 10}]}
        after = {'nodes': [{**before['nodes'][0], 'progress': 'new'}]}
        stamp_transitions(before, after, now=100)
        self.assertNotIn('wait_condition_since', after['nodes'][0])

    def test_new_and_changed_waits(self):
        after = {'nodes': [{'id': 'a', 'status': 'pending', 'waiting_on': 'CI'}]}
        stamp_transitions({'nodes': []}, after, now=10)
        self.assertEqual(10, after['nodes'][0]['wait_condition_since'])
        changed = {'nodes': [{**after['nodes'][0], 'waiting_on': 'review'}]}
        stamp_transitions(after, changed, now=20)
        self.assertEqual(20, changed['nodes'][0]['wait_condition_since'])
