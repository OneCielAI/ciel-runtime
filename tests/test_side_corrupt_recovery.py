"""Candidate 33: explicit corrupt-row quarantine without losing original evidence."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.side_intake_processing import claim, discard_failed
from ciel_runtime_support.work_plan_tree import WorkStateUnavailable

SESSION = 'claude:corrupt-recovery'

class CorruptSideRecoveryTests(unittest.TestCase):
    def test_corrupt_json_is_archived_and_claim_resumes_after_explicit_category(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            bad = inbox.receive('owned damaged event', 'bad')['receipt_id']
            good = inbox.receive('owned good event', 'good')['receipt_id']
            path = inbox._event_path('pending', bad)
            original = b'{damaged-owned'
            path.write_bytes(original)
            with self.assertRaises(WorkStateUnavailable):
                claim(root, SESSION, 'fixture')
            with self.assertRaises(WorkStateUnavailable):
                discard_failed(root, SESSION)
            result = discard_failed(root, SESSION, category='corrupt_state')
            self.assertEqual(1, result['discarded'])
            archived = list((inbox.directory / 'corrupt-archive').glob('*'))
            self.assertEqual([original], [p.read_bytes() for p in archived])
            self.assertIsNone(inbox._load(bad))
            self.assertIn(bad, inbox.quarantined_keys())
            self.assertTrue(inbox.receive('owned damaged event', 'bad')['duplicate'])
            self.assertEqual(good, claim(root, SESSION, 'fixture')['receipt_id'])
            self.assertEqual(1, len(inbox.summaries(10)))

    def test_corrupt_sqlite_body_is_preserved_transactionally(self):
        from ciel_runtime_support.side_sqlite_repository import _tx, location
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            bad = inbox.receive('damaged sqlite', 'bad')['receipt_id']
            good = inbox.receive('good sqlite', 'good')['receipt_id']
            inbox.migrate_storage(writers_quiesced=True)
            db_path, scope, _ = location(inbox.path)
            with _tx(db_path, write=True) as db:
                db.execute('UPDATE side_receipts SET body=? WHERE scope=? AND receipt_id=?', ('{damaged', scope, bad))
            with self.assertRaises(WorkStateUnavailable):
                claim(root, SESSION, 'fixture')
            result = discard_failed(root, SESSION, category='corrupt_state')
            self.assertEqual(1, result['discarded'])
            with _tx(db_path) as db:
                self.assertEqual('{damaged', db.execute('SELECT body FROM side_corrupt_archive WHERE scope=? AND receipt_id=?',
                                                        (scope, bad)).fetchone()[0])
            self.assertEqual(good, claim(root, SESSION, 'fixture')['receipt_id'])
            self.assertIsNone(inbox._load(bad))
            self.assertTrue(inbox.receive('damaged sqlite', 'bad')['duplicate'])

    def test_actual_rest_confirmed_discard_then_claims_the_good_row(self):
        from ciel_runtime_support.work_http_controller import WorkHttpController, WorkHttpServices
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        from ciel_runtime_support import work_plan_tree as tree
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            store = session_work_plan_store(root, SESSION)
            store.transaction(lambda doc: tree.add_subtree(doc, None, {'title': 'fixture'}),
                              expected_version=store.read_snapshot()['version'])
            bad = inbox.receive('damaged original', 'bad')['receipt_id']
            good = inbox.receive('good original', 'good')['receipt_id']
            inbox._event_path('pending', bad).write_bytes(b'{damaged')
            replies = []
            controller = WorkHttpController(WorkHttpServices(root, lambda: {'work_mode': True}, lambda: SESSION,
                lambda identity: {}, lambda handler, body, status=200: replies.append((status, body)), 'test'))
            path = '/ca/work/api/v1/side/discard-failed'
            handler = type('Handler', (), {'headers': {}, 'path': path})()
            controller.post(handler, path, {'session_id': SESSION, 'category': 'corrupt_state'})
            self.assertEqual(422, replies[-1][0])
            controller.post(handler, path, {'session_id': SESSION, 'category': 'corrupt_state', 'confirmed': True})
            self.assertEqual(200, replies[-1][0], replies[-1])
            self.assertEqual(1, replies[-1][1]['result']['discarded'])
            self.assertEqual(good, claim(root, SESSION, 'fixture')['receipt_id'])

    def test_permanent_fence_survives_damaged_optional_index_and_sqlite_migration(self):
        for migrate in (False, True):
            with self.subTest(migrate=migrate), tempfile.TemporaryDirectory() as directory:
                inbox = SideIntakeInbox(Path(directory), SESSION)
                bad = inbox.receive('damaged', 'bad')['receipt_id']
                inbox._event_path('pending', bad).write_bytes(b'{damaged')
                discard_failed(Path(directory), SESSION, category='corrupt_state')
                inbox._quarantine_index_path().write_bytes(b'{broken-index')
                self.assertTrue(inbox.receive('damaged', 'bad')['duplicate'])
                if migrate:
                    # A damaged optional index does not participate in migration;
                    # restore only that optimization to isolate fence migration.
                    inbox._quarantine_index_path().write_text('{"keys": []}')
                    inbox.migrate_storage(writers_quiesced=True)
                    self.assertTrue(inbox.receive('damaged', 'bad')['duplicate'])

    def test_corrupt_committed_receipt_is_also_recoverable(self):
        for sqlite in (False, True):
            with self.subTest(sqlite=sqlite), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                inbox = SideIntakeInbox(root, SESSION)
                bad = inbox.receive('committed damaged', 'bad')['receipt_id']
                row = inbox._load(bad)
                inbox._save_file(inbox._event_path('receipts', bad), row)
                inbox._delete_file(inbox._event_path('pending', bad))
                if sqlite:
                    from ciel_runtime_support.side_sqlite_repository import _tx, location
                    inbox.migrate_storage(writers_quiesced=True)
                    db_path, scope, _ = location(inbox.path)
                    with _tx(db_path, write=True) as db:
                        db.execute('UPDATE side_receipts SET body=? WHERE scope=? AND receipt_id=?',
                                   ('{damaged-committed', scope, bad))
                else:
                    inbox._event_path('receipts', bad).write_bytes(b'{damaged-committed')
                self.assertEqual(1, discard_failed(root, SESSION, category='corrupt_state')['discarded'])
                self.assertTrue(inbox.receive('committed damaged', 'bad')['duplicate'])

    def test_sqlite_archive_failure_rolls_back_active_row_and_fence(self):
        from ciel_runtime_support.side_sqlite_repository import _tx, location
        from ciel_runtime_support import side_corrupt_recovery
        from contextlib import contextmanager
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            bad = inbox.receive('sqlite rollback', 'bad')['receipt_id']
            inbox.migrate_storage(writers_quiesced=True)
            db_path, scope, _ = location(inbox.path)
            with _tx(db_path, write=True) as db:
                db.execute('UPDATE side_receipts SET body=? WHERE scope=? AND receipt_id=?', ('{damaged', scope, bad))
            @contextmanager
            def faulting_tx(path, *, write=False):
                with _tx(path, write=write) as db:
                    class Proxy:
                        def execute(self, sql, args=()):
                            if sql.startswith('DELETE FROM side_receipts'):
                                raise OSError('owned injected transaction failure')
                            return db.execute(sql, args)
                    yield Proxy() if write else db
            with mock.patch('ciel_runtime_support.side_sqlite_repository._tx', faulting_tx):
                with self.assertRaises(OSError):
                    side_corrupt_recovery.quarantine(inbox, bad)
            with _tx(db_path) as db:
                self.assertEqual('{damaged', db.execute('SELECT body FROM side_receipts WHERE scope=? AND receipt_id=?', (scope, bad)).fetchone()[0])
                self.assertIsNone(db.execute('SELECT 1 FROM side_tombstones WHERE scope=? AND receipt_id=?', (scope, bad)).fetchone())
            self.assertEqual(1, discard_failed(root, SESSION, category='corrupt_state')['discarded'])

    def test_valid_rows_are_unchanged_and_fence_failure_preserves_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            valid = inbox.receive('valid untouched', 'valid')['receipt_id']
            before = inbox._event_path('pending', valid).read_bytes()
            self.assertEqual(0, discard_failed(root, SESSION, category='corrupt_state')['discarded'])
            self.assertEqual(before, inbox._event_path('pending', valid).read_bytes())
            bad = inbox.receive('damaged', 'bad')['receipt_id']
            path = inbox._event_path('pending', bad)
            path.write_bytes(b'{damaged')
            with mock.patch('ciel_runtime_support.durable_json_file.save', side_effect=OSError('fixture-fence')):
                with self.assertRaises(OSError):
                    discard_failed(root, SESSION, category='corrupt_state')
            self.assertEqual(b'{damaged', path.read_bytes())
            self.assertTrue(any(p.read_bytes() == b'{damaged' for p in (inbox.directory / 'corrupt-archive').glob('*')))
            self.assertEqual(1, discard_failed(root, SESSION, category='corrupt_state')['discarded'])

    def test_menu_exact_session_recovers_an_entirely_unreadable_mailbox(self):
        from ciel_runtime_support.work_settings_menu import run_discard_failed
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, SESSION)
            bad = inbox.receive('damaged', 'bad')['receipt_id']
            inbox._event_path('pending', bad).write_bytes(b'{damaged')
            text, result = run_discard_failed({}, root, category='corrupt_state', session_id=SESSION)
            self.assertEqual(1, result['discarded'])
            self.assertTrue(inbox.receive('damaged', 'bad')['duplicate'])

    def test_archive_failure_preserves_corrupt_source(self):
        with tempfile.TemporaryDirectory() as directory:
            inbox = SideIntakeInbox(Path(directory), SESSION)
            bad = inbox.receive('damaged', 'bad')['receipt_id']
            path = inbox._event_path('pending', bad)
            path.write_bytes(b'{damaged')
            with mock.patch('ciel_runtime_support.side_corrupt_recovery._archive_json', side_effect=OSError('fixture')):
                with self.assertRaises(OSError):
                    discard_failed(Path(directory), SESSION, category='corrupt_state')
            self.assertEqual(b'{damaged', path.read_bytes())

if __name__ == '__main__':
    unittest.main()
