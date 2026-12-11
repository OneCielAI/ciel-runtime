"""Display reads keep live hook policy without pulling the execution ledger."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.work_mcp_tools import _run
from ciel_runtime_support.work_plan_store import WorkPlanStore


class DisplayProjectionTests(unittest.TestCase):
    def test_display_skips_parallel_and_side_payloads(self):
        with tempfile.TemporaryDirectory() as raw:
            store = WorkPlanStore(Path(raw)/'work-plan.json')
            with patch('ciel_runtime_support.work_parallel_mcp.ledger', side_effect=AssertionError('ledger read')):
                result = json.loads(_run('work_status', {'format':'json', 'projection':'display'},
                                         store, False, identity='claude:fixture', state_dir=Path(raw)))
            self.assertEqual('display', result['projection'])
            self.assertTrue(result['enabled'])
            self.assertNotIn('parallel', result)
            self.assertEqual([], result['side_reviews'])
            self.assertIn('active_root', result)
            self.assertIn('continuation', result)

    def test_display_side_handoff_uses_shared_public_wake_projection(self):
        from ciel_runtime_support import work_plan_tree as tree
        doc = tree.empty_document()
        doc['side_handoffs'] = {'event': {'state': 'requested', 'summary': 'fixture advice',
                                       'wake': {'state': 'pending', 'attempt_id': 'private-attempt',
                                                'owner_nonce': 'private-owner'}}}
        class Store:
            def read_snapshot(self):
                return doc
        with patch('ciel_runtime_support.work_discovery.discovery_hint', return_value={'enabled': False}):
            result = json.loads(_run('work_status', {'format': 'json', 'projection': 'display'}, Store(), False))
        self.assertEqual('fixture advice', result['side_handoffs'][0]['summary'])
        self.assertEqual('event', result['side_handoffs'][0]['event_id'])
        self.assertNotIn('private-attempt', json.dumps(result))
        self.assertNotIn('private-owner', json.dumps(result))

    def test_phase_projection_is_exact_root_without_descendant_payload(self):
        from ciel_runtime_support import work_plan_tree as tree
        with tempfile.TemporaryDirectory() as raw:
            store = WorkPlanStore(Path(raw)/'work-plan.json')
            store.transaction(lambda doc: tree.set_plan(doc, {'title': 'active planning', 'children': [{'title': 'task'}]}))
            def approved(doc):
                root = tree.add_node(doc, None, 'independent')
                next(n for n in doc['nodes'] if n['id'] == root)['phase'] = 'executing'
                return root
            doc, root = store.transaction(approved)
            result = json.loads(_run('work_status', {'format': 'json', 'projection': 'phase', 'root_id': root}, store, True))
            self.assertEqual('planning', doc['phase'])
            self.assertEqual({'enabled': True, 'version': doc['version'], 'phase': 'executing',
                              'projection': 'phase', 'root_id': root}, result)

    def test_display_keeps_gate_and_side_discovery_contract_without_ledger(self):
        with tempfile.TemporaryDirectory() as raw:
            store = WorkPlanStore(Path(raw)/'work-plan.json')
            config = {'work_parallel': {'enabled': True},
                      'work_workflow': {'main_delegates': True},
                      'work_side_intake': {'enabled': True}}
            with patch('ciel_runtime_support.work_parallel_mcp.ledger', side_effect=AssertionError('ledger read')), \
                 patch('ciel_runtime_support.work_discovery.discovery_hint', return_value={'enabled': True, 'source': 'fixture'}):
                result = json.loads(_run('work_status', {'format': 'json', 'projection': 'display'},
                                         store, False, config=config, identity='claude:fixture'))
            # The removed main_delegates setting (2026-12-11) no longer reaches the display.
            self.assertNotIn('main_delegates', result)
            self.assertTrue(result['side_intake_enabled'])
            self.assertEqual([], result['side_handoffs'])
            self.assertEqual([], result['side_reviews'])
            self.assertEqual({'enabled': True, 'source': 'fixture'}, result['discovery'])
            self.assertEqual([], result['continuation']['candidates'])
            self.assertNotIn('parallel', result)
