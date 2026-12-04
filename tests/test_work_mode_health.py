import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.work_mode_health import public_view


class ModeHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sid = 'claude:health-fixture'
        self.path = self.root / 'work-mode-health' / (hashlib.sha256(self.sid.encode()).hexdigest() + '.json')
        self.path.parent.mkdir()
        self.row = dict(schema=1, session_id=self.sid, launcher_pid=123,
                        process_nonce='a'*32, observed_at=100, stage='snapshot-ok', snapshot_version=7)

    def view(self, **changes):
        self.path.write_text(json.dumps({**self.row, **changes}))
        return public_view(self.root, self.sid, now=101, process_alive=lambda _: True,
                           attached=lambda *_: True)

    def test_missing_is_unknown(self):
        self.assertEqual('unknown', public_view(self.root, self.sid)['state'])

    def test_ctl_health_needs_no_board_or_http(self):
        from ciel_runtime_support.work_ctl import CtlError, WorkCtl
        ctl = WorkCtl(lambda: {}, lambda _: None, self.root)
        sid = ctl.require_session(self.sid, observation_only=True)
        self.assertEqual('unknown', ctl.view('mode-health', sid, None)['work_mode_health']['state'])
        self.assertEqual([self.path.parent], list(self.root.iterdir()))
        self.assertEqual([], list(self.path.parent.iterdir()))
        with self.assertRaises(CtlError):
            ctl.require_session(self.sid)
        with self.assertRaises(CtlError):
            ctl.require_session('../invalid', observation_only=True)

    def test_read_success_is_not_pane_success(self):
        row = self.view()
        self.assertEqual('unknown', row['state'])
        self.assertTrue(row['snapshot_available'])
        self.assertFalse(row['pane_observed'])
        self.assertEqual(7, row['snapshot_version'])

    def test_transport_and_snapshot_failures_are_visible(self):
        for stage in ('router-disconnected', 'router-timeout', 'snapshot-schema', 'snapshot-paged'):
            self.assertEqual('unavailable', self.view(stage=stage)['state'])

    def test_old_or_dead_observation_never_claims_available(self):
        self.assertEqual('unknown', self.view(observed_at=1)['state'])
        self.view()
        self.assertEqual('unknown', public_view(self.root, self.sid, now=101,
                                               process_alive=lambda _: False, attached=lambda *_: True)['state'])
        forged = public_view(self.root, self.sid, now=101, process_alive=lambda _: True,
                             attached=lambda *_: False)
        self.assertEqual(('unknown', 'unverified_process'), (forged['state'], forged['reason']))

    def test_disabled_loaded_and_pane(self):
        self.assertEqual('unknown', self.view(stage='loaded')['state'])
        self.assertEqual('disabled', self.view(stage='disabled')['state'])
        # A pane row alone has no snapshot fact, so it never claims available.
        self.assertEqual('unknown', self.view(stage='pane-opened')['state'])

    def test_snapshot_and_pane_history_are_separate(self):
        both = self.view(stage='pane-opened', snapshot_stage='snapshot-ok', snapshot_at=99,
                         pane_stage='pane-opened', pane_at=100, last_snapshot_success_at=99)
        self.assertEqual(('available', True, True), (both['state'], both['snapshot_available'], both['pane_observed']))
        later = self.view(stage='snapshot-ok', snapshot_stage='snapshot-ok', snapshot_at=100,
                          pane_stage='pane-unplaced', pane_at=99, last_failure_stage='pane-unplaced',
                          last_failure_at=99)
        self.assertEqual(('unavailable', True, False), (later['state'], later['snapshot_available'], later['pane_observed']))
        self.assertEqual('pane-unplaced', later['last_failure_stage'])
        failed = self.view(stage='router-timeout', snapshot_stage='router-timeout', snapshot_at=100,
                           pane_stage='pane-opened', pane_at=95, last_snapshot_success_at=95,
                           last_failure_stage='router-timeout', last_failure_at=100)
        self.assertEqual(('unavailable', False, True), (failed['state'], failed['snapshot_available'], failed['pane_observed']))
        self.assertEqual(95, failed['last_snapshot_success_at'])

    def test_old_pane_success_expires_independently(self):
        row = self.view(stage='snapshot-ok', snapshot_stage='snapshot-ok', snapshot_at=100,
                        pane_stage='pane-opened', pane_at=1)
        self.assertEqual(('unknown', True, False),
                         (row['state'], row['snapshot_available'], row['pane_observed']))

    def test_newer_attachment_under_launcher_invalidates_old_process(self):
        from unittest.mock import patch
        import ciel_runtime_support.work_mode_health as health
        rows = {'a'*32: dict(conversation=self.sid, launcher_pid=123, creation_identity='x',
                             attached_at=10, seen_at=10),
                'b'*32: dict(conversation=self.sid, launcher_pid=123, creation_identity='x',
                             attached_at=20, seen_at=20)}

        class Attached:
            @staticmethod
            def beside(_path):
                return Attached()

            def read(self):
                return {'attachments': rows}
        with patch('ciel_runtime_support.work_parallel_attachments.WorkParallelAttachments', Attached), \
                patch('ciel_runtime_support.work_parallel_attachments.liveness', lambda _row: 'live'):
            self.assertFalse(health._attached(self.sid, 123, 'a'*32, self.root))
            self.assertTrue(health._attached(self.sid, 123, 'b'*32, self.root))
            self.assertFalse(health._attached('claude:other', 123, 'b'*32, self.root))

    def test_offline_health_does_not_import_router_paths(self):
        import builtins
        from unittest.mock import patch
        original = builtins.__import__

        def importing(name, *args, **kwargs):
            if name.endswith('runtime_paths'):
                raise AssertionError('offline health attempted router selection')
            return original(name, *args, **kwargs)

        self.view(stage='router-timeout')
        with patch('builtins.__import__', side_effect=importing):
            result = public_view(self.root, self.sid, now=101, process_alive=lambda _: True)
        self.assertEqual('router-timeout', result['stage'])
        self.assertEqual('unverified_process', result['reason'])

    def test_malformed_is_unknown(self):
        for row in ({'stage': 'invented'}, {'observed_at': float('nan')}, {'session_id': 'claude:other'},
                    {'process_nonce': 'Z'*32}, {'snapshot_version': -1}, {'duration_ms': 1.5},
                    {'pane_stage': 'pane-invented'}, {'snapshot_at': 500}):
            result = self.view(**row)
            self.assertEqual(('unknown', 'observation_unreadable'), (result['state'], result['reason']))
