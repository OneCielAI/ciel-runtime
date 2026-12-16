"""640K (655,360) and 768K (786,432) presets sit between 512K and 1M on every surface."""
import unittest
from unittest import mock

import ciel_runtime

PRESETS = (("long-context-640k", 655360, "640K"), ("long-context-768k", 786432, "768K"))


class IntermediateContextPresetTests(unittest.TestCase):
    def test_sizes_are_multiples_of_eight_and_eight_k(self):
        for preset_id, tokens, _label in PRESETS:
            with self.subTest(preset=preset_id):
                self.assertEqual(0, tokens % 8)
                self.assertEqual(0, tokens % 16)
                self.assertEqual(0, tokens % 65536)
                self.assertEqual(0, tokens % 8192)

    def test_catalog_order_aliases_and_labels(self):
        order = list(ciel_runtime.LLM_PRESETS)
        self.assertLess(order.index("long-context-512k"), order.index("long-context-640k"))
        self.assertLess(order.index("long-context-640k"), order.index("long-context-768k"))
        self.assertLess(order.index("long-context-768k"), order.index("million-context-1m"))
        for preset_id, _tokens, label in PRESETS:
            for alias in (label.lower(), "long-" + label.lower(), "context-" + label.lower(), preset_id):
                with self.subTest(alias=alias):
                    self.assertEqual(preset_id, ciel_runtime.resolve_llm_preset_id(alias))
            for lang in ("en", "ko", "ja", "zh"):
                self.assertIn(label, ciel_runtime.llm_preset_text(preset_id, lang)[0])
            self.assertIn(preset_id, ciel_runtime.CONTEXT_HEAVY_PRESETS)

    def test_standard_and_vllm_apply_exact_context(self):
        for provider in ("vllm", "openrouter"):
            for preset_id, tokens, label in PRESETS:
                with self.subTest(provider=provider, preset=preset_id):
                    pcfg = dict(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                    pcfg["max_model_len"] = 1048576
                    with mock.patch.object(ciel_runtime, "upstream_model_context_limit", return_value=None):
                        lines = ciel_runtime.apply_llm_preset_to_provider(provider, pcfg, preset_id, "en")
                    self.assertEqual(tokens, pcfg["context_window"])
                    self.assertEqual(16384, pcfg["context_reserve_tokens"])
                    self.assertEqual(preset_id, pcfg["llm_preset"])
                    self.assertTrue(any(f"Long context {label}" in line for line in lines))

    def test_ollama_auto_range_tops_at_exact_context(self):
        for preset_id, tokens, _label in PRESETS:
            with self.subTest(preset=preset_id):
                pcfg = dict(ciel_runtime.DEFAULT_CONFIG["providers"]["ollama-cloud"])
                pcfg["current_model"] = "custom-ctx-model"
                ciel_runtime.apply_llm_preset_to_provider("ollama-cloud", pcfg, preset_id, "en", sync_ollama_context=False)
                self.assertEqual("auto", str(pcfg["num_ctx"]))
                self.assertEqual(262144, pcfg["num_ctx_min"])
                self.assertEqual(tokens, pcfg["num_ctx_max"])

    def test_small_model_capacity_still_caps_like_512k_and_1m(self):
        for preset_id in ("long-context-512k", "long-context-640k", "long-context-768k", "million-context-1m"):
            with self.subTest(preset=preset_id):
                pcfg = dict(ciel_runtime.DEFAULT_CONFIG["providers"]["nvidia-hosted"])
                with mock.patch.object(ciel_runtime, "upstream_model_context_limit", return_value=None):
                    lines = ciel_runtime.apply_llm_preset_to_provider("nvidia-hosted", pcfg, preset_id, "en")
                self.assertEqual(65536, pcfg["context_window"])
                self.assertTrue(any("capped to selected model limit" in line for line in lines))

    def test_inference_and_recommendation_pick_the_nearest_lower_preset(self):
        for context, expected in ((655360, "long-context-640k"), (700000, "long-context-640k"),
                                  (786432, "long-context-768k"), (999999, "long-context-768k"),
                                  (524288, "long-context-512k"), (1048576, "million-context-1m")):
            with self.subTest(context=context):
                pcfg = {"context_window": context, "max_output_tokens": 8192}
                self.assertEqual(expected, ciel_runtime.infer_preset_id_from_options("vllm", pcfg))
        self.assertEqual(786432, ciel_runtime.required_context_for_preset("long-context-768k", "vllm"))
        self.assertEqual(655360, ciel_runtime.required_context_for_preset("long-context-640k", "vllm"))

    def test_live_runtime_action_applies_and_restores(self):
        cfg = {"language": "ko", "current_provider": "opencode", "providers": {"opencode": {
            "current_model": "gpt-6.3-astra", "context_window": 65536, "context_reserve_tokens": 2048,
            "max_output_tokens": 32000, "request_timeout_ms": 300000, "max_model_len": 1050000}}}
        with mock.patch.object(ciel_runtime, "load_config", lambda: cfg), \
                mock.patch.object(ciel_runtime, "save_config"), mock.patch.object(ciel_runtime, "clear_model_cache"):
            _lines, changed = ciel_runtime.handle_live_llm_options_action("768k")
            self.assertTrue(changed)
            self.assertEqual(786432, cfg["providers"]["opencode"]["context_window"])
            self.assertEqual("long-context-768k", cfg["providers"]["opencode"]["llm_preset"])
            _lines, changed = ciel_runtime.handle_live_llm_options_action("restore")
        self.assertTrue(changed)
        self.assertEqual(65536, cfg["providers"]["opencode"]["context_window"])
