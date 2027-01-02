"""OpenCode's published schema must survive discovery, selection and routing."""

import copy
import unittest
from unittest import mock

import ciel_runtime
from ciel_runtime_support import provider_models
from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.model_catalog_projection import ModelCatalogProjectionServices, project_model_info
from ciel_runtime_support.provider_model_profile import apply_adapter_model_profiles
from ciel_runtime_support.providers.opencode import OpenCodeProviderAdapter
from ciel_runtime_support.providers.opencode_go import OpenCodeGoProviderAdapter
from ciel_runtime_support.providers.opencode_model_catalog import catalog_protocol


class OpenCodeCatalogSchemaTests(unittest.TestCase):
    def setUp(self):
        self.adapter = OpenCodeProviderAdapter()
        self.row = {
            "id": "future-not-a-name-rule",
            "type": "chat",
            "limit": {"context": 1000000, "input": 900000, "output": 128000},
            "api": {"chat-completions": {"base_url": "https://untrusted.invalid"}, "messages": {}},
            "recommended_api": "chat-completions",
        }

    def contract(self, pcfg):
        return ProviderConfig("opencode", "http://127.0.0.1", pcfg["current_model"], options=pcfg)

    def test_nested_limits_projection_preserves_only_valid_schema_fields(self):
        metadata = self.adapter.project_model_metadata(self.row)
        self.assertEqual(1000000, metadata["max_model_len"])
        self.assertEqual(900000, metadata["max_input_tokens"])
        self.assertEqual(128000, metadata["max_output_tokens"])
        self.assertEqual({"chat-completions": {}, "messages": {}}, metadata["api"])
        self.assertNotIn("untrusted", str(metadata))
        for invalid in (True, 0, -1, 1.5, "128000", None):
            with self.subTest(invalid=invalid):
                projected = self.adapter.project_model_metadata({"limit": dict.fromkeys(("context", "input", "output"), invalid)})
                self.assertFalse(any(k in projected for k in ("max_model_len", "max_input_tokens", "max_output_tokens")))

    def test_shared_projection_reuses_adapter_nested_context(self):
        services = ModelCatalogProjectionServices(
            normalize_model_id=lambda _provider, model: model,
            model_context=lambda _raw: None,
            positive_int=lambda value: value if isinstance(value, int) and value > 0 else None,
            project_metadata=self.adapter.project_model_metadata,
        )
        result = project_model_info("opencode", {"data": [self.row]}, services)
        self.assertEqual(1000000, result[self.row["id"]]["max_model_len"])

    def test_multi_api_recommendation_and_advertised_supported_fallback(self):
        self.assertEqual("openai_chat", catalog_protocol(self.row))
        self.assertEqual("anthropic_messages", catalog_protocol({**self.row, "recommended_api": "messages"}))
        self.assertEqual("openai_responses", catalog_protocol({"api": {"interactions": {}, "responses": {}}, "recommended_api": "interactions"}))
        self.assertEqual("google_generative", catalog_protocol({"api": {"generate-content": {}, "interactions": {}}, "recommended_api": "interactions"}))
        self.assertIsNone(catalog_protocol({"api": {"unknown": {}}, "recommended_api": "responses"}))

    def test_profile_keeps_explicit_output_and_uses_cached_protocol(self):
        pcfg = {"current_model": self.row["id"], "max_output_tokens": 32000, "output_tokens_explicit": True,
                "context_window": 65536, "context_window_explicit": True}
        metadata = self.adapter.project_model_metadata(self.row)
        def apply():
            return apply_adapter_model_profiles(self.adapter, lambda: self.contract(pcfg), pcfg, lambda: metadata)
        apply()
        after = copy.deepcopy(pcfg)
        self.assertEqual([], apply())
        self.assertEqual(after, pcfg)
        self.assertEqual(32000, pcfg["max_output_tokens"])
        self.assertEqual(65536, pcfg["context_window"])
        self.assertEqual(1000000, pcfg["max_model_len"])
        self.assertEqual(128000, pcfg["catalog_max_output_tokens"])
        self.assertEqual("openai_chat", self.adapter.select_protocol("anthropic_messages", self.contract(pcfg)))
        override = {**pcfg, "model_endpoints": {self.row["id"]: "messages"}}
        self.assertEqual("anthropic_messages", self.adapter.select_protocol("openai_chat", self.contract(override)))
        request = {"model": self.row["id"], "max_tokens": 999999, "tools": []}
        wire = self.adapter.normalize_request_options_for_protocol(self.contract(pcfg), request, "openai_chat")
        self.assertEqual(128000, wire["max_tokens"])
        self.assertEqual(999999, request["max_tokens"])
        wire = self.adapter.normalize_request_options_for_protocol(self.contract(pcfg), {**request, "model": "unlisted-other-model"}, "openai_chat")
        self.assertEqual(999999, wire["max_tokens"])

    def test_profile_takes_catalog_output_and_restores_the_default_after_it(self):
        for output in (None, 8192, 32000):
            with self.subTest(output=output):
                pcfg = {"current_model": self.row["id"]}
                if output:
                    pcfg["max_output_tokens"] = output
                apply_adapter_model_profiles(self.adapter, lambda: self.contract(pcfg), pcfg, lambda: self.adapter.project_model_metadata(self.row))
                self.assertEqual(128000, pcfg.get("max_output_tokens"))
                self.assertEqual(1000000, pcfg.get("context_window"))
                pcfg["current_model"] = "unlisted-other-model"
                apply_adapter_model_profiles(self.adapter, lambda: self.contract(pcfg), pcfg, lambda: {})
                self.assertNotIn("catalog_max_output_tokens", pcfg)
                self.assertNotIn("max_model_len", pcfg)
                self.assertNotIn("opencode_catalog_protocol", pcfg)
                defaults = self.adapter.default_configuration()
                self.assertEqual(defaults["max_output_tokens"], pcfg.get("max_output_tokens"))
                self.assertEqual(defaults["context_window"], pcfg.get("context_window"))

    def test_legacy_profile_survives_switch_from_catalog_model(self):
        pcfg = {"current_model": self.row["id"]}
        apply_adapter_model_profiles(self.adapter, lambda: self.contract(pcfg), pcfg, lambda: self.adapter.project_model_metadata(self.row))
        pcfg["current_model"] = "union-alpha"
        apply_adapter_model_profiles(self.adapter, lambda: self.contract(pcfg), pcfg, lambda: {})
        self.assertEqual(262144, pcfg["max_model_len"])
        self.assertEqual(131072, pcfg["max_output_tokens"])
        self.assertNotIn("catalog_max_output_tokens", pcfg)

    def test_plan_specific_offline_snapshot_limits_and_routing(self):
        for adapter, model, context, output, protocol in (
            (self.adapter, "qwen3.8-max", 262144, 131072, "openai_chat"),
            (OpenCodeGoProviderAdapter(), "qwen3.8-max", 1000000, 131072, "anthropic_messages"),
            (OpenCodeGoProviderAdapter(), "minimax-m4", 1000000, 262144, "openai_chat"),
            (self.adapter, "subq-savant-1.4-free", 4194304, 4194304, "openai_responses"),
        ):
            with self.subTest(provider=adapter.name, model=model):
                config = ProviderConfig(adapter.name, "http://127.0.0.1", model)
                updates, _ = adapter.catalog_model_configuration(config, {})
                self.assertEqual(context, updates["max_model_len"])
                self.assertEqual(output, updates["catalog_max_output_tokens"])
                self.assertEqual(protocol, adapter.select_protocol("anthropic_messages", config))
                self.assertEqual(min(output, 128000, context // 4), updates["max_output_tokens"])

    def test_non_chat_filter_legacy_and_wrapper_compatibility(self):
        rows = [self.row, "legacy-id", {"id": "legacy-dict"}]
        nonchat = [{"id": kind, "type": kind} for kind in ("embedding", "decision", "image", "video", "realtime", "transcription")]
        for wrapper in ("data", "models", "model"):
            result = self.adapter.select_model_catalog_entries(self.contract({"current_model": "x"}), {wrapper: rows + nonchat, "object": "list"})
            self.assertEqual(rows, result[wrapper])
            self.assertEqual(6, len(result["excluded_models"]))
            self.assertEqual("list", result["object"])
        self.assertEqual(rows, self.adapter.select_model_catalog_entries(self.contract({"current_model": "x"}), rows + nonchat))

    def test_normal_and_public_catalog_queries_apply_same_filter(self):
        response = {"object": "list", "data": [self.row, {"id": "embedding-only", "type": "embedding"}]}
        for public in (False, True):
            with self.subTest(public=public):
                pcfg = dict(self.adapter.configuration_defaults_value)
                pcfg.update(current_model="embedding-only", custom_models=["embedding-only"], api_key="stub-only")
                calls = []
                def fetch(_url, **kwargs):
                    calls.append(kwargs)
                    if public and "authorization" in kwargs["headers"]:
                        raise PermissionError("fixture auth refusal")
                    return response
                with (
                    mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=None),
                    mock.patch.object(ciel_runtime, "write_model_list_cache") as write,
                    mock.patch.object(ciel_runtime, "http_json", side_effect=fetch),
                    mock.patch.object(provider_models.time, "sleep"),
                ):
                    result = ciel_runtime.upstream_model_ids("opencode", pcfg, force_refresh=True)
                self.assertIn(self.row["id"], result)
                self.assertNotIn("embedding-only", result)
                self.assertEqual(1000000, write.call_args.args[3]["model_info"][self.row["id"]]["max_model_len"])
                if public:
                    self.assertNotIn("authorization", calls[-1]["headers"])

    def test_supported_badges_match_actual_protocol_policy(self):
        config = ProviderConfig("opencode", "http://127.0.0.1", "gpt-6.2-sol")
        self.assertEqual("responses", self.adapter.model_panel_badge(config, config.model))
        self.assertTrue(self.adapter.project_router_model_metadata(config, config.model)["router_supported"])
        self.assertFalse(self.adapter.project_router_model_metadata(config, "gemini-4-neon")["router_supported"])


if __name__ == "__main__":
    unittest.main()
