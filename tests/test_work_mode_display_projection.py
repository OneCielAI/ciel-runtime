"""Display reads never pull execution or side history into the pane bootstrap."""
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
            self.assertNotIn('side_reviews', result)
            self.assertIn('active_root', result)
            self.assertIn('continuation', result)
