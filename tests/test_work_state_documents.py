"""Workspace document migration for gate rounds, workflow state, and lineage."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_gate_check_record, work_session_lineage, work_workflow_state
from ciel_runtime_support.work_plan_tree import WorkPlanError


class WorkStateDocumentsTests(unittest.TestCase):
    def test_gate_round_record_migrates_atomically_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            record = work_gate_check_record.GateCheckRecord(root, 'a' * 24)
            record.write({'at': 1, 'digest': 'd'})
            source = record.legacy.read_bytes()
            with self.assertRaisesRegex(WorkPlanError, 'migration_blocked'):
                work_gate_check_record.migrate_storage(root)
            result = work_gate_check_record.migrate_storage(root, writers_quiesced=True)
            self.assertEqual(('migrated', 1), (result['status'], result['records']))
            record.write({'at': 2, 'digest': 'e'})
            self.assertEqual({'at': 2, 'digest': 'e'}, record.read())
            self.assertEqual(source, record.legacy.read_bytes())

    def test_invalid_document_blocks_whole_import(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for scope, text in (('a' * 24, '{"ok":1}'), ('b' * 24, '{broken')):
                path = root / 'sessions' / scope / 'gate-check.json'
                path.parent.mkdir(parents=True)
                path.write_text(text, encoding='utf8')
            with self.assertRaises(ValueError):
                work_gate_check_record.migrate_storage(root, writers_quiesced=True)
            self.assertIsNone(work_gate_check_record.GateCheckRecord(root, 'b' * 24).read())
            self.assertEqual({'ok': 1}, work_gate_check_record.GateCheckRecord(root, 'a' * 24).read())

    def test_workflow_state_excludes_evidence_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'work-sessions' / ('c' * 64) / 'workflow'
            state = folder / 'n1' / 'approval-check.json'
            evidence = folder / 'n1' / 'evidence' / 'lease' / 'result.json'
            work_workflow_state.write(state, {'message_id': 'm1'})
            evidence.parent.mkdir(parents=True)
            evidence.write_text('{"artifact":true}', encoding='utf8')
            result = work_workflow_state.migrate_storage(root, writers_quiesced=True)
            self.assertEqual(1, result['records'])
            self.assertEqual({'message_id': 'm1'}, work_workflow_state.read(state))
            self.assertTrue(evidence.is_file())

    def test_lineage_mapping_migration_keeps_authenticated_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child, parent = 'claude:child', 'claude:parent'
            marker = root / 'work-sessions' / hashlib.sha256(child.encode()).hexdigest() / 'work-lineage.json'
            marker.parent.mkdir(parents=True)
            marker.write_text(json.dumps({'session': child, 'canonical': parent,
                                          'authority': 'native-parked-handoff'}), encoding='utf8')
            result = work_session_lineage.migrate_storage(root, writers_quiesced=True)
            self.assertEqual(1, result['records'])
            marker.unlink()
            self.assertEqual(frozenset({child, parent}), work_session_lineage.lineage_scopes(root, parent))
            self.assertEqual([(child, parent)], work_session_lineage.lineage_mappings(root))


    def test_device_ownership_uses_existing_device_database(self):
        from ciel_runtime_support import work_workspace_state as state
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = root / 'work-parallel-workspaces' / ('d' * 64 + '.json')
            intent = manifest.with_name('d' * 64 + '.content-baseline-v1.intent')
            manifest.parent.mkdir(parents=True)
            manifest.write_text('{"schema":1,"status":"ready"}', encoding='utf8')
            intent.write_text('{"replacement_key":"test"}', encoding='utf8')
            source = manifest.read_bytes()
            result = state.migrate_storage(root, writers_quiesced=True)
            self.assertEqual(2, result['records'])
            self.assertTrue((root / 'work-parallel.db').is_file())
            self.assertFalse((root / 'work-state.db').exists())
            self.assertTrue(state.enabled(manifest))
            state.write(manifest, {'schema': 1, 'status': 'removed'})
            self.assertEqual('removed', state.read(manifest)['status'])
            self.assertEqual(source, manifest.read_bytes())
            state.delete(intent)
            self.assertFalse(state.exists(intent))
            self.assertTrue(intent.is_file())


if __name__ == '__main__':
    unittest.main()
