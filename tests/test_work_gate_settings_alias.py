"""Canonical idle gate interval and legacy alias migration."""
import unittest

from ciel_runtime_support.work_gate_check import minutes, set_minutes
from ciel_runtime_support.work_live_settings import _set


class GateSettingsAliasTests(unittest.TestCase):
    def test_default_and_legacy_read(self):
        self.assertEqual(10, minutes({}))
        self.assertEqual(17, minutes({'work_idle_reminder_minutes': 17}))
        self.assertEqual(0, minutes({'work_gate_check': {'minutes': 0},
                                     'work_idle_reminder_minutes': 17}))

    def test_alias_write_migrates_and_preserves_disable(self):
        config = {'work_idle_reminder_minutes': 5,
                  'work_gate_check': {'enabled': False},
                  'work_turn_investigation': {'enabled_scopes': []}}
        saved = []
        _set(config, 'work_idle_reminder_minutes', '12', lambda value: saved.append(value.copy()))
        self.assertNotIn('work_idle_reminder_minutes', config)
        self.assertEqual(12, minutes(config))
        self.assertFalse(config['work_gate_check']['enabled'])
        self.assertEqual([], config['work_turn_investigation']['enabled_scopes'])
        self.assertEqual(1, len(saved))

    def test_reset_does_not_restore_obsolete_alias(self):
        config = {'work_idle_reminder_minutes': 5}
        set_minutes(config, 'reset')
        self.assertEqual(10, minutes(config))
        self.assertNotIn('work_idle_reminder_minutes', config)
        _set(config, 'work_idle_reminder_minutes', 'off', lambda value: None)
        self.assertEqual(0, minutes(config))
