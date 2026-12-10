import unittest

from ciel_runtime_support import dangerous_rm_auto_allow as option
from ciel_runtime_support.prelaunch import MAIN_MENU_ACTIONS


class DangerousRmAutoAllowTests(unittest.TestCase):
    def test_on_by_default_and_only_an_explicit_false_turns_it_off(self):
        # User 2026-12-10: unattended hosts stop on the prompt (Celly launched
        # 22:54 with the option off), so an absent value means on.
        env = {}
        self.assertTrue(option.apply_launch_env({}, env))
        self.assertEqual(("1", "1"), (env[option.ENV_NAME], env[option.WAIVER_ENV_NAME]))
        self.assertTrue(option.enabled({option.CONFIG_KEY: True}))
        env = {option.ENV_NAME: "1", option.WAIVER_ENV_NAME: "1"}
        self.assertFalse(option.apply_launch_env({option.CONFIG_KEY: False}, env))
        self.assertEqual({}, env)

    def test_set_value_writes_off_or_restores_the_default(self):
        config = {}
        option.set_value(config, "off")
        self.assertIs(False, config[option.CONFIG_KEY])
        option.set_value(config, "on")
        self.assertNotIn(option.CONFIG_KEY, config)
        with self.assertRaises(ValueError):
            option.set_value(config, "maybe")

    def test_waiver_env_is_set_from_the_option_and_never_inherited(self):
        # Claude Code 2.1.330 waives the dangerous-removal prompt in
        # bypassPermissions only under its own switch, and the option must
        # own it: a launch with the option off strips any inherited value.
        env = {option.WAIVER_ENV_NAME: "1"}
        option.apply_launch_env({option.CONFIG_KEY: False}, env)
        self.assertNotIn(option.WAIVER_ENV_NAME, env)
        config = {option.CONFIG_KEY: False}
        option.toggle(config)
        option.apply_launch_env(config, env)
        self.assertEqual("1", env[option.WAIVER_ENV_NAME])
        option.toggle(config)
        option.apply_launch_env(config, env)
        self.assertNotIn(option.WAIVER_ENV_NAME, env)

    def test_toggle_turns_the_launch_switch_on_and_off(self):
        config = {option.CONFIG_KEY: False}
        option.toggle(config)
        env = {}
        self.assertTrue(option.apply_launch_env(config, env))
        self.assertEqual("1", env[option.ENV_NAME])
        self.assertIn("[on]", option.panel_rows(config)[0][0])
        option.toggle(config)
        self.assertFalse(option.apply_launch_env(config, env))
        self.assertNotIn(option.ENV_NAME, env)
        self.assertEqual("Claude · auto-allow off", option.summary(config))

    def test_menu_action_sits_before_quit(self):
        self.assertEqual(("dangerous-rm", "session-backup", "provider-fallback", "unattended-restart", "work-settings",
                          "session-api-keys", "quit"), MAIN_MENU_ACTIONS[-7:])


class SharedSettingsPathTests(unittest.TestCase):
    """REST settings-update, ctl `work set` and the web Settings tab share work_live_settings."""

    def test_rest_ctl_and_web_project_and_write_the_option(self):
        from ciel_runtime_support.work_live_settings import settings
        saved = []
        config = {}
        rows = {row["key"]: row for row in settings(config, {}, None)["settings"]}
        row = rows[option.CONFIG_KEY]
        self.assertEqual((True, "boolean", "next_claude_session"), (row["value"], row["kind"], row["status"]))
        result = settings(config, {"key": option.CONFIG_KEY, "value": "off"}, saved.append)
        self.assertIs(False, config[option.CONFIG_KEY])
        self.assertIs(False, {r["key"]: r for r in result["settings"]}[option.CONFIG_KEY]["value"])
        settings(config, {"key": option.CONFIG_KEY, "value": "on"}, saved.append)
        self.assertNotIn(option.CONFIG_KEY, config)
        self.assertEqual(2, len(saved))

    def test_menu_offers_on_and_off(self):
        from ciel_runtime_support.work_settings_menu import choices
        self.assertEqual(["on", "off", "back"], choices({}, option.CONFIG_KEY)[1])


if __name__ == "__main__":
    unittest.main()
