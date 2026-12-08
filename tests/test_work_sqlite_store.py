"""Isolated tests for the shared Work/Side SQLite engine."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ciel_runtime_support import work_sqlite_store as s
from ciel_runtime_support.work_parallel_primitives import WorkParallelConflict, WorkParallelError


class WorkSqliteStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / 'work-state.db'

    def test_backup_prune_only_removes_owned_complete_snapshots(self):
        s.save_document(self.db, 'test', 'scope', {'version': 0})
        backups = self.root / 'backups'
        foreign = backups / 'user-folder'
        foreign.mkdir(parents=True)
        (foreign / 'keep.txt').write_text('user data', encoding='utf8')
        first = s.backup_databases([self.db], backups, keep=1, now=1000)
        second = s.backup_databases([self.db], backups, keep=1, now=2000)
        self.assertFalse(Path(first['backup_dir']).exists())
        self.assertTrue(Path(second['backup_dir']).is_dir())
        self.assertTrue((foreign / 'keep.txt').is_file())
        self.assertEqual([Path(second['backup_dir']).name], [row['name'] for row in s.list_backups(backups)])

    def test_storage_application_reads_do_not_create_databases(self):
        from ciel_runtime_support.work_storage_application import WorkStorageApplication
        app = WorkStorageApplication(self.root / 'workspace', self.root / 'config')
        result = app.execute('status', target='all')
        self.assertFalse(result['results']['workspace']['exists'])
        self.assertFalse((self.root / 'workspace' / 'work-state.db').exists())
        self.assertFalse((self.root / 'config' / 'work-parallel.db').exists())

    def test_read_of_missing_store_creates_nothing(self):
        self.assertIsNone(s.read_document(self.db, 'test'))
        self.assertFalse(s.has_document(self.db, 'test'))
        self.assertEqual([], s.list_records(self.db, 'test'))
        self.assertFalse(self.db.exists())

    def test_document_cas_noop_and_rollback(self):
        initial = {'version': 0, 'value': 'one'}
        s.save_document(self.db, 'test', 'scope', initial)
        doc, result = s.change_document(self.db, 'test', 'scope', lambda d: d.update(value='two'),
                                       default_factory=dict, expected_version=0)
        self.assertIsNone(result)
        self.assertEqual(1, doc['version'])
        doc, _ = s.change_document(self.db, 'test', 'scope', lambda d: None,
                                  default_factory=dict, expected_version=1)
        self.assertEqual(1, doc['version'])
        with self.assertRaises(WorkParallelConflict):
            s.change_document(self.db, 'test', 'scope', lambda d: d.clear(),
                              default_factory=dict, expected_version=0)
        self.assertEqual(doc, s.read_document(self.db, 'test', 'scope'))

    def test_keyed_store_rows_are_indexed_and_scope_isolated(self):
        def meta(_key, value):
            return {'state': value['state'], 'created_at': 1, 'updated_at': 2}
        first = {'version': 0, 'items': {'a': {'state': 'pending'}, 'b': {'state': 'done'}}}
        s.save_keyed_store(self.db, 'inbox', 'one', first, 'items', extract_meta=meta)
        s.save_keyed_store(self.db, 'inbox', 'two', {'version': 0, 'items': {}}, 'items', extract_meta=meta)
        rows = s.list_records(self.db, 'inbox', 'one', state='pending')
        self.assertEqual(['a'], [r['record_key'] for r in rows])
        changed, _ = s.change_keyed_store(self.db, 'inbox', 'one', 'items',
                                         lambda d: d['items'].pop('b'), default_factory=dict,
                                         extract_meta=meta, expected_version=0)
        self.assertEqual(1, changed['version'])
        self.assertEqual(changed, s.load_keyed_store(self.db, 'inbox', 'one', 'items'))
        self.assertEqual({}, s.load_keyed_store(self.db, 'inbox', 'two', 'items')['items'])

    def test_keyed_before_write_archives_in_same_transaction_before_delete(self):
        from unittest.mock import Mock
        initial = {'version': 0, 'items': {'done': {'state': 'done'}}}
        s.save_keyed_store(self.db, 'journal', 'scope', initial, 'items', extract_meta=lambda *_: {})
        observed = []

        def archive(db, before, after):
            observed.append((before['version'], after['version']))
            self.assertEqual(1, db.execute(
                "SELECT COUNT(*) FROM work_records WHERE store_name='journal'").fetchone()[0])
            db.execute('INSERT INTO work_archives(store_name,scope_key,record_key,archived_at,reason,body) '
                       'VALUES(?,?,?,?,?,?)', ('journal', 'scope', 'done', 1, 'retention', s._encode(before['items']['done'])))

        changed, _ = s.change_keyed_store(
            self.db, 'journal', 'scope', 'items', lambda doc: doc['items'].clear(),
            default_factory=dict, extract_meta=lambda *_: {}, expected_version=0, before_write=archive)
        self.assertEqual([(0, 1)], observed)
        self.assertEqual({}, changed['items'])
        self.assertEqual(['done'], [row['record_key'] for row in s.list_archives(self.db)])
        unused = Mock()
        s.change_keyed_store(self.db, 'journal', 'scope', 'items', lambda doc: None,
                             default_factory=dict, extract_meta=lambda *_: {}, before_write=unused)
        unused.assert_not_called()

    def test_keyed_before_write_and_active_mutation_roll_back_on_either_failure(self):
        from unittest.mock import Mock
        from ciel_runtime_support.work_parallel_primitives import WorkParallelStateUnavailable
        initial = {'version': 0, 'items': {'done': {'state': 'done'}}}
        s.save_keyed_store(self.db, 'journal', 'scope', initial, 'items', extract_meta=lambda *_: {})

        def archive(db, _before, _after):
            db.execute('INSERT INTO work_archives(store_name,scope_key,record_key,archived_at,reason,body) '
                       'VALUES(?,?,?,?,?,?)', ('journal', 'scope', 'done', 1, 'retention', '{}'))

        def failed_archive(db, before, after):
            archive(db, before, after)
            raise RuntimeError('archive failure')

        with self.assertRaisesRegex(RuntimeError, 'archive failure'):
            s.change_keyed_store(self.db, 'journal', 'scope', 'items', lambda doc: doc['items'].clear(),
                                 default_factory=dict, extract_meta=lambda *_: {}, before_write=failed_archive)
        self.assertEqual(initial, s.load_keyed_store(self.db, 'journal', 'scope', 'items'))
        self.assertEqual([], s.list_archives(self.db))
        # A later active-row write failure must also roll back archive inserts.
        with self.assertRaisesRegex(RuntimeError, 'active write failure'):
            s.change_keyed_store(
                self.db, 'journal', 'scope', 'items',
                lambda doc: doc['items'].update(other={'state': 'pending'}), default_factory=dict,
                extract_meta=Mock(side_effect=RuntimeError('active write failure')), before_write=archive)
        self.assertEqual(initial, s.load_keyed_store(self.db, 'journal', 'scope', 'items'))
        self.assertEqual([], s.list_archives(self.db))
        unused = Mock()
        for validate, mutate, expected_error in (
                (Mock(side_effect=ValueError('invalid')), lambda doc: doc['items'].clear(), ValueError),
                (None, lambda doc: doc.update(items=[]), WorkParallelStateUnavailable)):
            with self.assertRaises(expected_error):
                s.change_keyed_store(self.db, 'journal', 'scope', 'items', mutate,
                                     default_factory=dict, extract_meta=lambda *_: {},
                                     validate=validate, before_write=unused)
        unused.assert_not_called()

    def test_migration_requires_quiescence_and_preserves_source(self):
        source = self.root / 'state.json'
        data = {'version': 2, 'value': 'source'}
        source.write_text(json.dumps(data), encoding='utf-8')
        def loader():
            return json.loads(source.read_text(encoding='utf-8'))
        with self.assertRaisesRegex(WorkParallelError, 'migration_blocked'):
            s.migrate_json_document(self.db, 'test', '', source, loader)
        self.assertFalse(self.db.exists())
        result = s.migrate_json_document(self.db, 'test', '', source, loader, writers_quiesced=True)
        self.assertEqual('migrated', result['status'])
        self.assertTrue(source.exists())
        self.assertEqual(data, s.read_document(self.db, 'test'))
        self.assertTrue(s.integrity_check(self.db)['ok'])

    def test_import_and_authority_commit_together_or_not_at_all(self):
        source = self.root / 'state.json'
        source.write_text(json.dumps({'version': 1}), encoding='utf-8')

        def changing_loader():
            # Simulates a writer replacing the source between read and commit.
            value = json.loads(source.read_text(encoding='utf-8'))
            source.write_text(json.dumps({'version': 2}), encoding='utf-8')
            return value
        with self.assertRaisesRegex(WorkParallelConflict, 'changed during migration'):
            s.migrate_json_document(self.db, 'test', '', source, changing_loader,
                                    writers_quiesced=True, authority_key='test')
        self.assertFalse(s.is_sqlite_authoritative(self.db, 'test'))
        self.assertIsNone(s.read_document(self.db, 'test'))
        result = s.migrate_json_document(self.db, 'test', '', source,
                                          lambda: json.loads(source.read_text(encoding='utf-8')),
                                          writers_quiesced=True, authority_key='test')
        self.assertEqual('migrated', result['status'])
        self.assertTrue(s.is_sqlite_authoritative(self.db, 'test'))
        self.assertEqual({'version': 2}, s.read_document(self.db, 'test'))

    def test_finalization_and_stranded_use_database_after_explicit_migration(self):
        from ciel_runtime_support.work_parallel_finalization import WorkParallelFinalizationStore
        from ciel_runtime_support.work_parallel_stranded import WorkParallelStrandedStore
        from ciel_runtime_support.work_parallel_receipts import WorkCoordinationStore
        from ciel_runtime_support.work_parallel_p0 import WorkParallelP0Store
        from ciel_runtime_support.work_parallel_native import NativeForkEvidence
        stores = [WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json'),
                  WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json'),
                  WorkCoordinationStore(self.root / 'work-parallel-coordination.json'),
                  WorkParallelP0Store(self.root / 'work-parallel-p0.json'),
                  NativeForkEvidence(self.root / 'work-parallel-native.json')]
        for store in stores:
            before = store.read()
            store.path.write_text(json.dumps(before), encoding='utf-8')
            with self.assertRaisesRegex(WorkParallelError, 'migration_blocked'):
                store.migrate_storage()
            migrated = store.migrate_storage(writers_quiesced=True)
            self.assertEqual('migrated', migrated['status'])
            self.assertEqual(before, store.read())
            # The preserved legacy source is not authoritative after cutover.
            store.path.write_text('invalid legacy text', encoding='utf-8')
            self.assertEqual(before, store.read())
            doc, _ = store._change(lambda d: None, before['version'])
            self.assertEqual(before, doc)
        self.assertTrue(s.integrity_check(self.root / 'work-parallel.db')['ok'])

    def test_board_nodes_are_rows_and_semantic_version_contract_is_preserved(self):
        from ciel_runtime_support.work_plan_store import WorkPlanStore
        from ciel_runtime_support import work_plan_tree as tree
        path = self.root / 'work-sessions' / ('a' * 64) / 'work-plan.json'
        store = WorkPlanStore(path)
        before, _ = store.transaction(lambda d: tree.set_plan(d, {'title': 'Goal', 'children': []}, None))
        store.migrate_storage(writers_quiesced=True)
        path.unlink()
        self.assertTrue(store.exists())
        self.assertEqual(before, store.read_snapshot())
        doc, _ = store.transaction(lambda d: d['nodes'][0].update(title='Changed'), expected_version=before['version'])
        self.assertEqual(before['version'] + 1, doc['version'])
        with self.assertRaises(ValueError):
            store.transaction(lambda d: d.clear(), expected_version=before['version'])
        self.assertEqual(doc, store.read())
        after, _ = store.transaction(lambda d: d.setdefault('rest_operations', {}).update(fixture={'state': 'done'}), audit_only=True)
        self.assertEqual(doc['version'], after['version'])
        self.assertEqual(doc['updated_at'], after['updated_at'])
        rows = s.list_records(self.db, 'boards', 'a' * 64)
        self.assertEqual([doc['nodes'][0]['id']], [r['record_key'] for r in rows])

    def test_consistent_backup_and_reclaim(self):
        for i in range(10):
            s.put_record(self.db, 'test', 'scope', str(i), {'value': 'x' * 8192})
        backup = s.backup_databases([self.db], self.root / 'backups')
        copied = Path(backup['backup_dir']) / self.db.name
        self.assertTrue(s.integrity_check(copied)['ok'])
        self.assertEqual(10, len(s.list_records(copied, 'test', 'scope')))
        for i in range(10):
            s.delete_record(self.db, 'test', 'scope', str(i))
        result = s.reclaim(self.db, full_vacuum=True)
        self.assertLessEqual(result['db_bytes_after'], result['db_bytes_before'])
        self.assertEqual('wal', s.stats(self.db)['journal_mode'])
        self.assertTrue(s.integrity_check(self.db)['ok'])

    def test_incremental_reclaim_returns_every_free_page_up_to_the_batch(self):
        # Regression: Connection.execute stepped incremental_vacuum once and
        # freed a single page; the batch must actually shrink the file.
        for i in range(40):
            s.put_record(self.db, 'test', 'scope', str(i), {'value': 'x' * 8192})
        for i in range(40):
            s.delete_record(self.db, 'test', 'scope', str(i))
        s.checkpoint(self.db, mode='TRUNCATE')
        before = s.stats(self.db)
        self.assertEqual(2, before['auto_vacuum'])
        self.assertGreater(before['freelist_count'], 20)
        result = s.reclaim(self.db)
        after = s.stats(self.db)
        self.assertEqual(0, after['freelist_count'])
        self.assertLess(result['db_bytes_after'], before['db_bytes'] // 2)
        self.assertTrue(s.integrity_check(self.db)['ok'])


if __name__ == '__main__':
    unittest.main()
