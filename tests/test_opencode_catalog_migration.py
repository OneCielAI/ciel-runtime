"""The December catalog refresh is additive, independently of the URL migration."""

import unittest
from copy import deepcopy

import ciel_runtime
from ciel_runtime_support.providers.opencode_catalog import (
    OPENCODE_GO_MODEL_PROTOCOLS,
    OPENCODE_ZEN_MODEL_PROTOCOLS,
)


MARKER = "opencode_chat_catalog_additive_20261207"
HISTORICAL_MARKER = "opencode_console_go_inference_20261115"
REFRESH_MARKER = "opencode_chat_catalog_additive_20261215"


class OpenCodeCatalogMigrationTests(unittest.TestCase):
    def config_before_refresh(self):
        # Mark unrelated historical migrations applied without loading any file
        # or real credentials; individual tests can reopen the URL migration.
        cfg = {"providers": {}}
        ciel_runtime.apply_config_migrations(cfg)
        cfg["migrations"].pop(MARKER)
        cfg["default_provider"] = "opencode-go"
        cfg["default_model"] = "unchanged-global-default"
        for name, current in (
            ("opencode", "claude-sonnet-4-5"),
            ("opencode-go", "glm-5.2"),
        ):
            cfg["providers"][name] = {
                "base_url": "https://custom.invalid/private-prefix",
                "current_model": current,
                "custom_models": [
                    current,
                    "private-model",
                    "ciel-runtime-" + name + "-kimi-k3",
                ],
                "model_endpoints": {current: "messages", "private-model": "responses"},
                "api_key": "test-only-placeholder-not-a-credential",
                "api_keys": ["test-only-another-placeholder"],
                "context_window": 123456,
            }
        return cfg

    def assert_only_choices_appended(self, before, after):
        expected = deepcopy(before)
        expected["migrations"][MARKER] = True
        for name, catalog in (
            ("opencode", OPENCODE_ZEN_MODEL_PROTOCOLS),
            ("opencode-go", OPENCODE_GO_MODEL_PROTOCOLS),
        ):
            old = expected["providers"][name]["custom_models"]
            known = {ciel_runtime.normalize_model_id(name, model) for model in old}
            old.extend(
                model
                for model in catalog
                if ciel_runtime.normalize_model_id(name, model) not in known
            )
        self.assertEqual(expected, after)

    def test_already_migrated_config_gets_new_models_without_other_changes(self):
        cfg = self.config_before_refresh()
        self.assertTrue(cfg["migrations"][HISTORICAL_MARKER])
        before = deepcopy(cfg)
        ciel_runtime.apply_config_migrations(cfg)
        self.assert_only_choices_appended(before, cfg)
        self.assertIn("gpt-6.2-sol", cfg["providers"]["opencode"]["custom_models"])
        self.assertIn("minimax-m4", cfg["providers"]["opencode-go"]["custom_models"])
        self.assertIn("glm-5.2", cfg["providers"]["opencode-go"]["custom_models"])
        self.assertEqual(
            1,
            sum(
                ciel_runtime.normalize_model_id("opencode-go", model) == "kimi-k3"
                for model in cfg["providers"]["opencode-go"]["custom_models"]
            ),
        )

    def test_refresh_is_idempotent(self):
        cfg = self.config_before_refresh()
        ciel_runtime.apply_config_migrations(cfg)
        first = deepcopy(cfg)
        ciel_runtime.apply_config_migrations(cfg)
        self.assertEqual(first, cfg)

    def test_missing_historical_marker_does_not_expand_removed_models(self):
        cfg = self.config_before_refresh()
        cfg["migrations"].pop(HISTORICAL_MARKER)
        before = deepcopy(cfg)
        # These were in the November snapshot and disappeared in December;
        # refreshing must not silently reselect them or erase their overrides.
        ciel_runtime.apply_config_migrations(cfg)
        before["migrations"][HISTORICAL_MARKER] = True
        before["migrations"][MARKER] = True
        for name in ("opencode", "opencode-go"):
            original_choices = before["providers"][name].pop("custom_models")
            actual_choices = cfg["providers"][name].pop("custom_models")
            self.assertEqual(original_choices, actual_choices[: len(original_choices)])
            self.assertIn("private-model", actual_choices)
        self.assertEqual(before, cfg)

    def test_historical_url_move_and_old_removal_contract_stays_unchanged(self):
        cfg = self.config_before_refresh()
        cfg["migrations"].pop(HISTORICAL_MARKER)
        for name, old_url in (
            ("opencode", "https://opencode.ai/zen"),
            ("opencode-go", "https://opencode.ai/zen/go"),
        ):
            cfg["providers"][name]["base_url"] = old_url
            cfg["providers"][name]["current_model"] = "union-alpha"
            cfg["providers"][name]["custom_models"].append("union-alpha")
            cfg["providers"][name]["model_endpoints"]["union-alpha"] = "responses"
        ciel_runtime.apply_config_migrations(cfg)
        self.assertEqual(
            "https://opencode.ai/inference", cfg["providers"]["opencode"]["base_url"]
        )
        self.assertEqual(
            "https://opencode.ai/inference/go",
            cfg["providers"]["opencode-go"]["base_url"],
        )
        self.assertEqual(
            "claude-sonnet-4-6", cfg["providers"]["opencode"]["current_model"]
        )
        self.assertEqual("kimi-k3", cfg["providers"]["opencode-go"]["current_model"])
        for name in ("opencode", "opencode-go"):
            self.assertNotIn("union-alpha", cfg["providers"][name]["custom_models"])
            self.assertNotIn("union-alpha", cfg["providers"][name]["model_endpoints"])

    def test_december_15_refresh_appends_new_models_and_keeps_retired_choices(self):
        cfg = self.config_before_refresh()
        ciel_runtime.apply_config_migrations(cfg)
        cfg["migrations"].pop(REFRESH_MARKER)
        retired = {
            "opencode": ("tinsel-alpha-free", ["gpt-5-nano", "seaglass-alpha-free"]),
            "opencode-go": ("glm-5.2", []),
        }
        added = {
            "opencode": {"gpt-6.3-astra", "qwen3.8-omni-flash", "deepseek-v4.1-flash-fast",
                         "muse-ember-1.1-free", "flint-v1.1-free"},
            "opencode-go": {"deepseek-v4.1-flash-fast", "muse-ember-1.1-free"},
        }
        catalogs = {"opencode": OPENCODE_ZEN_MODEL_PROTOCOLS, "opencode-go": OPENCODE_GO_MODEL_PROTOCOLS}
        for name, (current, extra) in retired.items():
            pcfg = cfg["providers"][name]
            pcfg["current_model"] = current
            pcfg["model_endpoints"] = {current: "chat"}
            kept = [
                model for model in pcfg["custom_models"]
                if ciel_runtime.normalize_model_id(name, model) not in added[name]
            ]
            pcfg["custom_models"] = kept + [model for model in (current, *extra) if model not in kept]
        before = deepcopy(cfg)
        ciel_runtime.apply_config_migrations(cfg)
        self.assertTrue(cfg["migrations"][REFRESH_MARKER])
        for name, (current, extra) in retired.items():
            with self.subTest(provider=name):
                after = cfg["providers"][name]
                old = before["providers"][name]
                self.assertTrue(added[name] <= set(catalogs[name]))
                self.assertEqual(old["custom_models"], after["custom_models"][: len(old["custom_models"])])
                self.assertEqual(
                    [model for model in catalogs[name] if model in added[name]],
                    after["custom_models"][len(old["custom_models"]):],
                )
                self.assertEqual(current, after["current_model"])
                self.assertEqual({current: "chat"}, after["model_endpoints"])
                for key in ("base_url", "api_key", "api_keys", "context_window"):
                    self.assertEqual(old[key], after[key])
                for model in extra:
                    self.assertIn(model, after["custom_models"])
        second = deepcopy(cfg)
        ciel_runtime.apply_config_migrations(cfg)
        self.assertEqual(second, cfg)

    def test_missing_models_initialize_but_invalid_user_value_is_not_overwritten(self):
        cfg = self.config_before_refresh()
        cfg["providers"]["opencode"].pop("custom_models")
        cfg["providers"]["opencode-go"]["custom_models"] = "invalid-user-value"
        ciel_runtime.apply_config_migrations(cfg)
        self.assertEqual(
            list(OPENCODE_ZEN_MODEL_PROTOCOLS),
            cfg["providers"]["opencode"]["custom_models"],
        )
        self.assertEqual(
            "invalid-user-value", cfg["providers"]["opencode-go"]["custom_models"]
        )
