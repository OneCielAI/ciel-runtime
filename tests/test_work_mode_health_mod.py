"""Native observation module driven with real atomic file operations, no MCP."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('node'), 'Node required')
class ModeHealthModTests(unittest.TestCase):
    def test_local_report_survives_disconnect_and_rejects_old_lifecycle(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf8')
            shutil.copyfile(ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks/mode-health.js',
                            root / 'mode-health.js')
            shutil.copyfile(ROOT / 'tests/mode_health_harness.mjs', root / 'test.mjs')
            result = subprocess.run(['node', str(root / 'test.mjs')], capture_output=True,
                                    text=True, timeout=20, check=True)
            row = json.loads(result.stdout)
            self.assertTrue(row['ok'])
            self.assertEqual(1, row['peak_writers'])
            self.assertTrue(row['disconnected_report'])
            self.assertTrue(row['lifecycle_fenced'])
