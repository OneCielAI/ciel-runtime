"""Provider-advertised thinking contracts override historical name guesses."""
import unittest
from copy import deepcopy
from unittest import mock

import ciel_runtime as c
from ciel_runtime_support.ollama_thinking import OllamaThinkingPolicy, ollama_cloud_model_config_updates

MODEL = "deepseek-v4.1-flash:1214"
SPEC = {"levels": ["low", "high", "max"], "allows_disable": True,
        "allows_boolean": False, "default": "high"}


class DiscoveredThinkingTests(unittest.TestCase):
    def options(self, spec=None):
        return {**ollama_cloud_model_config_updates(MODEL, architecture="deepseek_v41",
                    capabilities=["completion", "thinking", "tools", "vision"],
                    thinking_spec=SPEC if spec is None else spec),
                "ollama_model_metadata_model": MODEL, "current_model": MODEL}

    def test_levels_default_and_client_catalog(self):
        o = self.options()
        self.assertEqual(["low", "high", "max"], o["ollama_think_levels"])
        self.assertEqual("high", o["effort_level"])
        self.assertEqual(["text", "image"], o["codex_model_catalog"]["input_modalities"])
        self.assertEqual(["low", "high", "xhigh"], [x["effort"] for x in o["codex_model_catalog"]["supported_reasoning_levels"]])
        self.assertIn("max_effort", o["claude_code_supported_capabilities"])

    def test_wire_levels_and_disable(self):
        o = self.options()
        for effort, expected in (("low", "low"), ("medium", "high"), ("high", "high"),
                                  ("xhigh", "max"), ("max", "max"), ("none", False)):
            with self.subTest(effort=effort):
                body = {"messages": [{"role": "user", "content": "hello"}], "output_config": {"effort": effort}}
                with mock.patch.object(c, "write_context_usage"):
                    wire = c.ollama_chat_request(MODEL, body, o, stream=False, provider="ollama-cloud")
                self.assertEqual(expected, wire["think"])
        self.assertEqual("high", OllamaThinkingPolicy().value(o, MODEL, {}))
        self.assertIs(False, OllamaThinkingPolicy().value(o, MODEL, {"thinking": {"type": "disabled"}}))

    def test_contract_wins_over_older_deepseek_architecture_rule(self):
        o = self.options()
        o["ollama_model_architecture"] = "deepseek4"
        self.assertEqual("low", OllamaThinkingPolicy().value(o, MODEL, {"output_config": {"effort": "low"}}))

    def test_contract_is_model_scoped(self):
        o = self.options()
        o["ollama_model_metadata_model"] = "other-model"
        self.assertIsNone(OllamaThinkingPolicy().value(o, MODEL, {}))

    def test_boolean_and_mixed_defaults(self):
        for default in (False, True):
            spec = {"levels": [], "allows_disable": True, "allows_boolean": True, "default": default}
            o = self.options(spec)
            self.assertIs(default, OllamaThinkingPolicy().value(o, MODEL, {}))
            self.assertEqual([], o["ollama_think_levels"])
        mixed = {**SPEC, "allows_boolean": True, "default": True}
        o = self.options(mixed)
        self.assertIs(True, OllamaThinkingPolicy().value(o, MODEL, {}))
        self.assertEqual("low", OllamaThinkingPolicy().value(o, MODEL, {"output_config": {"effort": "low"}}))

    def test_always_on_uses_minimum_not_false(self):
        o = self.options({**SPEC, "allows_disable": False})
        self.assertEqual("low", OllamaThinkingPolicy().value(o, MODEL, {"thinking": {"type": "disabled"}}))

    def test_explicit_boolean_override(self):
        o = self.options()
        o.update(think=False, think_explicit=True)
        self.assertIs(False, OllamaThinkingPolicy().value(o, MODEL, {}))
        self.assertEqual("max", OllamaThinkingPolicy().value(o, MODEL, {"output_config": {"effort": "max"}}))

    def test_show_parser_and_sync(self):
        response = {"capabilities": ["completion", "thinking", "tools", "vision"],
                    "model_info": {"general.architecture": "deepseek_v41", "deepseek_v41.context_length": 1048576},
                    "thinking": {"values": [False, "low", "high", "max"], "default": "high"}}
        with mock.patch.object(c, "post_json", return_value=response):
            specs = c.fetch_ollama_api_model_specs("ollama-cloud", {"base_url": "http://127.0.0.1:9"}, MODEL)
        self.assertEqual(SPEC, specs["thinking"])
        cfg = {"current_model": MODEL, "num_ctx_max": 786432, "llm_preset": "long-context-768k",
               "think": False, "think_explicit": True}
        with mock.patch.object(c, "fetch_ollama_api_model_specs", return_value=specs):
            c.sync_ollama_library_context_limit("ollama-cloud", cfg, MODEL)
        self.assertEqual(SPEC, cfg["ollama_thinking_spec"])
        self.assertEqual(1048576, cfg["model_context_max"])
        self.assertEqual(786432, cfg["num_ctx_max"])
        self.assertIs(False, cfg["think"])

    def test_offline_registration_and_nondestructive_migration(self):
        self.assertIn(MODEL + "-cloud", c.DEFAULT_CONFIG["providers"]["ollama-cloud"]["custom_models"])
        cfg = {"providers": {}}
        c.apply_config_migrations(cfg)
        cfg["migrations"].pop("ollama_cloud_deepseek_v41_flash_1214_20261216")
        cfg["providers"]["ollama-cloud"] = {"current_model": "keep", "custom_models": ["private"],
                                               "num_ctx_max": 65536, "effort_level": "max"}
        old = deepcopy(cfg["providers"]["ollama-cloud"])
        c.apply_config_migrations(cfg)
        old["custom_models"].append(MODEL + "-cloud")
        self.assertEqual(old, cfg["providers"]["ollama-cloud"])
        first = deepcopy(cfg)
        c.apply_config_migrations(cfg)
        self.assertEqual(first, cfg)
