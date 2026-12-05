"""Whole Work/Side cutover: refuses with live routers, then imports every store atomically."""
import json
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_plan_store import WorkPlanStore
from ciel_runtime_support.work_storage_migration import migrate_all


def _absent(_pid):
    return ''


def _alive(_pid):
    return 'alive'


class WorkStorageMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'ws'
        self.config = self.root / 'cfg'
        self.state.mkdir()
        self.config.mkdir()

    def _router(self, pid):
        folder = self.config / 'router-instances' / ('r' + str(pid))
        folder.mkdir(parents=True)
        (folder / 'router.pid').write_text(str(pid), encoding='utf8')

    def test_live_router_blocks_and_changes_nothing(self):
        SideIntakeInbox(self.state, 'claude:mig').receive('hello', 'e1')
        self._router(4242)
        preview = migrate_all(self.state, self.config, current_pid=1, process_identity=_alive, dry_run=True)
        self.assertEqual(1, len(preview['blocked_by_live_routers']))
        with self.assertRaisesRegex(ValueError, 'migration_blocked'):
            migrate_all(self.state, self.config, current_pid=1, process_identity=_alive, dry_run=False)
        self.assertFalse((self.state / 'work-state.db').exists())
        self.assertFalse(SideIntakeInbox(self.state, 'claude:mig')._sqlite_enabled())

    def test_current_router_and_dead_routers_do_not_block_full_cutover(self):
        identity = 'claude:mig'
        inbox = SideIntakeInbox(self.state, identity)
        receipt = inbox.receive('hello', 'e1')
        import hashlib
        board_path = self.state / 'work-sessions' / hashlib.sha256(identity.encode()).hexdigest() / 'work-plan.json'
        board = WorkPlanStore(board_path)
        from ciel_runtime_support import work_plan_tree as tree
        board.transaction(lambda doc: tree.add_node(doc, None, 'migrated goal'))
        from ciel_runtime_support.work_parallel import WorkParallelStore
        from ciel_runtime_support.work_parallel_failures import WorkParallelFailureLog
        from ciel_runtime_support.work_parallel_receipts import coordination_store
        ledger = WorkParallelStore(self.config / 'work-parallel.json')
        failures = WorkParallelFailureLog.beside(ledger.path)
        failures.record(identity, 'owner_live', dedup_key='k1')
        coord = coordination_store(ledger)
        c_state, _ = coord.reconcile_roots(identity, [{'root_id': 'r1', 'phase': 'planning',
                                                       'scope_digest': 'a' * 64}], expected_version=0)
        self._router(1)
        self._router(999)
        result = migrate_all(self.state, self.config, current_pid=1, process_identity=_absent, dry_run=False)
        names = [row['store'] for row in result['steps']]
        self.assertIn('side_inbox:' + identity, names)
        self.assertIn('ledger', names)
        self.assertTrue(any(name.startswith('board:') for name in names))
        self.assertTrue(inbox._sqlite_enabled())
        self.assertEqual(receipt['receipt_id'], inbox.pending()[0]['receipt_id'])
        self.assertEqual(['migrated goal'], [node['title'] for node in WorkPlanStore(board_path).read_snapshot()['nodes']])
        again = migrate_all(self.state, self.config, current_pid=1, process_identity=_absent, dry_run=False)
        side = next(row for row in again['steps'] if row['store'] == 'side_inbox:' + identity)
        self.assertEqual('already', side['status'])
        # Post-cutover mutations in SQLite must not make a later migration-apply
        # conflict with the preserved legacy JSON files.
        WorkPlanStore(board_path).transaction(lambda doc: tree.add_node(doc, None, 'post-cutover goal'))
        failures.record(identity, 'owner_unknown', dedup_key='k2')
        c_after, _ = coord.reconcile_roots(identity, [{'root_id': 'r1', 'phase': 'executing',
                                                       'scope_digest': 'a' * 64}],
                                           expected_version=c_state['version'])
        inbox.receive('after cutover', 'e2')
        after_mutation = migrate_all(self.state, self.config, current_pid=1, process_identity=_absent, dry_run=False)
        board_step = next(row for row in after_mutation['steps'] if row['store'].startswith('board:'))
        failure_step = next(row for row in after_mutation['steps'] if row['store'] == 'failures')
        coord_step = next(row for row in after_mutation['steps'] if row['store'] == 'coordination')
        self.assertEqual('already', board_step['status'])
        self.assertEqual('already', failure_step['status'])
        self.assertEqual('already', coord_step['status'])
        self.assertEqual(c_after['version'], coord.read()['version'])
        self.assertEqual({'owner_live', 'owner_unknown'}, {row['code'] for row in failures.read()['events']})
        self.assertEqual(['migrated goal', 'post-cutover goal'],
                         [node['title'] for node in WorkPlanStore(board_path).read_snapshot()['nodes']])
        self.assertTrue(json.loads(next(inbox._event_path('pending', receipt['receipt_id']).parent.glob('*.json'))
                                   .read_text(encoding='utf8'))['text'] == 'hello')


if __name__ == '__main__':
    unittest.main()
