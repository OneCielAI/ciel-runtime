"""Reduced-cap journal admission and lossless recovery, isolated stores only."""
import copy
import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ciel_runtime_support import work_parallel_finalization as fin
from ciel_runtime_support import work_parallel_stranded as stranded
from ciel_runtime_support import work_sqlite_store as storage
from ciel_runtime_support.work_parallel import WorkParallelError


def facts(lease):
    return {'lease_id': lease, 'scope': 'capacity-test', 'item_id': 'item-' + lease,
            'root_id': 'root', 'priority': 'P1', 'plan_version': 1, 'generation': 1,
            'artifact': 'a' * 64, 'completion_receipt': 'b' * 64, 'fingerprint': 'c' * 64,
            'summary': 'original evidence', 'coverage': [], 'verification': 'verified'}


def stranded_facts(lease):
    return {**facts(lease), 'kind': 'workspace_unavailable', 'reason': 'missing worktree',
            'binding': {'repo': 'repo', 'path': 'worktree', 'branch': 'branch', 'head': 'head'},
            'known_lease_ids': [lease], 'capture_ledger_version': 0}


class JournalCapacityTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / 'work-parallel.db'

    def terminal_stranded(self, store, lease):
        state, row = store.pending(stranded_facts(lease), expected_version=store.read()['version'])
        state, row = store.supersede(lease, 'new-owner-' + lease, 2, 'd' * 64,
                                     expected_version=state['version'])
        return copy.deepcopy(row)

    def test_stranded_cumulative_terminal_row_cap_archives_then_admits_json_and_sqlite(self):
        for sqlite in (False, True):
            with self.subTest(sqlite=sqlite), TemporaryDirectory() as temp:
                root = Path(temp)
                store = stranded.WorkParallelStrandedStore(root / 'work-parallel-stranded-v1.json')
                original = self.terminal_stranded(store, 'old')
                if sqlite:
                    store.migrate_storage(writers_quiesced=True)
                with patch.object(stranded, 'MAX_ROWS', 1):
                    state, _ = store.pending(stranded_facts('new'), expected_version=store.read()['version'])
                self.assertEqual({'new'}, set(state['rows']))
                archives = storage.list_archives(root / 'work-parallel.db', store_name='stranded')
                self.assertEqual(1, len(archives))
                self.assertEqual(original, archives[0]['body'])
                import hashlib
                self.assertEqual(hashlib.sha256(b'capacity-test').hexdigest(), archives[0]['scope_key'])
                self.assertEqual(state, store.read())
                replay_state, replay = store.pending(stranded_facts('old'), expected_version=state['version'])
                self.assertEqual(state, replay_state)
                self.assertEqual(original, replay)

    def test_stranded_all_pending_refuses_then_normal_resolution_allows_retry(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        state, _ = store.pending(stranded_facts('pending'), expected_version=0)
        before = copy.deepcopy(state)
        with patch.object(stranded, 'MAX_ROWS', 1):
            with self.assertRaisesRegex(WorkParallelError, 'stranded row bound'):
                store.pending(stranded_facts('new'), expected_version=state['version'])
            self.assertEqual(before, store.read())
            state, _ = store.supersede('pending', 'owner', 2, 'd' * 64, expected_version=state['version'])
            state, _ = store.pending(stranded_facts('new'), expected_version=state['version'])
        self.assertEqual({'new'}, set(state['rows']))
        self.assertEqual('superseded', storage.list_archives(self.db)[0]['body']['state'])

    def test_stranded_uncertain_and_prepared_tombstone_never_archived(self):
        for guard in ('uncertain', 'prepared'):
            with self.subTest(guard=guard), TemporaryDirectory() as temp:
                store = stranded.WorkParallelStrandedStore(Path(temp) / 'work-parallel-stranded-v1.json')
                state, _ = store.pending(stranded_facts('old'), expected_version=0)
                if guard == 'uncertain':
                    state, wake = store.wake_prepare('old', expected_version=state['version'])
                    state, _ = store.wake_record('old', wake['attempt_id'], 'uncertain',
                                                 expected_version=state['version'])
                    state, _ = store.done('old', expected_version=state['version'])
                else:
                    state, _ = store.legacy_review('old', 'prepared', row_digest='a' * 64,
                        source_digest='b' * 64, old_version=0, expected_version=state['version'])
                    state, _ = store.supersede('old', 'owner', 2, 'd' * 64, expected_version=state['version'])
                original = copy.deepcopy(state)
                with patch.object(stranded, 'MAX_ROWS', 1):
                    with self.assertRaisesRegex(WorkParallelError, 'stranded row bound'):
                        store.pending(stranded_facts('new'), expected_version=state['version'])
                self.assertEqual(original, store.read())
                self.assertEqual([], storage.list_archives(store.path.with_name('work-parallel.db')))

    def test_stranded_archive_failure_preserves_active_authority(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        self.terminal_stranded(store, 'old')
        original = store.read()
        with patch.object(stranded, 'MAX_ROWS', 1), \
                patch.object(storage, 'archive_record', side_effect=OSError('archive unavailable')):
            with self.assertRaisesRegex(OSError, 'archive unavailable'):
                store.pending(stranded_facts('new'), expected_version=original['version'])
        self.assertEqual(original, store.read())

    def test_stranded_replacement_named_by_other_journal_is_protected(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        self.terminal_stranded(store, 'referenced')
        final = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json')
        state, _ = final.pending({**facts('predecessor'), 'workspace': None}, expected_version=0)
        final.decide('predecessor', 'rework', 'decision', 'redo', decision_body_digest='d' * 64,
                     replacement_lease_id='referenced', expected_version=state['version'])
        original = store.read()
        with patch.object(stranded, 'MAX_ROWS', 1):
            with self.assertRaisesRegex(WorkParallelError, 'stranded row bound'):
                store.pending(stranded_facts('new'), expected_version=original['version'])
        self.assertEqual(original, store.read())

    def test_finalization_trim_preserves_exact_original_in_archive(self):
        store = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        state, row = store.pending({**facts('old'), 'workspace': None}, expected_version=0)
        state, row = store.decide('old', 'approve', 'decision', 'verified',
                                 decision_body_digest='e' * 64, expected_version=state['version'])
        for index, stage in enumerate(fin.STAGES):
            state, row = store.mark('old', stage, expected_version=state['version'],
                                    state_value='finalized' if index == len(fin.STAGES) - 1 else None)
        with patch.object(fin.time, 'time', return_value=time.time() + 3 * 86400), \
                patch.object(fin, 'MAX_REVIEWS', 1):
            state, _ = store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual({'new'}, set(state['reviews']))
        self.assertEqual(row, storage.list_archives(self.db, store_name='finalization')[0]['body'])
        replay_state, replay = store.pending({**facts('old'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual(state, replay_state)
        self.assertEqual(row, replay)

    def test_stranded_live_source_is_never_evicted_even_if_terminal_journal(self):
        for sqlite in (False, True):
            with self.subTest(sqlite=sqlite), TemporaryDirectory() as temp:
                root = Path(temp)
                store = stranded.WorkParallelStrandedStore(root / 'work-parallel-stranded-v1.json')
                self.terminal_stranded(store, 'old')
                ledger = root / 'work-parallel.json'
                if sqlite:
                    store.migrate_storage(writers_quiesced=True)
                    with storage.transaction(root / 'work-parallel.db', write=True) as db:
                        db.execute('CREATE TABLE ledger(id INTEGER PRIMARY KEY,metadata TEXT)')
                        db.execute('INSERT INTO ledger VALUES(1,?)', ('{}',))
                        db.execute('CREATE TABLE leases(id TEXT PRIMARY KEY,body TEXT)')
                        db.execute('INSERT INTO leases VALUES(?,?)', ('old', json.dumps({'id': 'old', 'state': 'submitted'})))
                else:
                    ledger.write_text(json.dumps({'leases': {'old': {'id': 'old', 'state': 'submitted'}}}), encoding='utf-8')
                original = store.read()
                with patch.object(stranded, 'MAX_ROWS', 1):
                    with self.assertRaisesRegex(WorkParallelError, 'stranded row bound'):
                        store.pending(stranded_facts('new'), expected_version=original['version'])
                    self.assertEqual(original, store.read())
                    self.assertEqual([], storage.list_archives(root / 'work-parallel.db'))
                    if sqlite:
                        with storage.transaction(root / 'work-parallel.db', write=True) as db:
                            db.execute('UPDATE leases SET body=? WHERE id=?',
                                       (json.dumps({'id': 'old', 'state': 'done'}), 'old'))
                    else:
                        ledger.write_text(json.dumps({'leases': {'old': {'id': 'old', 'state': 'done'}}}), encoding='utf-8')
                    state, _ = store.pending(stranded_facts('new'), expected_version=original['version'])
                self.assertEqual({'new'}, set(state['rows']))

    def test_purged_finalized_source_cannot_republish_through_review_service(self):
        from ciel_runtime_support import work_parallel_mcp as mcp
        from types import SimpleNamespace
        store = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        state, _ = store.pending({**facts('old'), 'workspace': None}, expected_version=0)
        state, _ = store.decide('old', 'approve', 'decision', 'verified',
                               decision_body_digest='e' * 64, expected_version=state['version'])
        for index, stage in enumerate(fin.STAGES):
            state, _ = store.mark('old', stage, expected_version=state['version'],
                                  state_value='finalized' if index == len(fin.STAGES) - 1 else None)
        with patch.object(fin, 'MAX_REVIEWS', 1), patch.object(fin.time, 'time', return_value=time.time() + 3 * 86400):
            store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
        storage.purge_archives(self.db, now=time.time() + 60 * 86400, max_age_days=30, max_count=100,
                               dependency_scan=lambda db: set())
        self.assertEqual([], storage.list_archives(self.db))
        coord = SimpleNamespace(read=lambda: {'runs': {'old': {'exit': {'kind': 'completion'}}}})
        with patch.object(mcp, 'coordination', return_value=coord):
            with self.assertRaisesRegex(WorkParallelError, 'positive idle observation'):
                mcp._publish_pending_review(SimpleNamespace(path=self.root / 'work-parallel.json'),
                    'capacity-test', {'id': 'old', 'state': 'done'})
        self.assertNotIn('old', store.read()['reviews'])

    def test_terminal_archive_is_readable_only_by_its_own_conversation_service(self):
        from ciel_runtime_support.work_storage_application import WorkStorageApplication, StorageRequestError
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        original = self.terminal_stranded(store, 'old')
        with patch.object(stranded, 'MAX_ROWS', 1):
            store.pending(stranded_facts('new'), expected_version=store.read()['version'])
        app = WorkStorageApplication(self.root / 'workspace', self.root)
        listing = app.execute('archives', target='device', scope_identity='capacity-test')
        records = listing['results']['device']['items']
        self.assertEqual(1, len(records))
        archive_id = records[0]['archive_id']
        result = app.execute('archive-get', target='device', options={'archive_id': archive_id},
                             scope_identity='capacity-test')
        self.assertEqual(original, result['results']['device']['body'])
        with self.assertRaisesRegex(StorageRequestError, 'another conversation'):
            app.execute('archive-get', target='device', options={'archive_id': archive_id},
                        scope_identity='other-conversation')

    def test_finalization_all_live_row_cap_requires_review_and_existing_replay_window(self):
        store = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        state, _ = store.pending({**facts('pending'), 'workspace': None}, expected_version=0)
        with patch.object(fin, 'MAX_REVIEWS', 1):
            with self.assertRaisesRegex(WorkParallelError, 'finalization review bound'):
                store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
            state, _ = store.decide('pending', 'approve', 'decision', 'verified',
                                   decision_body_digest='e' * 64, expected_version=state['version'])
            for index, stage in enumerate(fin.STAGES):
                state, row = store.mark('pending', stage, expected_version=state['version'],
                                        state_value='finalized' if index == len(fin.STAGES) - 1 else None)
            with self.assertRaisesRegex(WorkParallelError, 'finalization review bound'):
                store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
            self.assertEqual(state, store.read())
            with patch.object(fin.time, 'time', return_value=time.time() + fin.FINALIZED_PROTECT_SECONDS + 1):
                state, _ = store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual({'new'}, set(state['reviews']))
        self.assertEqual(row, storage.list_archives(self.db, store_name='finalization')[0]['body'])

    def test_finalization_sqlite_capacity_trim_archives_original(self):
        store = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        state, _ = store.pending({**facts('old'), 'workspace': None}, expected_version=0)
        state, _ = store.decide('old', 'close', 'closed', 'verified',
                               decision_body_digest='e' * 64, expected_version=state['version'])
        for index, stage in enumerate(fin.STAGES):
            state, row = store.mark('old', stage, expected_version=state['version'],
                                    state_value='finalized' if index == len(fin.STAGES) - 1 else None)
        store.migrate_storage(writers_quiesced=True)
        with patch.object(fin.time, 'time', return_value=time.time() + 3 * 86400), \
                patch.object(fin, 'MAX_REVIEWS', 1):
            state, _ = store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual({'new'}, set(state['reviews']))
        self.assertEqual(row, storage.list_archives(self.db, store_name='finalization')[0]['body'])
        replay_state, replay = store.pending({**facts('old'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual(state, replay_state)
        self.assertEqual(row, replay)

    def test_sqlite_archive_failure_rolls_back_admission_and_terminal_removal(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        self.terminal_stranded(store, 'old')
        store.migrate_storage(writers_quiesced=True)
        original = store.read()
        from ciel_runtime_support import work_parallel_journal_retention as retention
        with patch.object(stranded, 'MAX_ROWS', 1), \
                patch.object(retention, 'archive_removed', side_effect=OSError('archive failed')):
            with self.assertRaisesRegex(OSError, 'archive failed'):
                store.pending(stranded_facts('new'), expected_version=original['version'])
        self.assertEqual(original, store.read())
        self.assertEqual([], storage.list_archives(self.db))

    def test_all_protected_stranded_byte_cap_migration_is_lossless_recovery(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        state, _ = store.pending(stranded_facts('pending'), expected_version=0)
        original = copy.deepcopy(state)
        with patch.object(stranded, 'MAX_BYTES', store.path.stat().st_size + 1):
            with self.assertRaisesRegex(WorkParallelError, 'stranded byte limit'):
                store.pending(stranded_facts('new'), expected_version=state['version'])
            self.assertEqual(original, store.read())
            store.migrate_storage(writers_quiesced=True)
            state, _ = store.pending(stranded_facts('new'), expected_version=state['version'])
        self.assertEqual(original['rows']['pending'], state['rows']['pending'])
        self.assertEqual({'pending', 'new'}, set(state['rows']))

    def test_service_boundary_migration_blocks_live_writer_then_recovers_both_byte_caps(self):
        import subprocess
        import sys
        from ciel_runtime_support.work_storage_application import WorkStorageApplication
        config = self.root / 'config'
        state_dir = self.root / 'workspace'
        config.mkdir()
        state_dir.mkdir()
        final = fin.WorkParallelFinalizationStore(config / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        strand = stranded.WorkParallelStrandedStore(config / 'work-parallel-stranded-v1.json')
        fstate, _ = final.pending({**facts('fpending'), 'workspace': None}, expected_version=0)
        sstate, _ = strand.pending(stranded_facts('spending'), expected_version=0)
        fbytes, sbytes = final.path.read_bytes(), strand.path.read_bytes()
        writer = subprocess.Popen([sys.executable, '-I', '-c', 'import sys; sys.stdin.readline()'],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: writer.kill() if writer.poll() is None else None)
        registry = config / 'router-instances' / 'isolated-writer'
        registry.mkdir(parents=True)
        (registry / 'router.pid').write_text(str(writer.pid), encoding='utf-8')
        app = WorkStorageApplication(state_dir, config)
        with patch.object(fin, 'MAX_BYTES', len(fbytes) + 1), \
                patch.object(stranded, 'MAX_BYTES', len(sbytes) + 1):
            with self.assertRaisesRegex(WorkParallelError, 'finalization byte limit'):
                final.pending({**facts('fnew'), 'workspace': None}, expected_version=fstate['version'])
            with self.assertRaisesRegex(WorkParallelError, 'stranded byte limit'):
                strand.pending(stranded_facts('snew'), expected_version=sstate['version'])
            preview = app.execute('migration-preview')['results']
            self.assertEqual(writer.pid, preview['blocked_by_live_routers'][0]['pid'])
            with self.assertRaisesRegex(ValueError, 'migration_blocked'):
                app.execute('migration-apply', confirmed=True)
            self.assertEqual(fbytes, final.path.read_bytes())
            self.assertEqual(sbytes, strand.path.read_bytes())
            self.assertFalse(storage.is_sqlite_authoritative(config / 'work-parallel.db', 'finalization'))
            writer.communicate(input=b'\n', timeout=10)
            self.assertEqual(0, writer.returncode)
            self.assertEqual([], app.execute('migration-preview')['results']['blocked_by_live_routers'])
            result = app.execute('migration-apply', confirmed=True)['results']
            self.assertEqual('completed', result['status'])
            fafter, _ = final.pending({**facts('fnew'), 'workspace': None}, expected_version=fstate['version'])
            safter, _ = strand.pending(stranded_facts('snew'), expected_version=sstate['version'])
        self.assertEqual(fstate['reviews']['fpending'], fafter['reviews']['fpending'])
        self.assertEqual(sstate['rows']['spending'], safter['rows']['spending'])
        self.assertEqual(fbytes, final.path.read_bytes())
        self.assertEqual(sbytes, strand.path.read_bytes())
        self.assertTrue(storage.integrity_check(config / 'work-parallel.db')['ok'])

    def test_json_replace_failure_keeps_both_original_and_archive_then_retry_recovers(self):
        store = stranded.WorkParallelStrandedStore(self.root / 'work-parallel-stranded-v1.json')
        original_row = self.terminal_stranded(store, 'old')
        original = store.read()
        with patch.object(stranded, 'MAX_ROWS', 1):
            with patch.object(stranded, 'replace_with_retry', side_effect=OSError('replace failed')):
                with self.assertRaisesRegex(OSError, 'replace failed'):
                    store.pending(stranded_facts('new'), expected_version=original['version'])
            self.assertEqual(original, store.read())
            self.assertEqual(original_row, storage.list_archives(self.db)[0]['body'])
            state, _ = store.pending(stranded_facts('new'), expected_version=original['version'])
        self.assertEqual({'new'}, set(state['rows']))
        self.assertTrue(all(record['body'] == original_row for record in storage.list_archives(self.db)))

    def test_all_protected_finalization_byte_cap_migration_is_lossless_recovery(self):
        store = fin.WorkParallelFinalizationStore(self.root / 'work-parallel-finalization.json',
                                                  protected_replacements=lambda: set())
        state, _ = store.pending({**facts('pending'), 'workspace': None}, expected_version=0)
        original = copy.deepcopy(state)
        cap = store.path.stat().st_size + 1
        with patch.object(fin, 'MAX_BYTES', cap):
            with self.assertRaisesRegex(WorkParallelError, 'finalization byte limit'):
                store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
            self.assertEqual(original, store.read())
            result = store.migrate_storage(writers_quiesced=True)
            self.assertEqual('migrated', result['status'])
            state, _ = store.pending({**facts('new'), 'workspace': None}, expected_version=state['version'])
        self.assertEqual(original['reviews']['pending'], state['reviews']['pending'])
        self.assertEqual({'pending', 'new'}, set(state['reviews']))
        self.assertEqual(original, json.loads(store.path.read_text(encoding='utf-8')))


if __name__ == '__main__':
    unittest.main()
