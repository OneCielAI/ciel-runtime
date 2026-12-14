"""Gate checker policy boundaries without any live runtime state."""
import unittest

from ciel_runtime_support.work_gate_policy import due, observe, waiting_items


class GatePolicyTests(unittest.TestCase):
    def board(self):
        return {'nodes': [{'id': 'w', 'status': 'todo', 'waiting_on': 'CI'},
                          {'id': 'b', 'status': 'blocked'},
                          {'id': 'x', 'status': 'done', 'waiting_on': 'old'}]}

    def observation(self, state=None, **kw):
        args = dict(now=0, activity_epoch='a', fork_epoch='f', main_idle=True, forks=[])
        args.update(kw)
        return observe(state or {}, self.board(), **args)

    def test_idle_boundary_and_same_interval_repeat(self):
        state = self.observation()
        state['instructions'] = {'epoch': 0, 'text': 'Look up current sources'}
        early = due(state, now=599, main_idle=True, forks=[])
        self.assertEqual(('not_idle_long_enough', 2), (early['state'], early['due_in']))
        self.assertEqual('ready', due(state, now=600, main_idle=True, forks=[])['state'])
        # User 2026-12-09: nothing released and no fork ran, so the same
        # instructions run again one interval after the last round.
        state['last_trigger_at'] = 600
        repeat = due(state, now=1199, main_idle=True, forks=[])
        self.assertEqual(('not_due', 2), (repeat['state'], repeat['due_in']))
        self.assertEqual('ready', due(state, now=1200, main_idle=True, forks=[])['state'])

    def test_unknown_or_live_forks_never_trigger(self):
        state = self.observation()
        for forks in (None, [{'status': 'future-status'}], [{'status': s} for s in ('pending', 'running', 'starting', 'resuming')]):
            self.assertNotEqual('ready', due(state, now=3600, main_idle=True, forks=forks)['state'])
        self.assertEqual('main_active', due(state, now=3600, main_idle=False, forks=[])['state'])

    def test_malformed_native_rows_are_unknown_not_exceptions(self):
        for forks in ([None], ['running'], [42], [{'status': []}]):
            with self.subTest(forks=forks):
                state = self.observation(now=700, forks=forks)
                self.assertIsNone(state['idle_since'])
                self.assertEqual('fork_state_unknown', due(state, now=1400, main_idle=True, forks=forks)['state'])

    def test_all_items_not_old_batch_limits(self):
        board = {'nodes': [{'id': str(n), 'status': 'blocked', 'note': 'x' * 1000} for n in range(600)]}
        self.assertEqual(600, len(waiting_items(board)))

    def test_instruction_request_reuse_and_reset(self):
        state = self.observation()
        self.assertEqual('instructions_required', due(state, now=600, main_idle=True, forks=[])['state'])
        state['instructions_requested'] = 0
        self.assertEqual('awaiting_instructions', due(state, now=600, main_idle=True, forks=[])['state'])
        state['instructions'] = {'epoch': 0, 'text': 'Investigate'}
        same = self.observation(state, now=1200)
        self.assertEqual('ready', due(same, now=1200, main_idle=True, forks=[])['state'])
        # Releases alone narrow the same scope: stored instructions and the
        # epoch stay valid instead of forcing main to reread and rewrite all.
        changed = observe(same, {'nodes': []}, now=1201, activity_epoch='a', fork_epoch='f', main_idle=True, forks=[])
        self.assertEqual({'epoch': 0, 'text': 'Investigate'}, changed['instructions'])
        self.assertEqual(0, changed.get('instruction_epoch', 0))
        self.assertEqual('no_waiting_items', due(changed, now=1300, main_idle=True, forks=[])['state'])
        # A new target still asks main for scope confirmation, keeping the
        # previous text as the supplement base and naming only the new ids.
        added = observe(changed, self.board(), now=1400, activity_epoch='a', fork_epoch='f',
                        main_idle=True, forks=[])
        self.assertNotIn('instructions', added)
        self.assertEqual(1, added['instruction_epoch'])
        self.assertEqual({'epoch': 0, 'text': 'Investigate'}, added['instructions_to_supplement'])
        self.assertEqual(['b', 'w'], added['instruction_added_ids'])
        forked = self.observation(state, now=1201, fork_epoch='f2')
        self.assertNotIn('instructions', forked)

    def test_poll_does_not_reset_age_and_note_does_not_reset_wait(self):
        state = self.observation()
        state['instructions'] = {'epoch': 0, 'text': 'Investigate'}
        board = self.board()
        board['nodes'][0]['note'] = 'Progress changed'
        same = observe(state, board, now=1799, activity_epoch='a', fork_epoch='f', main_idle=True, forks=[])
        self.assertEqual(0, same['inventory']['w']['since'])
        self.assertEqual(0, same.get('instruction_epoch', 0))

    def test_no_waiting_item_means_no_round_and_no_instruction_request(self):
        # User 2026-12-08: nothing waits or is blocked, so there is nothing to check.
        state = observe({}, {'nodes': [{'id': 'r', 'status': 'todo'}]}, now=0, activity_epoch='a',
                        fork_epoch='f', main_idle=True, forks=[])
        self.assertEqual('no_waiting_items', due(state, now=3600, main_idle=True, forks=[])['state'])

    def test_a_long_wait_alone_is_no_trigger(self):
        # User 2026-12-09: the 30-minute aged-wait trigger is removed.
        state = self.observation()
        state['instructions'] = {'epoch': 0, 'text': 'Investigate'}
        state['last_trigger_at'] = 5000
        self.assertEqual('not_due', due(state, now=5000 + 599, main_idle=True, forks=[])['state'])
        self.assertNotIn('reasons', due(state, now=5600, main_idle=True, forks=[]))

    def test_activity_and_fork_changes_restart_idle_window(self):
        state = self.observation()
        changed = self.observation(state, now=590, activity_epoch='b')
        self.assertEqual(590, changed['idle_since'])
        active = self.observation(changed, now=600, forks=[{'status': 'resuming'}])
        self.assertIsNone(active['idle_since'])
        stopped = self.observation(active, now=700)
        self.assertEqual(700, stopped['idle_since'])

    def test_release_and_reenter_between_polls_is_detected_by_transition_stamp(self):
        board = {'nodes': [{'id': 'w', 'status': 'blocked', 'wait_condition_since': 10}]}
        args = dict(activity_epoch='a', fork_epoch='f', main_idle=True, forks=[])
        state = observe({}, board, now=100, **args)
        state['instructions'] = {'epoch': 0, 'text': 'Investigate'}
        board['nodes'][0]['wait_condition_since'] = 150
        changed = observe(state, board, now=200, **args)
        self.assertNotIn('instructions', changed)
        self.assertEqual(150, changed['inventory']['w']['since'])

    def test_native_fork_activation_resets_even_if_host_epoch_unchanged(self):
        state = self.observation()
        state['instructions'] = {'epoch': 0, 'text': 'Investigate'}
        active = self.observation(state, now=700, forks=[{'status': 'starting'}])
        self.assertNotIn('instructions', active)
        self.assertEqual(1, active['instruction_epoch'])
        again = self.observation(active, now=701, forks=[{'status': 'starting'}])
        self.assertEqual(1, again['instruction_epoch'])

    def test_disabled_and_inflight(self):
        state = self.observation()
        self.assertEqual('disabled', due(state, now=600, enabled=False, main_idle=True, forks=[])['state'])
        state['active_round'] = 'r'
        self.assertEqual('in_flight', due(state, now=600, main_idle=True, forks=[])['state'])
