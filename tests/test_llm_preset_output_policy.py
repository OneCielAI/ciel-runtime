"""Preset output provenance must follow the provider configuration policy."""

import copy
import unittest
from unittest import mock

import ciel_runtime


class LlmPresetOutputPolicyTests(unittest.TestCase):
    def config(self, provider="cielairouter", **options):
        config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
        config.update(options)
        return config

    def apply(self, config, preset="long-context-65k", provider="cielairouter"):
        return ciel_runtime.llm_preset_context().apply(
            provider, config, preset, "en", sync_ollama_context=False
        )

    def test_every_preset_preserves_catalog_output_without_claiming_user_origin(self):
        for preset in ciel_runtime.LLM_PRESETS:
            with self.subTest(preset=preset):
                config = self.config(
                    max_output_tokens=128000, catalog_max_output_tokens=128000,
                    context_window=1000000, max_model_len=1000000,
                )
                self.apply(config, preset)
                self.assertEqual(128000, config["max_output_tokens"])
                self.assertNotIn("output_tokens_explicit", config)
                self.assertEqual(preset, config["llm_preset"])

    def test_direct_user_output_mutation_is_preserved_by_preset_and_environment(self):
        config = self.config(catalog_max_output_tokens=128000)
        ciel_runtime.apply_provider_option("cielairouter", config, "max_output_tokens=32000")
        self.apply(config)
        self.assertEqual(32000, config["max_output_tokens"])
        self.assertIs(True, config["output_tokens_explicit"])
        environment = ciel_runtime.apply_common_claude_env("cielairouter", config, {})
        self.assertEqual("32000", environment["CLAUDE_CODE_MAX_OUTPUT_TOKENS"])

    def test_context_preset_is_still_applied(self):
        config = self.config(max_output_tokens=128000, max_model_len=1000000)
        self.apply(config)
        self.assertEqual(65536, config["context_window"])
        self.assertEqual(4096, config["context_reserve_tokens"])

    def test_explicit_user_values_including_old_4096_are_preserved(self):
        for value in (4096, 32000, 128000):
            with self.subTest(value=value):
                config = self.config(
                    max_output_tokens=value, output_tokens_explicit=True,
                    catalog_max_output_tokens=128000,
                )
                self.apply(config)
                self.assertEqual(value, config["max_output_tokens"])
                self.assertIs(True, config["output_tokens_explicit"])

    def test_no_output_or_unknown_legacy_output_is_not_rewritten(self):
        for options in ({}, {"max_output_tokens": 4096},
                        {"max_output_tokens": 128000, "output_tokens_explicit": False}):
            with self.subTest(options=options):
                config = self.config(**options)
                before = {key: config[key] for key in
                          ("max_output_tokens", "output_tokens_explicit") if key in config}
                self.apply(config)
                after = {key: config[key] for key in
                         ("max_output_tokens", "output_tokens_explicit") if key in config}
                self.assertEqual(before, after)

    def test_new_catalog_output_can_replace_nonexplicit_output_after_a_preset(self):
        config = self.config(max_output_tokens=128000, current_model="combo-test")
        self.apply(config)
        with mock.patch.object(ciel_runtime, "cached_current_model_info", return_value={
            "max_model_len": 1000000, "max_output_tokens": 96000,
            "capabilities": {"tool_calling": True, "thinking": True},
        }):
            ciel_runtime.apply_provider_model_profile("cielairouter", config)
        self.assertEqual(96000, config["max_output_tokens"])
        self.assertEqual(96000, config["catalog_max_output_tokens"])
        self.assertNotIn("output_tokens_explicit", config)

    def test_native_claude_output_remains_unset_after_a_preset(self):
        config = self.config(current_model="cc/claude-opus-5-5")
        self.apply(config)
        self.assertNotIn("max_output_tokens", config)
        self.assertNotIn("output_tokens_explicit", config)

    def test_catalog_output_survives_the_claude_environment_projection(self):
        config = self.config(max_output_tokens=128000, catalog_max_output_tokens=128000)
        self.apply(config)
        environment = ciel_runtime.apply_common_claude_env("cielairouter", config, {})
        self.assertEqual("128000", environment["CLAUDE_CODE_MAX_OUTPUT_TOKENS"])
        self.assertEqual(65536, config["context_window"])

    def test_catalog_request_ceiling_still_applies_after_a_preset(self):
        config = self.config(current_model="combo-test", max_output_tokens=128000,
                             catalog_max_output_tokens=96000)
        self.apply(config)
        request = ciel_runtime.apply_provider_adapter_request_policy(
            "cielairouter", config, {"model": "combo-test", "max_tokens": 128000},
            "anthropic_messages",
        )
        self.assertEqual(96000, request["max_tokens"])

    def test_context_setup_preserves_gateway_output_and_provenance(self):
        for mode in ("context-compact", "context-balanced", "context-project", "context-full"):
            for explicit, value in ((None, 128000), (True, 4096), (True, 32000)):
                with self.subTest(mode=mode, explicit=explicit, value=value):
                    config = self.config(max_model_len=1000000, max_output_tokens=value)
                    if explicit is not None:
                        config["output_tokens_explicit"] = explicit
                    runtime_context = ciel_runtime.context_setup_service()
                    expected_window, expected_reserve, _ = runtime_context.mode_values(1000000)[mode]
                    runtime_context.apply("cielairouter", config, mode, "en")
                    self.assertEqual(expected_window, config["context_window"])
                    self.assertEqual(expected_reserve, config["context_reserve_tokens"])
                    self.assertEqual(value, config["max_output_tokens"])
                    self.assertEqual(explicit, config.get("output_tokens_explicit"))
                    environment = ciel_runtime.apply_common_claude_env("cielairouter", config, {})
                    self.assertEqual(str(value), environment["CLAUDE_CODE_MAX_OUTPUT_TOKENS"])

    def test_context_setup_panel_displays_the_preserved_output(self):
        config = self.config(max_output_tokens=128000)
        rows, values = ciel_runtime.context_setup_service().panel_rows(
            "cielairouter", config, "en"
        )
        expected = ciel_runtime.format_context_tokens(128000)
        options = [row for row, value in zip(rows, values) if value.startswith("context-")]
        self.assertTrue(options)
        self.assertTrue(all(expected in row for row in options), options)

    def test_context_setup_does_not_create_native_output_override(self):
        config = self.config(current_model="cc/claude-opus-5-5")
        ciel_runtime.context_setup_service().apply(
            "cielairouter", config, "context-balanced", "en"
        )
        self.assertNotIn("max_output_tokens", config)
        self.assertNotIn("output_tokens_explicit", config)

    def test_context_setup_other_provider_output_defaults_are_unchanged(self):
        config = self.config("tabitoken", max_output_tokens=128000, max_model_len=1000000)
        ciel_runtime.context_setup_service().apply("tabitoken", config, "context-balanced", "en")
        self.assertEqual(4096, config["max_output_tokens"])

    def test_non_gateway_generic_and_ollama_presets_are_unchanged(self):
        for provider in ("tabitoken", "ollama", "ollama-cloud"):
            with self.subTest(provider=provider):
                config = self.config(provider, max_output_tokens=128000)
                self.apply(config, provider=provider)
                self.assertEqual(4096, config["max_output_tokens"])
                self.assertIs(True, config["output_tokens_explicit"])


if __name__ == "__main__":
    unittest.main()
