"""SGLang provider: registration, wire policy, model selection and context discovery."""

import unittest
from unittest import mock

import ciel_runtime
from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.provider_adapters import (
    PROVIDER_ADAPTERS,
    PROVIDER_ALIASES,
    PROVIDER_LABELS,
)
from ciel_runtime_support.provider_compatibility import PROVIDER_COMPATIBILITY


def _config(**options):
    return ProviderConfig(name="sglang", base_url="http://127.0.0.1:30000", model="", options=options)


class SglangProviderTests(unittest.TestCase):
    def setUp(self):
        self.pcfg = dict(ciel_runtime.DEFAULT_CONFIG["providers"]["sglang"])

    def test_registered_with_label_aliases_and_local_default_root(self):
        self.assertIn("sglang", PROVIDER_ADAPTERS.names())
        self.assertEqual("SGLang", PROVIDER_LABELS["sglang"])
        self.assertEqual("sglang", PROVIDER_ALIASES["sgl"])
        self.assertEqual("sglang", ciel_runtime.normalize_provider("sgl"))
        self.assertEqual("http://127.0.0.1:30000", self.pcfg["base_url"])
        self.assertTrue(self.pcfg["native_compat"])
        self.assertEqual("", self.pcfg["current_model"])

    def test_native_messages_by_default_and_chat_fallback(self):
        adapter = PROVIDER_ADAPTERS.create("sglang")
        self.assertEqual(
            "anthropic_messages",
            adapter.select_protocol("anthropic_messages", _config(native_compat=True)),
        )
        self.assertEqual(
            "openai_chat",
            adapter.select_protocol("anthropic_messages", _config(native_compat=False)),
        )
        self.assertTrue(ciel_runtime.provider_native_compat_enabled("sglang", self.pcfg))

    def test_bearer_only_auth_with_placeholder_when_no_key(self):
        adapter = PROVIDER_ADAPTERS.create("sglang")
        self.assertEqual({"authorization": "Bearer not-used"}, dict(adapter.build_headers(_config(), "")))
        self.assertEqual({"authorization": "Bearer secret"}, dict(adapter.build_headers(_config(), "secret")))
        self.assertFalse(adapter.capabilities(_config()).requires_api_key)

    def test_native_base_url_strips_v1_suffix(self):
        self.pcfg["base_url"] = "http://gpu-box:30000/v1"
        self.assertEqual("http://gpu-box:30000", ciel_runtime.native_anthropic_base_url("sglang", self.pcfg))

    def test_system_role_messages_are_hoisted_for_chat_templates(self):
        body = {
            "model": "served",
            "system": "Original system",
            "messages": [
                {"role": "user", "content": "hello"},
                {"role": "system", "content": "Runtime state"},
            ],
        }
        normalized = ciel_runtime.normalize_anthropic_system_role_messages_for_provider("sglang", self.pcfg, body)
        self.assertEqual(["user"], [message["role"] for message in normalized["messages"]])
        self.assertIn("Runtime state", ciel_runtime.anthropic_content_to_text(normalized["system"]))

    def test_single_served_model_is_selected_from_v1_models(self):
        with (
            mock.patch.object(ciel_runtime, "upstream_model_ids", return_value=["qwen4-test"]),
            mock.patch.object(ciel_runtime, "apply_current_model_specs_to_provider", return_value=[]),
            mock.patch.object(ciel_runtime, "apply_recommended_timeout_for_model_context", return_value=[]),
        ):
            selected, lines = ciel_runtime.ensure_current_model_from_provider_list("sglang", self.pcfg)
        self.assertTrue(selected)
        self.assertEqual("qwen4-test", self.pcfg["current_model"])
        self.assertTrue(any("Model auto-selected" in line for line in lines))

    def test_server_context_length_comes_from_model_card(self):
        self.pcfg["current_model"] = "qwen4-test"
        card = {"object": "list", "data": [
            {"id": "qwen4-test", "object": "model", "owned_by": "sglang", "root": "qwen4-test", "max_model_len": 32768}
        ]}
        with mock.patch.object(ciel_runtime, "http_json", return_value=card):
            self.assertEqual(32768, ciel_runtime.upstream_model_context_limit("sglang", self.pcfg))
            self.assertEqual(32768, ciel_runtime.provider_model_context_capacity("sglang", self.pcfg))
            self.assertEqual(32768, ciel_runtime.openai_context_limit_for_budget("sglang", self.pcfg))

    def test_tool_parser_diagnosis_names_sglang_flags(self):
        policy = PROVIDER_COMPATIBILITY.resolve("sglang")
        self.assertIn("--tool-call-parser", policy.failure_diagnosis(400, "tool call parse failed") or "")
        self.assertIsNone(policy.failure_diagnosis(500, "out of memory"))
        self.assertEqual("openai", policy.runtime_model_info_strategy)

    def test_tool_guard_treats_sglang_as_non_native(self):
        import importlib.util
        from pathlib import Path
        path = Path(ciel_runtime.__file__).with_name("ciel-runtime-tool-guard.py")
        spec = importlib.util.spec_from_file_location("ciel_tool_guard_for_sglang_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIn("sglang", module.NON_NATIVE_PROVIDERS)


if __name__ == "__main__":
    unittest.main()
