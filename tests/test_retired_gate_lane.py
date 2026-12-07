"""Legacy automatic gate receipts left in flight by a pre-unified router never claim."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import side_intake_mcp
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_plan_store import session_work_plan_store
from ciel_runtime_support.work_gate_check import request_report

SECRET = 'retired-lane-secret-' * 3
IDENTITY = 'claude:retired-lane-test'
HOST = {'token': SECRET, 'capability_ready': True}


class RetiredGateLaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = session_work_plan_store(self.root, IDENTITY)
        nodes = [
            {'id': 'root', 'parent_id': None, 'title': 'Goal', 'status': 'in_progress',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '',
             'refs': [], 'urgent': False, 'created_at': 1.0, 'updated_at': 1.0,
             'phase': 'executing', 'priority': 'P1'},
            {'id': 'n1', 'parent_id': 'root', 'title': 'Waiting item', 'status': 'pending',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': 'CI pass', 'ref': '',
             'refs': [], 'urgent': False, 'created_at': 2.0, 'updated_at': 2.0},
        ]
        self.store.transaction(lambda d: d.update(phase='executing', active_root='root', nodes=nodes))
        self.config = {'work_mode': True, 'work_side_intake': {'enabled': True},
                       'work_gate_check': {'minutes': 10},
                       'work_parallel_host': {'token': SECRET, 'capability_ready': True}}
        self.inbox = SideIntakeInbox(self.root, IDENTITY)

    def _claim(self):
        return side_intake_mcp.run('work_side_claim', {'owner': 'checker', '_host': HOST},
                                   self.config, self.root, IDENTITY, self.store)

    def test_automatic_legacy_gate_receipt_is_not_claimed(self):
        legacy = self.inbox.receive('legacy automatic gate round', 'gate-check:cafe:1:1',
                                    route={'source_kind': 'gate_check'})
        self.assertIsNone(self._claim().get('claim'))
        self.assertIsNone(self.inbox._load(legacy['receipt_id']).get('processing'))

    def test_operator_requested_gate_report_still_claims(self):
        doc = self.store.read()
        cfg = dict(self.config, work_parallel={'enabled': True})
        queued = request_report(IDENTITY, doc, cfg, {'prompt': 'check it once'}, receive=self.inbox.receive)
        self.assertTrue(queued['queued'], queued)
        claim = self._claim().get('claim')
        self.assertIsNotNone(claim)
        self.assertEqual(queued['receipt_id'], claim['receipt_id'])


if __name__ == '__main__':
    unittest.main()
