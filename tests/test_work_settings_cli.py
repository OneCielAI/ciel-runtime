import argparse
import json
import unittest
from unittest.mock import patch

from ciel_runtime_support.work_live_settings import BASIC
from ciel_runtime_support.work_parallel_menu import KEYS
from ciel_runtime_support.work_settings_cli import command
from ciel_runtime_support.work_settings_menu import panel_rows


class Refused(ValueError):
    """The CLI refused: exit code and its one JSON error object, nothing saved."""


class WorkSettingsCliTests(unittest.TestCase):
    def invoke(self, config, action='list', key=None, value=None):
        output = []
        saved = []
        args = argparse.Namespace(action=action, key=key, value=value, json=True)
        with patch('ciel_runtime_support.work_parallel_mcp.ledger') as ledger:
            # A real ledger always has leases; the settings list reads them for
            # the orphan-lease row (work_parallel_menu.values -> _orphan_preview).
            ledger.return_value.read.return_value = {'version': 0, 'leases': {}, 'launches': [], 'policy': {
                'enabled': True, 'paused': False, 'priority_limits': {'P1': 5, 'P2': 3, 'P3': 1, 'P4': 1, 'P5': 1},
                'launches_per_minute': 4, 'max_rework': 2}}
            try:
                result = command(lambda: config, lambda c: saved.append(dict(c)), output.append)(args)
            except SystemExit as stop:
                # Errors are one JSON line and a non-zero exit, never a traceback.
                body = json.loads(output[-1])
                self.assertEqual(1, stop.code)
                self.assertIs(False, body['ok'])
                self.assertEqual([], saved)
                raise Refused(body['message']) from None
        self.assertEqual(result, json.loads(output[0]))
        return result, saved

    def test_every_menu_and_supported_setting_is_listed(self):
        result, _ = self.invoke({})
        keys = {r['key'] for r in result['settings']}
        self.assertTrue(set(BASIC + KEYS).issubset(keys))
        with patch('ciel_runtime_support.work_parallel_mcp.ledger') as ledger:
            ledger.return_value.read.side_effect = OSError('unavailable')
            _, menu = panel_rows({})
        # __storage__ is an operator action row (the same application as ctl
        # `work storage`/`storage-manage`), not a setting the list carries.
        self.assertIn('__storage__', menu)
        self.assertTrue(set(menu).difference({'back', '__info__', '__storage__'}).issubset(keys))
        self.assertIn('sse_injection_mode', keys)
        self.assertTrue(all(r['description'] for r in result['settings']))

    def test_set_and_read_mode(self):
        config = {}
        result, saved = self.invoke(config, 'set', 'work_mode', 'off')
        self.assertFalse(config['work_mode'])
        self.assertEqual(1, len(saved))
        self.assertFalse(result['settings'][0]['value'])
        self.assertEqual('Work mode set to off.', result['feedback'])
        self.assertIn('Selected value: off.', result['settings'][0]['description'])

    def test_localized_feedback_preserves_raw_configuration_value(self):
        config = {'language': 'ja'}
        result, saved = self.invoke(config, 'set', 'work_plan_approval_ask', 'ask')
        self.assertIs(True, config['work_plan_approval_ask'])
        self.assertEqual('ask', result['feedback'].split()[-2])
        self.assertEqual(1, len(saved))

    def test_injection_mode_updates_one_canonical_setting(self):
        config = {}
        self.invoke(config, 'set', 'sse_injection_mode', 'btw_with_mcp')
        self.assertEqual({'enabled': True, 'type': 'btw_with_mcp'}, config['work_side_intake'])
        self.invoke(config, 'set', 'sse_injection_mode', 'session')
        self.assertFalse(config['work_side_intake']['enabled'])

    def test_new_side_flags_use_shared_menu_and_cli_store(self):
        # Legacy values written by older builds stay on disk but are inert.
        config = {'work_side_intake': {'model': 'API KEYS - SSE', 'context_mode': 'recent', 'context_percent': 30,
                                       'max_active': 2, 'aging_seconds': 60, 'priority_policy': 'adaptive'}}
        self.invoke(config, 'set', 'work_side_intake_session', 'fresh')
        self.assertEqual('fresh', config['work_side_intake']['session'])
        result, _ = self.invoke(config)
        rows = {r['key']:r for r in result['settings']}
        # The comparison experiment was removed on 2026-11-10; side context was
        # retired on 2026-11-11 (every SSE event is a native fork); max_active,
        # aging_seconds and priority_policy on 2026-12-10 (no code read them).
        retired_keys = ('comparison_enabled', 'comparison_model', 'context_mode', 'context_percent',
                        'max_active', 'aging_seconds', 'priority_policy')
        self.assertFalse({'work_side_intake_' + key for key in retired_keys} & set(rows))
        for retired, value in zip(retired_keys, ('on', 'x', 'full', '30', '3', '17', 'adaptive')):
            with self.assertRaises(ValueError):
                self.invoke(config, 'set', 'work_side_intake_' + retired, value)
        # The side-fork model returned on 2026-11-14 as its own per-provider
        # setting; the legacy work_side_intake.model value never resurfaces.
        self.assertEqual('inherit', rows['work_side_intake_model']['value'])
        self.assertEqual({'next_side_event'}, {rows[k]['status'] for k in rows if k.startswith('work_side_intake_')
                                               and k not in ('work_side_intake_type', 'work_side_intake_enabled',
                                                             'work_side_intake_model')})
        with self.assertRaises(ValueError):
            self.invoke(config, 'set', 'work_side_intake_session', 'unrestricted')
        from ciel_runtime_support.side_intake_settings import runtime_settings
        self.assertFalse({'max_active', 'aging_seconds', 'priority_policy'} & set(runtime_settings(config)))

    def test_invalid_setting_does_not_save(self):
        with self.assertRaises(ValueError):
            self.invoke({}, 'set', 'work_mode', 'invalid')
        with self.assertRaises(ValueError):
            self.invoke({}, 'get', 'unknown')
