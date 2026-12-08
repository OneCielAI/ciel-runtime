"""Whole Work/Side cutover: refuses with live routers, then imports every store atomically."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_coordination_failed_cutover_rolls_back_rows_before_retry(self):
        from ciel_runtime_support import work_sqlite_store as storage
        from ciel_runtime_support.work_parallel import WorkParallelStore, WorkParallelStateUnavailable
        from ciel_runtime_support.work_parallel_receipts import coordination_store
        coord = coordination_store(WorkParallelStore(self.config / 'work-parallel.json'))
        first, _ = coord.reconcile_roots('claude:mig', [
            {'root_id': 'r1', 'phase': 'executing', 'scope_digest': 'a' * 64}], expected_version=0)
        first, _ = coord.record_assignment('claude:mig', 'l1', {
            'item_id': 'i1', 'root_id': 'r1', 'priority': 'P2', 'role': 'worker',
            'generation': 1, 'approval_generation': 1, 'assigned_todos': ['i1'],
            'fingerprint': 'b' * 64, 'workspace': None, 'created_at': 10},
            expected_version=first['version'])
        first, _ = coord.persist_receipt('l1', 'completion', {
            'summary': 'complete', 'coverage': [{'item_id': 'i1', 'verified': True}],
            'verification': 'isolated evidence'}, expected_version=first['version'])
        source = coord.path.read_bytes()
        db_path = self.config / 'work-parallel.db'
        with patch.object(storage, '_set_authority', side_effect=WorkParallelStateUnavailable('injected cutover failure')):
            with self.assertRaisesRegex(WorkParallelStateUnavailable, 'injected cutover failure'):
                coord.migrate_storage(writers_quiesced=True)
        self.assertEqual(source, coord.path.read_bytes())
        self.assertFalse(storage.is_sqlite_authoritative(db_path, 'coordination'))
        self.assertFalse(storage.has_document(db_path, 'coordination', ''))
        self.assertEqual([], storage.list_records(db_path, 'coordination'))
        self.assertEqual([], storage.list_records(db_path, 'coordination_receipts'))
        self.assertEqual([], storage.list_records(db_path, 'coordination_details'))
        after, _ = coord.reconcile_roots('claude:mig', [
            {'root_id': 'r1', 'phase': 'planning', 'scope_digest': 'a' * 64}],
            expected_version=first['version'])
        migrated = coord.migrate_storage(writers_quiesced=True)
        self.assertEqual('migrated', migrated['status'])
        self.assertEqual(after, coord.read())
        with storage.transaction(db_path) as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM work_import_audit WHERE store_name='coordination'").fetchone()[0])
        self.assertTrue(storage.integrity_check(db_path)['ok'])

    def test_coordination_source_change_rolls_back_rows_before_retry(self):
        from ciel_runtime_support import work_sqlite_store as storage
        from ciel_runtime_support.work_parallel import WorkParallelStore, WorkParallelConflict
        from ciel_runtime_support.work_parallel_receipts import coordination_store
        coord = coordination_store(WorkParallelStore(self.config / 'work-parallel.json'))
        coord.reconcile_roots('claude:mig', [
            {'root_id': 'r1', 'phase': 'planning', 'scope_digest': 'a' * 64}], expected_version=0)
        original_read = coord._read

        def changing_reader():
            value = original_read()
            changed = json.loads(json.dumps(value))
            changed['version'] += 1
            changed['root_generations']['claude:mig\0r1']['phase'] = 'executing'
            coord.path.write_text(json.dumps(changed), encoding='utf8')
            return value

        with patch.object(coord, '_read', side_effect=changing_reader):
            with self.assertRaisesRegex(WorkParallelConflict, 'changed during migration'):
                coord.migrate_storage(writers_quiesced=True)
        db_path = self.config / 'work-parallel.db'
        self.assertFalse(storage.has_document(db_path, 'coordination', ''))
        self.assertFalse(storage.is_sqlite_authoritative(db_path, 'coordination'))
        expected = json.loads(coord.path.read_text(encoding='utf8'))
        self.assertEqual('migrated', coord.migrate_storage(writers_quiesced=True)['status'])
        self.assertEqual(expected, coord.read())

    def test_coordination_preexisting_divergence_is_not_overwritten(self):
        from ciel_runtime_support import work_sqlite_store as storage
        from ciel_runtime_support.work_parallel import WorkParallelStore, WorkParallelConflict
        from ciel_runtime_support.work_parallel_receipts import coordination_store
        coord = coordination_store(WorkParallelStore(self.config / 'work-parallel.json'))
        old, _ = coord.reconcile_roots('claude:mig', [
            {'root_id': 'r1', 'phase': 'planning', 'scope_digest': 'a' * 64}], expected_version=0)
        # Simulate the split-commit state left by an older version.
        coord._save_sqlite({'runs': {}, 'receipts': {}, 'details': {}}, old)
        newer, _ = coord.reconcile_roots('claude:mig', [
            {'root_id': 'r1', 'phase': 'executing', 'scope_digest': 'a' * 64}],
            expected_version=old['version'])
        source = coord.path.read_bytes()
        with self.assertRaisesRegex(WorkParallelConflict, 'both retained'):
            coord.migrate_storage(writers_quiesced=True)
        self.assertEqual(source, coord.path.read_bytes())
        self.assertEqual(old, coord._read_sqlite())
        self.assertEqual(newer, coord.read())
        self.assertFalse(storage.is_sqlite_authoritative(self.config / 'work-parallel.db', 'coordination'))

    def test_failed_sidecar_does_not_block_independent_stores_and_retry_recovers(self):
        from ciel_runtime_support.work_parallel import WorkParallelStore
        from ciel_runtime_support.work_parallel_finalization import finalization_store
        identity = 'claude:mig'
        inbox = SideIntakeInbox(self.state, identity)
        receipt = inbox.receive('hello', 'e1')
        final = finalization_store(WorkParallelStore(self.config / 'work-parallel.json'))
        valid_source = json.dumps(final._read()).encode('utf8')
        corrupt_source = b'{invalid source retained'
        final.path.write_bytes(corrupt_source)
        result = migrate_all(self.state, self.config, current_pid=1, process_identity=_absent, dry_run=False)
        self.assertEqual('partial', result['status'])
        failed = [row for row in result['steps'] if row['status'] == 'failed']
        self.assertEqual(['finalization'], [row['store'] for row in failed])
        self.assertEqual('source_preserved_retry', failed[0]['recovery'])
        self.assertNotIn('invalid source', json.dumps(result))
        self.assertEqual(corrupt_source, final.path.read_bytes())
        self.assertTrue(inbox._sqlite_enabled())
        self.assertEqual(receipt['receipt_id'], inbox.pending()[0]['receipt_id'])
        self.assertIn('work_lineage', [row['store'] for row in result['steps']])
        final.path.write_bytes(valid_source)
        retry = migrate_all(self.state, self.config, current_pid=1, process_identity=_absent, dry_run=False)
        self.assertEqual('completed', retry['status'])
        self.assertFalse([row for row in retry['steps'] if row['status'] == 'failed'])
        self.assertTrue(final._sqlite_enabled())
        self.assertEqual(valid_source, final.path.read_bytes())
        self.assertEqual(receipt['receipt_id'], inbox.pending()[0]['receipt_id'])

    def test_failed_mailbox_does_not_block_next_mailbox_and_retains_receipts(self):
        bad = SideIntakeInbox(self.state, 'claude:bad')
        good = SideIntakeInbox(self.state, 'claude:good')
        bad_receipt = bad.receive('bad mailbox receipt retained', 'bad-event')
        good_receipt = good.receive('good mailbox receipt migrates', 'good-event')
        source = bad.directory / 'decision-cursor.json'
        broken = b'{broken auxiliary cursor'
        source.write_bytes(broken)
        from ciel_runtime_support.work_storage_application import WorkStorageApplication
        app = WorkStorageApplication(self.state, self.config)
        result = app.execute('migration-apply', confirmed=True)['results']
        self.assertEqual('partial', result['status'])
        self.assertEqual(['side_inbox:claude:bad'], [
            row['store'] for row in result['steps'] if row['status'] == 'failed'])
        self.assertFalse(bad._sqlite_enabled())
        self.assertTrue(good._sqlite_enabled())
        self.assertEqual(broken, source.read_bytes())
        self.assertEqual(bad_receipt['receipt_id'], bad.pending()[0]['receipt_id'])
        self.assertEqual(good_receipt['receipt_id'], good.pending()[0]['receipt_id'])
        source.write_text('{}', encoding='utf8')
        retry = app.execute('migration-apply', confirmed=True)['results']
        self.assertEqual('completed', retry['status'])
        self.assertTrue(bad._sqlite_enabled())
        self.assertEqual(bad_receipt['receipt_id'], bad.pending()[0]['receipt_id'])
        self.assertEqual(good_receipt['receipt_id'], good.pending()[0]['receipt_id'])

    def test_history_maintenance_ignores_only_migrated_stale_legacy(self):
        from ciel_runtime_support import work_sqlite_store as storage
        from ciel_runtime_support.work_parallel import WorkParallelStore
        from ciel_runtime_support.work_parallel_failures import WorkParallelFailureLog
        from ciel_runtime_support.work_storage_maintenance import run
        failures = WorkParallelFailureLog.beside(WorkParallelStore(self.config / 'work-parallel.json').path)
        failures.record('claude:protected-root', 'owner_live', dedup_key='k1')
        failures.migrate_storage(writers_quiesced=True)
        corrupt_source = b'{stale corrupt legacy'
        failures.path.write_bytes(corrupt_source)
        db_path = self.config / 'work-parallel.db'
        for key in ('claude:protected-root', 'unreferenced-root'):
            storage.archive_record(db_path, 'example', '', key, {'old': True})
        with storage.transaction(db_path, write=True) as db:
            db.execute('UPDATE work_archives SET archived_at=1')
        preview = run(self.state, self.config, dry_run=True, now=100_000_000)
        self.assertEqual(1, preview['archives']['device']['work_archives'])
        self.assertEqual(2, len(storage.list_archives(db_path)))
        applied = run(self.state, self.config, dry_run=False, now=100_000_000)
        self.assertEqual(1, applied['archives']['device']['work_archives'])
        self.assertEqual(['claude:protected-root'], [row['record_key'] for row in storage.list_archives(db_path)])
        self.assertEqual(corrupt_source, failures.path.read_bytes())
        self.assertTrue(storage.integrity_check(db_path)['ok'])

    def test_history_maintenance_still_blocks_unmigrated_or_unknown_corrupt_source(self):
        from ciel_runtime_support import work_sqlite_store as storage
        from ciel_runtime_support.work_parallel import WorkParallelStateUnavailable
        from ciel_runtime_support.work_storage_maintenance import run
        db_path = self.config / 'work-parallel.db'
        storage.archive_record(db_path, 'example', '', 'keep', {'old': True})
        with storage.transaction(db_path, write=True) as db:
            db.execute('UPDATE work_archives SET archived_at=1')
        for name in ('work-parallel-coordination.json', 'work-parallel-unknown.json'):
            with self.subTest(name=name):
                path = self.config / name
                path.write_bytes(b'{corrupt authority')
                try:
                    with self.assertRaisesRegex(WorkParallelStateUnavailable, 'source unreadable'):
                        run(self.state, self.config, dry_run=False, now=100_000_000)
                    self.assertEqual(['keep'], [row['record_key'] for row in storage.list_archives(db_path)])
                    self.assertEqual(b'{corrupt authority', path.read_bytes())
                finally:
                    path.unlink()


if __name__ == '__main__':
    unittest.main()
