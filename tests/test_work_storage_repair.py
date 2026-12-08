"""Isolated storage blocker reproductions; no live config or automatic reset."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_sqlite_store as storage
from ciel_runtime_support.work_guard_diagnostics import diagnose_exception
from ciel_runtime_support.work_plan_store import WorkPlanStore
from ciel_runtime_support.work_plan_tree import WorkStateUnavailable, empty_document
from ciel_runtime_support.work_storage_application import WorkStorageApplication


class StorageRepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_invalid_sqlite_board_is_typed_unavailable_and_preserved(self):
        store = WorkPlanStore(self.root / 'work-plan.json')
        store.path.write_text(json.dumps(empty_document()), encoding='utf-8')
        store.migrate_storage(writers_quiesced=True)
        db, scope = store._sqlite_location()
        with storage.transaction(db, write=True) as connection:
            connection.execute("UPDATE work_documents SET body=? WHERE store_name='boards' AND scope_key=?",
                               (json.dumps({'schema': 1, 'version': 3, 'nodes': {}, '_sqlite_node_order': [],
                                            'phase': 'SECRET-invalid'}), scope))
        original = db.read_bytes()
        with self.assertRaises(WorkStateUnavailable):
            store.read_snapshot()
        self.assertEqual(original, db.read_bytes())

    def test_invalid_sqlite_board_node_is_typed_unavailable_and_preserved(self):
        from ciel_runtime_support.work_plan_tree import add_node
        store = WorkPlanStore(self.root / 'node-plan.json')
        document = empty_document()
        add_node(document, None, 'fixture goal')
        store.path.write_text(json.dumps(document), encoding='utf-8')
        store.migrate_storage(writers_quiesced=True)
        db, scope = store._sqlite_location()
        with storage.transaction(db, write=True) as connection:
            connection.execute("UPDATE work_records SET body=? WHERE store_name='boards' AND scope_key=?",
                               (json.dumps({'id': document['nodes'][0]['id'], 'status': 'SECRET-invalid'}), scope))
        with self.assertRaises(WorkStateUnavailable):
            store.read_snapshot()
        self.assertTrue(storage.integrity_check(db)['ok'])
        with storage.transaction(db) as connection:
            body = connection.execute("SELECT body FROM work_records WHERE store_name='boards' AND scope_key=?", (scope,)).fetchone()[0]
        self.assertIn('SECRET-invalid', body)

    def test_sqlite_board_busy_conflict_is_not_reclassified_as_corruption(self):
        from ciel_runtime_support.work_parallel_primitives import WorkParallelConflict
        store = WorkPlanStore(self.root / 'busy-plan.json')
        with patch('ciel_runtime_support.work_sqlite_store.load_keyed_store',
                   side_effect=WorkParallelConflict('Work ledger busy; reread and retry')):
            with self.assertRaises(WorkParallelConflict):
                store._read_sqlite()

    def test_invalid_sqlite_board_row_json_is_typed_unavailable(self):
        store = WorkPlanStore(self.root / 'work-plan.json')
        store.path.write_text(json.dumps(empty_document()), encoding='utf-8')
        store.migrate_storage(writers_quiesced=True)
        db, scope = store._sqlite_location()
        with storage.transaction(db, write=True) as connection:
            connection.execute("UPDATE work_documents SET body=? WHERE store_name='boards' AND scope_key=?",
                               ('{private SECRET', scope))
        with self.assertRaises(WorkStateUnavailable):
            store.read_snapshot()

    def test_wait_unavailable_projection_keeps_inspection_actions_across_surfaces(self):
        from ciel_runtime_support.work_parallel_projection import _wait_boost_status
        from ciel_runtime_support.work_parallel_wait_boost import WaitBoostStateUnavailable
        from ciel_runtime_support import work_wait_surfaces as surfaces
        class Store:
            path = self.root / 'work-parallel.json'
        with patch('ciel_runtime_support.work_parallel_wait_boost.WaitBoostStore.read',
                   side_effect=WaitBoostStateUnavailable('private SECRET')):
            projected = _wait_boost_status(Store(), 'claude:fixture')
        for surface in (surfaces.menu_projection, surfaces.web_projection,
                        surfaces.rest_projection, surfaces.ctl_projection):
            view = surface(projected)
            self.assertTrue(view['unavailable'])
            self.assertEqual('unavailable', view['reason'])
            self.assertFalse(view['ordinary_allowed'])
            self.assertNotIn('SECRET', str(view))
            for action in view['recovery_tools']:
                WorkStorageApplication(self.root / 'state', self.root / 'config').execute(**action['args'])

    def test_unavailable_cause_is_bounded_and_actions_execute(self):
        try:
            raise sqlite3.DatabaseError('private SECRET database body')
        except sqlite3.DatabaseError as cause:
            error = WorkStateUnavailable('private SECRET')
            error.__cause__ = cause
        diagnostic = diagnose_exception(error, state_dir=self.root, unavailable=True)
        self.assertEqual('sqlite_unreadable', diagnostic.observed['cause'])
        self.assertNotIn('SECRET', str(diagnostic.to_dict()))
        for action in diagnostic.recovery_tools:
            result = WorkStorageApplication(self.root / 'state', self.root / 'config').execute(**action['args'])
            self.assertIn('results', result)

    def test_wait_surface_never_forwards_untrusted_diagnostics(self):
        from ciel_runtime_support.work_wait_surfaces import project_wait_status
        view = project_wait_status({'unavailable': True, 'cause': 'SECRET',
                                    'diagnostic': {'private': 'SECRET'},
                                    'recovery_tools': [{'tool': 'SECRET'}]})
        self.assertNotIn('SECRET', str(view))
        self.assertTrue(view['unavailable'])
        self.assertFalse(view['ordinary_allowed'])

    def test_assignment_key_recovery_guidance_has_offline_restore(self):
        error = ValueError('P0 assignment key recovery required; spawn blocked (missing)')
        diagnostic = diagnose_exception(error)
        self.assertEqual('work_guard_assignment_key', diagnostic.code)
        self.assertIn('ciel-runtime backup restore', '\n'.join(diagnostic.recovery_steps))
        self.assertIn('--dry-run', '\n'.join(diagnostic.recovery_steps))
        self.assertNotIn('SECRET', str(diagnostic.to_dict()))

    def test_missing_assignment_key_restored_exactly_unblocks_both_dependencies(self):
        from ciel_runtime_support.work_assignment_key_coordinator import AssignmentKeyCoordinator
        from ciel_runtime_support.session_backup_ops import _p0_key_write
        class Reader:
            def __init__(self, path): self.lock_target = path
            def has_dependency_locked(self): return True
        coordinator = AssignmentKeyCoordinator(
            self.root / 'work-parallel.json',
            p0_reader=Reader(self.root / 'work-parallel-p0.json'),
            wait_reader=Reader(self.root / 'work-parallel-wait-boost-v1.json'))
        before = coordinator.acquire_for_dependency()
        self.assertEqual(('recovery_required', 'missing'), (before.state, before.reason))
        self.assertTrue(before.dependencies.p0 and before.dependencies.wait)
        fixture_bytes = b'a' * 64
        _p0_key_write(coordinator.key_store.path, fixture_bytes)
        after = coordinator.acquire_for_dependency()
        self.assertEqual('ready', after.state)
        self.assertEqual(bytes.fromhex(fixture_bytes.decode()), after.key)
        self.assertEqual('ready', coordinator.status().state)
        self.assertNotIn(fixture_bytes.decode(), str(coordinator.status().public()))
        with self.assertRaises(ValueError):
            _p0_key_write(coordinator.key_store.path, b'b' * 64)
        self.assertEqual(fixture_bytes, coordinator.key_store.path.read_bytes())

    def test_missing_key_recovers_through_actual_backup_cli(self):
        from test_session_backup import Fixture, KEY, P0_KEY_BYTES, plenty_of_space
        from ciel_runtime_support.session_backup_cli import run_backup_command
        from ciel_runtime_support.session_backup_ops import create_snapshot
        from ciel_runtime_support.session_backup_collect import CollectOptions
        from ciel_runtime_support.session_backup_store import LocalTarget
        from ciel_runtime_support.work_assignment_key_coordinator import AssignmentKeyCoordinator
        fixture = Fixture(self.root / 'backup-fixture')
        plenty_of_space(self)
        target = LocalTarget(fixture.backups, 'local')
        snapshot = create_snapshot(fixture.roots(), [target], CollectOptions(), key=KEY,
                                   versions={'ciel_runtime': 'test'}, host='fixture', user='fixture').manifest
        path = fixture.roots().ciel_ws / 'work-p0-assignment.key'
        path.unlink()
        key_file = fixture.base / 'backup.key'
        key_file.write_bytes(KEY)
        output = []
        context = fixture.context(output)
        base = ['restore', snapshot['id'], '--target', str(fixture.backups), '--key-file', str(key_file)]
        self.assertEqual(0, run_backup_command(['verify', snapshot['id'], '--target', str(fixture.backups)], context))
        self.assertEqual(0, run_backup_command(base + ['--dry-run'], context))
        self.assertFalse(path.exists())
        self.assertEqual(0, run_backup_command(base, context))
        self.assertEqual(P0_KEY_BYTES, path.read_bytes())
        class Reader:
            def __init__(self, name): self.lock_target = path.with_name(name)
            def has_dependency_locked(self): return True
        coordinator = AssignmentKeyCoordinator(path.with_name('work-parallel.json'),
            p0_reader=Reader('work-parallel-p0.json'),
            wait_reader=Reader('work-parallel-wait-boost-v1.json'))
        self.assertEqual('ready', coordinator.acquire_for_dependency().state)
        self.assertIn('safety_snapshot', '\n'.join(output))

    def test_corrupt_shared_db_fails_closed_without_overwrite(self):
        db = self.root / 'work-state.db'
        original = b'not sqlite; original evidence'
        db.write_bytes(original)
        from ciel_runtime_support.work_parallel_primitives import WorkParallelStateUnavailable
        with self.assertRaises(WorkParallelStateUnavailable):
            storage.is_sqlite_authoritative(db, 'board:fixture')
        self.assertEqual(original, db.read_bytes())

    def test_corrupt_operator_intent_blocks_read_and_preserves_bytes(self):
        from ciel_runtime_support.work_operator_intents import WorkOperatorIntents, _empty
        intents = WorkOperatorIntents(self.root / 'work-operator-intents-v1.json')
        doc = _empty()
        doc['intents']['operation-1'] = {'state': 'prepared', 'private': 'SECRET'}
        original = json.dumps(doc).encode()
        intents.path.write_bytes(original)
        with self.assertRaises(WorkStateUnavailable):
            intents.view({})
        self.assertEqual(original, intents.path.read_bytes())

    def test_invalid_lineage_and_two_saved_boards_block_without_changes(self):
        from ciel_runtime_support import work_session_lineage as lineage
        root = self.root
        identity, parent = 'claude:fixture', 'claude:parent'
        path = lineage._path(root, identity)
        path.parent.mkdir(parents=True)
        marker = path.with_name('work-lineage.json')
        original = b'{invalid SECRET'
        marker.write_bytes(original)
        with self.assertRaises(ValueError):
            lineage._canonical(root, identity)
        self.assertEqual(original, marker.read_bytes())
        marker.unlink()
        source = lineage._path(root, parent)
        source.parent.mkdir(parents=True)
        doc = empty_document()
        doc['version'] = 1
        for target in (path, source):
            target.write_text(json.dumps(doc), encoding='utf-8')
        before = (path.read_bytes(), source.read_bytes())
        with patch.object(lineage, '_parent', side_effect=lambda who: parent if who == identity else None):
            with self.assertRaisesRegex(ValueError, 'two saved boards'):
                lineage.resolve_work_path(root, identity, WorkPlanStore)
        self.assertEqual(before, (path.read_bytes(), source.read_bytes()))


if __name__ == '__main__':
    unittest.main()
