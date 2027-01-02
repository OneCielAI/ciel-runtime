"""Model-list limits reach the launch settings; typed values stay."""
import copy
import io
import json
import unittest
import urllib.error
import urllib.request
from unittest import mock

import ciel_runtime
from ciel_runtime_support.model_cache_lifecycle import ModelCacheLifecyclePorts, ModelCacheLifecycleService
from ciel_runtime_support.model_limits import model_limit_updates
from ciel_runtime_support.provider_context import cap_output_settings
from ciel_runtime_support.upstream_retry import _with_output_limit_fallback


def updates(options=None, *, context=None, declared=None, default_context=32768, default_output=4096):
    return model_limit_updates(options or {}, model_context=context, declared_output=declared,
                               default_context=default_context, default_output=default_output)


class ModelLimitTests(unittest.TestCase):
    def test_a_large_window_takes_a_large_output(self):
        result = updates({"context_window": 32768, "max_output_tokens": 4096}, context=872000)
        self.assertEqual((872000, 128000), (result["context_window"], result["max_output_tokens"]))
        # A refusal of the raised value resends the previous one.
        self.assertEqual(4096, result["catalog_output_fallback_tokens"])
        self.assertEqual(64000, updates(context=500000)["max_output_tokens"])
        # At or below 256K the provider default stays when the list states no limit.
        self.assertNotIn("max_output_tokens", updates(context=200000))

    def test_the_stated_output_limit_wins_within_the_window(self):
        self.assertEqual(65536, updates(context=872000, declared=65536)["max_output_tokens"])
        self.assertEqual(128000, updates(context=1000000, declared=384000)["max_output_tokens"])
        self.assertEqual(50000, updates(context=200000, declared=64000)["max_output_tokens"])
        self.assertEqual(8192, updates(context=32768, declared=32768)["max_output_tokens"])

    def test_typed_values_stay_and_are_lowered_only_past_the_model(self):
        typed = {"context_window": 800000, "max_output_tokens": 127000, "output_tokens_explicit": True}
        result = updates(typed, context=1048576, declared=128000)
        self.assertEqual(800000, result["context_window"])
        self.assertNotIn("max_output_tokens", result)
        self.assertEqual(86272, updates({"context_window": 500000}, context=86272)["context_window"])
        marked = {"context_window": 262144, "context_window_explicit": True}
        self.assertEqual(262144, updates(marked, context=1048576)["context_window"])
        # A provider default or preset size is not a choice.
        self.assertEqual(1048576, updates({"context_window": 262144}, context=1048576)["context_window"])

    def test_a_previous_model_catalog_value_does_not_carry_over(self):
        pcfg = {"context_window": 900000, "catalog_context_window": 900000,
                "max_output_tokens": 128000, "model_output_default": 128000}
        result = updates(pcfg)
        self.assertEqual((32768, 4096), (result["context_window"], result["max_output_tokens"]))
        self.assertEqual(1048576, updates(pcfg, context=1048576)["context_window"])

    def test_a_stated_limit_replaces_the_small_window_ratio(self):
        policy = ciel_runtime.provider_context_policy("vllm", {})
        helpers = {"positive_int": ciel_runtime.positive_int, "format_context": str}
        stated = {"max_output_tokens": 50000, "catalog_max_output_tokens": 64000}
        self.assertEqual([], cap_output_settings(stated, policy, 200000, **helpers))
        self.assertEqual(50000, stated["max_output_tokens"])

    def test_every_standard_provider_applies_the_list_limits(self):
        info = {"max_model_len": 872000}
        for provider in ("vllm", "sglang", "openrouter", "deepseek", "kimi", "fireworks"):
            with self.subTest(provider=provider):
                pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                pcfg["current_model"] = "fixture-model"
                with mock.patch.object(ciel_runtime, "cached_current_model_info", return_value=dict(info)):
                    ciel_runtime.apply_provider_model_profile(provider, pcfg)
                self.assertEqual(872000, pcfg["context_window"])
                self.assertEqual(128000, pcfg["max_output_tokens"])
                self.assertTrue(
                    ciel_runtime.provider_model_catalog_policy(provider, pcfg).reapply_catalog_profile_at_launch
                )

    def test_list_fields_become_limits(self):
        row = {"id": "m", "context_window": 500000, "max_completion_tokens": 131072}
        info = ciel_runtime.model_info_from_response("openrouter", {"data": [row]})["m"]
        self.assertEqual((500000, 131072), (info["max_model_len"], info["max_output_tokens"]))
        nested = {"id": "n", "context_length": 1048576, "top_provider": {"max_completion_tokens": 65536}}
        info = ciel_runtime.model_info_from_response("openrouter", {"data": [nested]})["n"]
        self.assertEqual(65536, info["max_output_tokens"])

    def test_a_style_preset_does_not_shrink_the_model_limits(self):
        pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["openrouter"])
        pcfg.update(current_model="fixture-model", max_model_len=872000, catalog_max_output_tokens=128000)
        ciel_runtime.apply_llm_preset_to_provider("openrouter", pcfg, "balanced")
        self.assertEqual((872000, 128000), (pcfg["context_window"], pcfg["max_output_tokens"]))
        self.assertNotIn("context_window_explicit", pcfg)
        ciel_runtime.apply_llm_preset_to_provider("openrouter", pcfg, "long-context-256k")
        self.assertEqual(262144, pcfg["context_window"])
        self.assertTrue(pcfg["context_window_explicit"])

    def test_a_preset_keeps_a_typed_output_where_it_does_not_write_one(self):
        pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["cielairouter"])
        pcfg.update(current_model="fixture-model", max_model_len=872000, catalog_max_output_tokens=128000,
                    max_output_tokens=40000, output_tokens_explicit=True)
        ciel_runtime.apply_llm_preset_to_provider("cielairouter", pcfg, "balanced")
        self.assertEqual((40000, True), (pcfg["max_output_tokens"], pcfg["output_tokens_explicit"]))

    def test_unsetting_the_context_size_drops_the_typed_mark(self):
        for provider in ("vllm", "ollama"):
            with self.subTest(provider=provider):
                pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                apply = ciel_runtime.apply_ollama_option if provider == "ollama" else None
                if apply:
                    apply(pcfg, "context_window=65536")
                    apply(pcfg, "unset:context_window")
                else:
                    ciel_runtime.apply_provider_option(provider, pcfg, "context_window=65536")
                    ciel_runtime.apply_provider_option(provider, pcfg, "unset:context_window")
                self.assertNotIn("context_window", pcfg)
                self.assertNotIn("context_window_explicit", pcfg)

    def test_a_model_measured_below_one_million_gets_no_1m_suffix(self):
        pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["cielairouter"])
        pcfg["current_model"] = "fixture-combo[1m]"
        alias = "ciel-runtime-cielairouter-fixture-combo"
        project = ciel_runtime.claude_code_context_model_alias
        with mock.patch.object(ciel_runtime, "context_limit_for_status", return_value=872000):
            pcfg.update(context_window=872000)
            self.assertNotIn("[1m]", project("cielairouter", pcfg, alias))

    def test_a_launch_asks_the_gateway_for_the_model_list_again(self):
        asked = []

        def fetch(provider, config, force_refresh=False):
            asked.append((provider, force_refresh))
            if provider == "down":
                raise OSError("refused")
            return []

        service = ModelCacheLifecycleService(ModelCacheLifecyclePorts(
            invalidate_config=lambda: None, artifact_paths=lambda: (),
            read_list_cache=lambda *_: ["m"], read_registry_models=lambda *_: None,
            upstream_model_ids=fetch, catalog_model_ids=lambda *_: [],
            normalize_model_id=lambda _provider, model: model, unique_model_ids=lambda _provider, ids: ids,
            sorted_model_ids=lambda ids: ids, log=lambda *_: None,
            refreshes_catalog=lambda provider, _config: provider != "static",
        ))
        for provider in ("cielairouter", "static", "down"):
            service.ensure_for_launch(provider, {})
        # A failed request keeps the stored list and the launch goes on.
        self.assertEqual([("cielairouter", True), ("down", True)], asked)

    def test_a_refused_raised_output_is_resent_once_with_the_previous_value(self):
        body = json.dumps({"max_tokens": 128000, "thinking": {"budget_tokens": 100000}}).encode()
        request = urllib.request.Request("http://127.0.0.1:9/v1/messages", data=body, method="POST")
        sent = []

        def open_once():
            sent.append(json.loads(request.data))
            if len(sent) == 1:
                raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b"max_tokens"))
            return "ok"

        attempt = _with_output_limit_fallback(
            open_once, "vllm", request, {"catalog_output_fallback_tokens": 65536}, lambda *_: None)
        self.assertEqual("ok", attempt())
        self.assertEqual([128000, 65536], [payload["max_tokens"] for payload in sent])
        self.assertEqual(65535, sent[1]["thinking"]["budget_tokens"])
        # Without a raised value the refusal is passed through untouched.
        self.assertIs(open_once, _with_output_limit_fallback(open_once, "vllm", request, {}, lambda *_: None))


if __name__ == "__main__":
    unittest.main()
