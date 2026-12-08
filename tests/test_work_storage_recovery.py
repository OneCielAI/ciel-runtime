"""Explicit source-only receipt repair; real corrupt fixtures, never live state."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_sqlite_store as storage
from ciel_runtime_support.work_operator_intents import WorkOperatorIntents, _empty
from ciel_runtime_support.work_plan_store import WorkPlanStore
from ciel_runtime_support.work_plan_tree import WorkStateUnavailable, add_node, empty_document
from ciel_runtime_support.work_storage_application import StorageRequestError, WorkStorageApplication


class ScopedStorageRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state, self.config = self.root / 'state', self.root / 'config'
        self.identity = 'claude:storage-repair-fixture'
        self.scope = hashlib.sha256(self.identity.encode()).hexdigest()
        self.board = WorkPlanStore(self.state / 'work-sessions' / self.scope / 'work-plan.json')
        self.board.path.parent.mkdir(parents=True)
        self.row = {'digest': 'a' * 64, 'command': 'side-wake-retry', 'source': 'rest',
                    'origin': {}, 'state': 'prepared', 'created_at': 1.0,
                    'request': {'receipt_id': 'b' * 64}, 'receipt_version': 7,
                    'last_reconcile': None, 'response': {'ok': False, 'state': 'prepared'}}
        doc = empty_document()
        add_node(doc, None, 'preserved planning goal', now=1.0)
        doc['version'] = 19
        doc['rest_operations'] = {'operation-1': copy.deepcopy(self.row)}
        self.board.path.write_text(json.dumps(doc), encoding='utf-8')
        self.intents = WorkOperatorIntents.beside(self.board.path)
        doc = _empty()
        doc['version'] = 11
        doc['intents'] = {'operation-1': copy.deepcopy(self.row)}
        self.intents.path.write_text(json.dumps(doc), encoding='utf-8')
        self.app = WorkStorageApplication(self.state, self.config)
        self.options = {'store_name': 'operator_intents', 'record_key': 'operation-1'}

    def corrupt(self, sqlite=False):
        if sqlite:
            self.board.migrate_storage(writers_quiesced=True)
            self.intents.migrate_storage(writers_quiesced=True)
            db, scope = self.intents._sqlite_location()
            with storage.transaction(db, write=True) as conn:
                original = storage._decode(conn.execute("SELECT body FROM work_documents WHERE store_name='operator_intents' AND scope_key=?", (scope,)).fetchone()[0])
                original['intents']['operation-1']['source'] = 'broken SECRET'
                raw = json.dumps(original)
                conn.execute("UPDATE work_documents SET body=?,version=30 WHERE store_name='operator_intents' AND scope_key=?", (raw, scope))
            return raw.encode()
        doc = json.loads(self.intents.path.read_text())
        doc['intents']['operation-1']['source'] = 'broken SECRET'
        raw = json.dumps(doc).encode()
        self.intents.path.write_bytes(raw)
        return raw

    def execute(self, action, options=None, identity=None, confirmed=False):
        return self.app.execute(action, target='workspace', options=options or self.options,
                                scope_identity=identity or self.identity, confirmed=confirmed)

    def test_json_and_sqlite_repair_preserve_unknown_outcome_and_archive_exact_original(self):
        for sqlite in (False, True):
            with self.subTest(sqlite=sqlite):
                # The previous subcase left a valid repaired source to migrate.
                original = self.corrupt(sqlite)
                with self.assertRaises(WorkStateUnavailable):
                    self.intents.read()
                board_before = self.board.read_snapshot()
                preview = self.execute('repair-preview')['results']['workspace']
                self.assertNotIn('SECRET', str(preview))
                self.assertEqual('source', preview['field'])
                options = {**self.options, 'expected_digest': preview['expected_digest']}
                reply = self.execute('repair-apply', options, confirmed=True)['results']['workspace']
                after = self.intents.read()
                self.assertEqual(self.row, after['intents']['operation-1'])
                self.assertEqual(31 if sqlite else 12, after['version'])
                self.assertEqual(board_before, self.board.read_snapshot())
                with storage.transaction(storage.workspace_db_path(self.state)) as db:
                    archive = db.execute('SELECT original FROM work_repair_originals WHERE id=?', (reply['repair_id'],)).fetchone()
                self.assertEqual(original, archive[0])
                public = self.app.execute('archives', target='workspace', scope_identity=self.identity)
                self.assertNotIn('SECRET', str(public))

    def test_repair_refuses_missing_confirmation_stale_digest_other_scope_and_arbitrary_path(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        options = {**self.options, 'expected_digest': preview['expected_digest']}
        for kwargs in ({}, {'confirmed': True, 'options': {**options, 'expected_digest': '0' * 64}},
                       {'confirmed': True, 'options': {**options, 'scope_key': 'f' * 64}},
                       {'confirmed': True, 'options': {**options, 'path': str(self.root / 'other')}}):
            with self.subTest(kwargs=kwargs), self.assertRaises(StorageRequestError):
                self.execute('repair-apply', **({'options': options} | kwargs))
            self.assertEqual(original, self.intents.path.read_bytes())

    def test_receipt_effect_field_difference_and_unproved_mirror_refused(self):
        self.corrupt()
        for field, value in (('state', 'committed'), ('digest', 'c' * 64), ('receipt_version', 99)):
            doc = json.loads(self.intents.path.read_text())
            baseline = copy.deepcopy(doc)
            doc['intents']['operation-1'][field] = value
            self.intents.path.write_text(json.dumps(doc))
            before = self.intents.path.read_bytes()
            with self.subTest(field=field), self.assertRaises(StorageRequestError):
                self.execute('repair-preview')
            self.assertEqual(before, self.intents.path.read_bytes())
            self.intents.path.write_text(json.dumps(baseline))
        self.board.path.unlink()
        with self.assertRaises(StorageRequestError):
            self.execute('repair-preview')

    def test_live_or_unknown_router_refused(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        options = {**self.options, 'expected_digest': preview['expected_digest']}
        with patch('ciel_runtime_support.work_storage_migration.live_other_routers',
                   return_value=[{'pid': 123, 'state': 'live_or_unknown'}]):
            with self.assertRaises(StorageRequestError):
                self.execute('repair-apply', options, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_router_registry_launch_lock_and_unknown_reservation_fence_repair(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        options = {**self.options, 'expected_digest': preview['expected_digest']}
        self.config.mkdir()
        registry = self.config / 'workspace-router-ports.json'
        lock = registry.with_suffix('.json.lock')
        lock.write_text('held')
        with self.assertRaises(StorageRequestError):
            self.execute('repair-apply', options, confirmed=True)
        self.assertEqual('held', lock.read_text())
        lock.unlink()
        registry.write_text(json.dumps({'version': 1, 'workspaces': {'other': {}}}))
        with self.assertRaises(StorageRequestError):
            self.execute('repair-apply', options, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_prelaunch_own_birth_pinned_reservation_is_not_a_router_but_reused_pid_stays_blocked(self):
        import os
        from ciel_runtime_support.workspace_router_selection import _launch_record, workspace_digest
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        options = {**self.options, 'expected_digest': preview['expected_digest']}
        self.config.mkdir()
        registry = self.config / 'workspace-router-ports.json'
        reservation = _launch_record(str(self.root), 54321)
        scope = workspace_digest(self.root)
        reused = copy.deepcopy(reservation)
        reused['launch_lease']['identity'] = 'different-birth'
        registry.write_text(json.dumps({'workspaces': {scope: reused}}))
        with self.assertRaises(StorageRequestError):
            self.execute('repair-apply', options, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())
        registry.write_text(json.dumps({'workspaces': {scope: reservation}}))
        self.assertEqual(os.getpid(), reservation['launch_lease']['pid'])
        self.assertTrue(self.execute('repair-apply', options, confirmed=True)['results']['workspace']['applied'])

    def test_hardlinked_source_is_never_repaired(self):
        import os
        original = self.corrupt()
        other = self.root / 'other-scope.json'
        os.link(self.intents.path, other)
        with self.assertRaises(StorageRequestError):
            self.execute('repair-preview')
        self.assertEqual(original, other.read_bytes())

    def test_archive_failure_leaves_source_unchanged(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        options = {**self.options, 'expected_digest': preview['expected_digest']}
        with patch('ciel_runtime_support.work_storage_recovery._archive', side_effect=OSError('fixture')):
            with self.assertRaises(OSError):
                self.execute('repair-apply', options, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_board_planning_phase_mirror_repair_preserves_nodes_receipts_and_version_floor(self):
        for sqlite in (False, True):
            with self.subTest(sqlite=sqlite):
                if sqlite:
                    self.board.migrate_storage(writers_quiesced=True)
                    db_path, scope = self.board._sqlite_location()
                    with storage.transaction(db_path, write=True) as db:
                        raw = db.execute("SELECT body FROM work_documents WHERE store_name='boards' AND scope_key=?", (scope,)).fetchone()[0]
                        doc = json.loads(raw)
                        doc['phase'] = 'invalid SECRET'
                        raw = json.dumps(doc)
                        db.execute("UPDATE work_documents SET body=?,version=40 WHERE store_name='boards' AND scope_key=?", (raw, scope))
                    original = raw.encode()
                else:
                    doc = json.loads(self.board.path.read_text())
                    doc['phase'] = 'invalid SECRET'
                    original = json.dumps(doc).encode()
                    self.board.path.write_bytes(original)
                with self.assertRaises(WorkStateUnavailable):
                    self.board.read_snapshot()
                options = {'store_name': 'boards', 'record_key': 'metadata'}
                preview = self.execute('repair-preview', options)['results']['workspace']
                reply = self.execute('repair-apply', {**options, 'expected_digest': preview['expected_digest']}, confirmed=True)['results']['workspace']
                after = self.board.read_snapshot()
                self.assertEqual('planning', after['phase'])
                self.assertEqual(41 if sqlite else 20, after['version'])
                self.assertEqual({'operation-1': self.row}, after['rest_operations'])
                with storage.transaction(storage.workspace_db_path(self.state)) as db:
                    self.assertEqual(original, db.execute('SELECT original FROM work_repair_originals WHERE id=?', (reply['repair_id'],)).fetchone()[0])

    def test_json_replace_failure_keeps_exact_corrupt_source_and_durable_archive(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        with patch('ciel_runtime_support.durable_json_file.save', side_effect=OSError('fixture replace')):
            with self.assertRaises(OSError):
                self.execute('repair-apply', {**self.options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())
        with storage.transaction(storage.workspace_db_path(self.state)) as db:
            self.assertEqual(original, db.execute('SELECT original FROM work_repair_originals').fetchone()[0])

    def test_sqlite_update_failure_rolls_back_original_archive_and_source_together(self):
        original = self.corrupt(True)
        db_path, scope = self.intents._sqlite_location()
        with storage.transaction(db_path, write=True) as db:
            db.execute("CREATE TRIGGER refuse_repair BEFORE UPDATE ON work_documents BEGIN SELECT RAISE(ABORT, 'fixture'); END")
        preview = self.execute('repair-preview')['results']['workspace']
        from ciel_runtime_support.work_parallel_primitives import WorkParallelStateUnavailable
        with self.assertRaises(WorkParallelStateUnavailable):
            self.execute('repair-apply', {**self.options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        with storage.transaction(db_path) as db:
            self.assertEqual(original, db.execute("SELECT body FROM work_documents WHERE store_name='operator_intents' AND scope_key=?", (scope,)).fetchone()[0].encode())
            self.assertFalse(storage._table_exists(db, 'work_repair_originals'))

    def test_board_repair_never_implicitly_changes_root_approval_or_corrupt_nodes(self):
        for change in ('executing', 'invalid-node'):
            doc = json.loads(self.board.path.read_text())
            doc['phase'] = 'invalid'
            doc['nodes'][0]['phase'] = 'executing' if change == 'executing' else 'planning'
            doc['nodes'][0]['status'] = 'invalid' if change == 'invalid-node' else 'pending'
            original = json.dumps(doc).encode()
            self.board.path.write_bytes(original)
            with self.subTest(change=change), self.assertRaises(StorageRequestError):
                self.execute('repair-preview', {'store_name': 'boards', 'record_key': 'metadata'})
            self.assertEqual(original, self.board.path.read_bytes())

    def test_offline_menu_executes_same_confirmed_repair_without_any_configuration_save(self):
        from ciel_runtime_support.work_settings_menu import apply as menu_apply
        self.corrupt()
        options = {**self.options, 'scope_key': self.scope}
        request = {'action': 'repair-preview', 'target': 'workspace', 'options': options}
        with patch('ciel_runtime_support.runtime_paths.WORKSPACE_STATE_DIR', self.state), patch('ciel_runtime_support.runtime_paths.CONFIG_DIR', self.config):
            def no_config_save(_):
                self.fail('storage recovery must not modify runtime settings')
            preview = json.loads(menu_apply({}, '__storage__', json.dumps(request), no_config_save))['results']['workspace']
            request.update(action='repair-apply', options={**options, 'expected_digest': preview['expected_digest']})
            result = json.loads(menu_apply({}, '__storage__', 'confirm:' + json.dumps(request), no_config_save))
        self.assertTrue(result['results']['workspace']['applied'])
        self.assertEqual(self.row, self.intents.read()['intents']['operation-1'])

    def test_ctl_preview_uses_same_shared_read_without_mutating_corrupt_source(self):
        from ciel_runtime_support.work_ctl import WorkCtl
        original = self.corrupt()
        ctl = WorkCtl(lambda: {}, lambda _: self.fail('unexpected config save'), self.state)
        with patch('ciel_runtime_support.runtime_paths.CONFIG_DIR', self.config):
            result = ctl.view('storage', self.identity, 'repair-preview', json.dumps(self.options))
        self.assertEqual('source', result['results']['workspace']['field'])
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_mcp_schema_exposes_only_same_scoped_offline_actions(self):
        from ciel_runtime_support.work_mcp_tools import work_tool_schemas
        schema = next(row for row in work_tool_schemas() if row['name'] == 'work_storage')
        actions = schema['inputSchema']['properties']['action']['enum']
        self.assertIn('repair-preview', actions)
        self.assertIn('repair-apply', actions)
        self.assertIn('offline only', schema['description'])

    def test_preview_does_not_create_database_and_other_conversation_is_untouched(self):
        original = self.corrupt()
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with self.assertRaises(StorageRequestError):
            self.execute('repair-preview', identity='claude:other-fixture')
        self.execute('repair-preview')
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_board_repair_uses_board_32mib_limit_not_operator_512k_limit(self):
        doc = json.loads(self.board.path.read_text())
        doc['phase'] = 'invalid'
        doc['opaque_future_evidence'] = 'x' * (600 * 1024)
        self.board.path.write_text(json.dumps(doc))
        options = {'store_name': 'boards', 'record_key': 'metadata'}
        preview = self.execute('repair-preview', options)['results']['workspace']
        self.execute('repair-apply', {**options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        after = json.loads(self.board.path.read_text())
        self.assertEqual(doc['opaque_future_evidence'], after['opaque_future_evidence'])
        self.assertEqual('planning', after['phase'])

    def test_registry_lock_hardlink_is_rejected_without_touching_alias(self):
        import os
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        self.config.mkdir()
        other = self.root / 'unrelated-lock'
        other.write_bytes(b'untouched owner')
        lock = self.config / 'workspace-router-ports.json.lock'
        os.link(other, lock)
        with self.assertRaises(StorageRequestError):
            self.execute('repair-apply', {**self.options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        self.assertEqual(b'untouched owner', other.read_bytes())
        self.assertEqual(original, self.intents.path.read_bytes())

    def test_unknown_extra_board_fields_and_node_bodies_survive_phase_only_repair(self):
        doc = json.loads(self.board.path.read_text())
        doc['phase'] = 'invalid'
        doc['future_receipt_fences'] = {'private': ['unchanged', 7]}
        doc['nodes'][0]['future_field'] = {'opaque': 'keep'}
        self.board.path.write_text(json.dumps(doc))
        options = {'store_name': 'boards', 'record_key': 'metadata'}
        preview = self.execute('repair-preview', options)['results']['workspace']
        self.execute('repair-apply', {**options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        expected = copy.deepcopy(doc)
        expected['phase'] = 'planning'
        expected['version'] += 1
        self.assertEqual(expected, json.loads(self.board.path.read_text()))

    def test_corrupt_original_is_not_evicted_by_ordinary_archive_retention(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        self.execute('repair-apply', {**self.options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        db_path = storage.workspace_db_path(self.state)
        storage.purge_archives(db_path, now=10**12, max_count=0, dependency_scan=lambda db: set())
        with storage.transaction(db_path) as db:
            self.assertEqual(original, db.execute('SELECT original FROM work_repair_originals').fetchone()[0])

    def test_missing_explicit_source_in_mirror_is_not_inferred_as_rest(self):
        self.corrupt()
        doc = json.loads(self.board.path.read_text())
        doc['rest_operations']['operation-1'].pop('source')
        self.board.path.write_text(json.dumps(doc))
        with self.assertRaises(StorageRequestError):
            self.execute('repair-preview')

    def test_mirror_change_after_preview_refuses_apply(self):
        original = self.corrupt()
        preview = self.execute('repair-preview')['results']['workspace']
        doc = json.loads(self.board.path.read_text())
        doc['rest_operations']['operation-1']['source'] = 'web'
        self.board.path.write_text(json.dumps(doc))
        with self.assertRaises(StorageRequestError):
            self.execute('repair-apply', {**self.options, 'expected_digest': preview['expected_digest']}, confirmed=True)
        self.assertEqual(original, self.intents.path.read_bytes())


if __name__ == '__main__':
    unittest.main()
