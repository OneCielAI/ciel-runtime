import copy
import unittest
from unittest import mock

import ciel_runtime


class AlibabaProviderTests(unittest.TestCase):
    def config(self, **overrides):
        config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["alims-intl"])
        config.update(overrides)
        return config

    def token_config(self, **overrides):
        config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["alitoken"])
        config.update(overrides)
        return config

    def test_model_studio_singapore_defaults_match_qwen38_official_limits(self):
        config = self.config()

        self.assertEqual("qwen3.8-max", config["current_model"])
        self.assertEqual("ap-southeast-1", config["region"])
        self.assertEqual(1_000_000, config["context_window"])
        self.assertEqual(1_000_000, config["max_model_len"])
        self.assertEqual(131_072, config["max_output_tokens"])
        self.assertEqual("xhigh", config["effort_level"])
        self.assertIn("qwen3.8-max", config["custom_models"])
        self.assertIn("qwen3.8-max-0902", config["custom_models"])

    def test_token_plan_qwen38_defaults_match_live_catalog_and_model_limits(self):
        config = self.token_config()

        self.assertEqual("qwen3.8-max", config["current_model"])
        self.assertNotIn("qwen3.8-max-0902", config["custom_models"])
        self.assertEqual(1_000_000, config["context_window"])
        self.assertEqual(1_000_000, config["max_model_len"])
        self.assertEqual(131_072, config["max_output_tokens"])
        self.assertEqual(900_000, config["auto_compact_window"])
        self.assertEqual("xhigh", config["effort_level"])
        self.assertTrue(config["explicit_cache"])
        self.assertEqual(4, config["explicit_cache_markers"])
        self.assertEqual(
            "enable",
            config["protocol_headers"]["openai_responses"][
                "x-dashscope-session-cache"
            ],
        )
        self.assertEqual(1, config["responses_stream_truncation_retries"])
        self.assertTrue(
            config["responses_session_cache_requires_previous_response_id"]
        )
        self.assertEqual(24, config["responses_cache_checkpoint_items"])
        self.assertEqual("alims-intl", ciel_runtime.PROVIDER_ALIASES["dashscope-intl"])
        self.assertEqual("alitoken", ciel_runtime.PROVIDER_ALIASES["alibaba-token-plan"])
        self.assertEqual(
            "alitoken-individual",
            ciel_runtime.PROVIDER_ALIASES["alibaba-token-individual"],
        )
        self.assertEqual("ap-southeast-1", config["region"])

    def test_token_plan_november_catalog_and_existing_config(self):
        models = ("qwen4-max", "deepseek-v4.1-flash-1017")
        self.assertTrue(set(models).issubset(self.token_config()["custom_models"]))
        self.assertNotIn("qwen4-max-preview", self.token_config()["custom_models"])
        config = self.token_config()
        self.assertEqual("openai_responses", ciel_runtime.select_provider_protocol(
            "alitoken", config, "openai_responses", "qwen4-max"))
        config["current_model"] = "qwen4-max"
        ciel_runtime.apply_provider_model_profile("alitoken", config)
        self.assertEqual(131_072, config["max_output_tokens"])
        catalog = config["codex_model_catalog"]
        self.assertEqual(983_616, catalog["context_window"])
        self.assertEqual("high", catalog["default_reasoning_level"])
        self.assertEqual(["low", "high", "xhigh"], [row["effort"] for row in catalog["supported_reasoning_levels"]])
        from ciel_runtime_support.providers.alibaba import AlibabaTokenPlanProviderAdapter
        adapter = AlibabaTokenPlanProviderAdapter()
        for requested, expected in (("minimal", "low"), ("medium", "high"), ("max", "xhigh")):
            payload = {"reasoning": {"effort": requested}}
            adapter._normalize_responses(payload, "qwen4-max")
            self.assertEqual(expected, payload["reasoning"]["effort"])
        saved = {"migrations": {"alibaba_singapore_plan_catalog_20260918": True},
                 "providers": {"alitoken": {"current_model": "private", "custom_models": ["private"]}}}
        for _ in range(2):
            ciel_runtime.apply_config_migrations(saved)
        token = saved["providers"]["alitoken"]
        self.assertEqual("private", token["current_model"])
        for model in models:
            self.assertEqual(1, token["custom_models"].count(model))

    def test_token_plan_enables_session_cache_only_on_responses_requests(self):
        config = self.token_config(api_key="sk-test")

        responses = ciel_runtime.provider_headers(
            "alitoken", config, {}, "openai_responses"
        )
        chat = ciel_runtime.provider_headers(
            "alitoken", config, {}, "openai_chat"
        )

        self.assertEqual("enable", responses["x-dashscope-session-cache"])
        self.assertNotIn("x-dashscope-session-cache", chat)

    def test_model_studio_workspace_url_derives_official_anthropic_route(self):
        config = self.config(
            base_url=(
                "https://workspace-id.ap-southeast-1.maas.aliyuncs.com/"
                "compatible-mode/v1"
            )
        )

        self.assertEqual(
            "https://workspace-id.ap-southeast-1.maas.aliyuncs.com/apps/anthropic",
            ciel_runtime.native_anthropic_base_url("alims-intl", config),
        )

    def test_token_plan_uses_responses_for_codex_and_anthropic_for_claude(self):
        config = self.token_config()

        self.assertEqual(
            "openai_responses",
            ciel_runtime.select_provider_protocol(
                "alitoken", config, "openai_responses", "qwen3.8-max"
            ),
        )
        self.assertEqual(
            "anthropic_messages",
            ciel_runtime.select_provider_protocol(
                "alitoken", config, "anthropic_messages", "qwen3.8-max"
            ),
        )
        self.assertEqual(
            "https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic",
            ciel_runtime.native_anthropic_base_url("alitoken", config),
        )
        self.assertEqual(
            "https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1/chat/completions",
            ciel_runtime.provider_endpoint("alitoken", config, "chat"),
        )
        self.assertEqual(
            "https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic/v1/messages",
            ciel_runtime.provider_endpoint("alitoken", config, "anthropic_messages"),
        )
        self.assertEqual(
            10 * 1024 * 1024,
            ciel_runtime.configured_provider_adapter(
                "alitoken", config
            ).responses_request_max_bytes(
                ciel_runtime.provider_contract_config("alitoken", config)
            ),
        )

    def test_kimi_k3_uses_chat_for_codex_and_native_anthropic_for_claude(self):
        config = self.token_config(current_model="kimi-k3")

        self.assertEqual(
            "openai_chat",
            ciel_runtime.select_provider_protocol(
                "alitoken", config, "openai_responses", "kimi-k3"
            ),
        )
        self.assertEqual(
            "anthropic_messages",
            ciel_runtime.select_provider_protocol(
                "alitoken", config, "anthropic_messages", "kimi-k3"
            ),
        )

    def test_kimi_k3_chat_enforces_documented_thinking_contract(self):
        config = self.token_config(current_model="kimi-k3")
        body = {
            "model": "kimi-k3",
            "messages": [{"role": "user", "content": "test"}],
            "enable_thinking": False,
            "preserve_thinking": False,
            "thinking_budget": 8192,
            "reasoning_effort": "low",
            "reasoning": {"effort": "low"},
            "tools": [
                {
                    "type": "function",
                    "function": {"name": "search_tools", "parameters": {}},
                }
            ],
            "tool_choice": "required",
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body, "openai_chat"
        )

        self.assertTrue(normalized["enable_thinking"])
        self.assertNotIn("preserve_thinking", normalized)
        self.assertNotIn("thinking_budget", normalized)
        self.assertNotIn("reasoning_effort", normalized)
        self.assertNotIn("reasoning", normalized)
        self.assertTrue(
            ciel_runtime.provider_supports_tool_choice("alitoken", config, body)
        )
        self.assertEqual(
            "required",
            ciel_runtime.normalize_tool_choice_for_provider(
                "alitoken", config, body
            )["tool_choice"],
        )

    def test_kimi_k3_native_anthropic_preserves_body_except_unsupported_budget(self):
        config = self.token_config(current_model="kimi-k3")
        body = {
            "model": "kimi-k3",
            "max_tokens": 4096,
            "thinking_budget": 8192,
            "messages": [{"role": "user", "content": "test"}],
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body, "anthropic_messages"
        )

        self.assertEqual(4096, normalized["max_tokens"])
        self.assertEqual(body["messages"], normalized["messages"])
        self.assertNotIn("thinking_budget", normalized)

    def test_kimi_k3_profile_uses_official_limits_and_fixed_reasoning_display(self):
        config = self.token_config(current_model="kimi-k3")

        messages = ciel_runtime.apply_provider_model_profile("alitoken", config)

        self.assertEqual(1_048_576, config["context_window"])
        self.assertEqual(1_048_576, config["max_model_len"])
        self.assertEqual(131_072, config["max_output_tokens"])
        self.assertEqual("alibaba-kimi-k3-1m", config["model_profile"])
        self.assertEqual(
            ["xhigh"],
            [
                item["effort"]
                for item in config["codex_model_catalog"]["supported_reasoning_levels"]
            ],
        )
        self.assertIn("provider-managed reasoning", messages[0])
        self.assertTrue(
            ciel_runtime.openai_chat_reasoning_passback_enabled(
                "alitoken", "kimi-k3", config
            )
        )

    def test_kimi_k3_codex_responses_turn_projects_to_chat_without_losing_input(self):
        config = self.token_config(current_model="kimi-k3")
        ciel_runtime.apply_provider_model_profile("alitoken", config)
        responses_body = {
            "model": "kimi-k3",
            "input": [
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": "hello"}],
                }
            ],
            "reasoning": {"effort": "low"},
        }

        anthropic_body = ciel_runtime.openai_responses_to_anthropic_messages(
            responses_body, "kimi-k3"
        )
        wire_body = ciel_runtime.normalize_request_for_provider_wire(
            "alitoken", config, anthropic_body
        )
        request = ciel_runtime.openai_compatible_chat_request(
            "alitoken", "kimi-k3", wire_body, config
        )

        self.assertEqual("openai_chat", ciel_runtime.select_provider_protocol(
            "alitoken", config, "openai_responses", "kimi-k3"
        ))
        self.assertEqual("hello", request["messages"][-1]["content"][0]["text"])
        self.assertEqual(131_072, request["max_tokens"])
        self.assertTrue(request["enable_thinking"])
        self.assertNotIn("reasoning_effort", request)

    def test_individual_token_plan_has_separate_endpoint_without_kimi_k3(self):
        config = copy.deepcopy(
            ciel_runtime.DEFAULT_CONFIG["providers"]["alitoken-individual"]
        )

        self.assertEqual(
            "https://coding.dashscope.aliyuncs.com/v1", config["base_url"]
        )
        self.assertEqual("qwen3.8-max", config["current_model"])
        self.assertNotIn("kimi-k3", config["custom_models"])
        self.assertEqual(
            "https://coding.dashscope.aliyuncs.com/apps/anthropic",
            ciel_runtime.native_anthropic_base_url("alitoken-individual", config),
        )
        self.assertEqual(
            "openai_responses",
            ciel_runtime.select_provider_protocol(
                "alitoken-individual",
                config,
                "openai_responses",
                "qwen3.8-max",
            ),
        )
        self.assertIsNone(
            ciel_runtime.configured_provider_adapter(
                "alitoken-individual", config
            ).responses_request_max_bytes(
                ciel_runtime.provider_contract_config("alitoken-individual", config)
            )
        )

    def test_native_anthropic_wire_preserves_qwen38_thinking_and_max_tokens(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "max_tokens": 32768,
            "thinking": {"type": "enabled", "budget_tokens": 16384},
            "messages": [
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "thinking",
                            "thinking": "prior reasoning",
                            "signature": "provider-signature",
                        },
                        {"type": "text", "text": "prior answer"},
                    ],
                },
                {"role": "user", "content": "continue"},
            ],
        }

        profile = ciel_runtime.provider_wire_profile("alitoken", config, body)
        normalized = ciel_runtime.normalize_request_for_provider_wire(
            "alitoken", config, body
        )

        self.assertEqual("anthropic-messages", profile["upstream_format"])
        self.assertEqual("preserve", profile["thinking_policy"])
        self.assertTrue(
            ciel_runtime.preserves_anthropic_thinking_contract(
                "alitoken", config
            )
        )
        self.assertEqual(body["thinking"], normalized["thinking"])
        self.assertEqual(32768, normalized["max_tokens"])
        self.assertNotIn("max_completion_tokens", normalized)
        self.assertEqual(body["messages"], normalized["messages"])
        self.assertIsNot(body["messages"], normalized["messages"])

    def test_openai_chat_wire_keeps_qwen38_chat_normalization(self):
        config = self.token_config(native_compat=False)
        body = {
            "model": "qwen3.8-max",
            "messages": [{"role": "user", "content": "test"}],
            "reasoning_effort": "medium",
            "thinking_budget": 8192,
            "max_tokens": 4096,
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body, "openai_chat"
        )

        self.assertEqual("medium", normalized["reasoning_effort"])
        self.assertNotIn("thinking_budget", normalized)
        self.assertEqual(4096, normalized["max_completion_tokens"])
        self.assertNotIn("max_tokens", normalized)

    def test_both_singapore_endpoints_use_documented_bearer_auth(self):
        config = self.token_config(api_key="test-key")

        for protocol in ("openai_chat", "anthropic_messages"):
            with self.subTest(protocol=protocol):
                headers = ciel_runtime.provider_headers(
                    "alitoken", config, None, protocol
                )
                self.assertEqual("Bearer test-key", headers["authorization"])
                self.assertEqual("2023-06-01", headers["anthropic-version"])

    def test_responses_preserves_and_normalizes_qwen_builtin_tools(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "input": [{"role": "user", "content": "research this"}],
            "enable_thinking": True,
            "reasoning": {"effort": "ultra"},
            "tools": [
                {"type": "web_search_preview"},
                {"type": "t2i_search"},
                {"type": "i2i_search"},
                {"type": "function", "name": "local_tool", "parameters": {}},
            ],
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body
        )

        self.assertEqual("xhigh", normalized["reasoning"]["effort"])
        self.assertNotIn("enable_thinking", normalized)
        self.assertEqual(
            ["web_search", "web_search_image", "image_search", "function"],
            [tool["type"] for tool in normalized["tools"]],
        )
        self.assertNotIn("parallel_tool_calls", normalized)
        self.assertEqual("web_search_preview", body["tools"][0]["type"])

    def test_claude_web_tools_become_qwen_search_without_losing_local_tools(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "messages": [{"role": "system", "content": "stable instructions"}],
            "tools": [
                {"type": "function", "function": {"name": "WebSearch"}},
                {"type": "function", "function": {"name": "WebFetch"}},
                {"type": "function", "function": {"name": "Read"}},
            ],
            "tool_choice": {"type": "function", "function": {"name": "WebSearch"}},
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body
        )

        self.assertTrue(normalized["enable_search"])
        self.assertEqual("max", normalized["search_options"]["search_strategy"])
        self.assertEqual("Read", normalized["tools"][0]["function"]["name"])
        self.assertNotIn("parallel_tool_calls", normalized)
        self.assertEqual("auto", normalized["tool_choice"])
        content = normalized["messages"][0]["content"]
        self.assertEqual({"type": "ephemeral"}, content[0]["cache_control"])
        self.assertEqual("stable instructions", body["messages"][0]["content"])

    def test_thinking_request_removes_forced_tool_choice_but_keeps_tools(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "thinking": {"type": "enabled", "budget_tokens": 4096},
            "tools": [{"name": "compat_echo", "input_schema": {"type": "object"}}],
            "tool_choice": {"type": "tool", "name": "compat_echo"},
        }

        normalized = ciel_runtime.normalize_tool_choice_for_provider(
            "alitoken", config, body
        )

        self.assertNotIn("tool_choice", normalized)
        self.assertEqual(body["tools"], normalized["tools"])

    def test_non_thinking_request_preserves_forced_tool_choice(self):
        config = self.token_config()
        config["effort_level"] = "none"
        body = {
            "model": "qwen3.8-max",
            "tools": [{"name": "compat_echo", "input_schema": {"type": "object"}}],
            "tool_choice": {"type": "tool", "name": "compat_echo"},
        }

        normalized = ciel_runtime.normalize_tool_choice_for_provider(
            "alitoken", config, body
        )

        self.assertEqual(body, normalized)

    def test_explicitly_disabled_thinking_overrides_provider_effort(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "thinking": {"type": "disabled"},
            "tools": [{"name": "compat_echo", "input_schema": {"type": "object"}}],
            "tool_choice": {"type": "tool", "name": "compat_echo"},
        }

        normalized = ciel_runtime.normalize_tool_choice_for_provider(
            "alitoken", config, body
        )

        self.assertEqual(body, normalized)

    def test_provider_default_thinking_removes_forced_tool_choice(self):
        config = self.token_config()
        body = ciel_runtime.compatibility_tool_request("qwen3.8-max")
        normalized = ciel_runtime.normalize_tool_choice_for_provider(
            "alitoken", config, body
        )

        self.assertNotIn("tool_choice", normalized)
        self.assertTrue(normalized["tools"])

    def test_claude_projection_applies_alibaba_policy_after_wire_conversion(self):
        config = self.token_config()
        request = ciel_runtime.openai_compatible_chat_request(
            "alitoken",
            "qwen3.8-max",
            {
                "model": "qwen3.8-max",
                "system": "stable instructions",
                "messages": [{"role": "user", "content": "search"}],
                "tools": [
                    {
                        "name": "WebSearch",
                        "description": "Search the web",
                        "input_schema": {"type": "object", "properties": {}},
                    },
                    {
                        "name": "Read",
                        "description": "Read a file",
                        "input_schema": {"type": "object", "properties": {}},
                    },
                ],
                "max_tokens": 4096,
            },
            config,
            False,
        )

        self.assertTrue(request["enable_search"])
        self.assertEqual("max", request["search_options"]["search_strategy"])
        self.assertEqual("Read", request["tools"][0]["function"]["name"])
        self.assertEqual("xhigh", request["reasoning_effort"])
        self.assertEqual(4096, request["max_completion_tokens"])
        self.assertNotIn("max_tokens", request)
        self.assertEqual(
            {"type": "ephemeral"},
            request["messages"][0]["content"][0]["cache_control"],
        )

    def test_qwen38_reasoning_effort_matches_documented_values(self):
        config = self.token_config()
        expected = {
            "max": "max",
            "high": "high",
            "xhigh": "xhigh",
            "medium": "medium",
            "minimal": "minimal",
            "low": "low",
            "none": "none",
        }

        for supplied, normalized_effort in expected.items():
            with self.subTest(supplied=supplied):
                body = {
                    "model": "qwen3.8-max",
                    "input": [{"role": "user", "content": "test"}],
                    "reasoning": {"effort": supplied},
                    "thinking_budget": 4096,
                }
                normalized = ciel_runtime.apply_provider_adapter_request_policy(
                    "alitoken", config, body
                )
                self.assertEqual(
                    normalized_effort, normalized["reasoning"]["effort"]
                )
                self.assertNotIn("thinking_budget", normalized)

    def test_qwen38_disable_thinking_maps_to_none_reasoning(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "input": [{"role": "user", "content": "test"}],
            "enable_thinking": False,
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body
        )

        self.assertEqual({"effort": "none"}, normalized["reasoning"])
        self.assertNotIn("enable_thinking", normalized)

    def test_qwen38_chat_preserves_explicit_provider_parameters(self):
        config = self.token_config()
        body = {
            "model": "qwen3.8-max",
            "messages": [{"role": "user", "content": "test"}],
            "enable_thinking": True,
            "thinking_budget": 8192,
            "preserve_thinking": False,
            "temperature": 0.4,
            "top_p": 0.8,
            "top_k": 20,
            "parallel_tool_calls": False,
            "tool_stream": True,
            "enable_search": False,
        }

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken", config, body
        )

        for key in (
            "enable_thinking",
            "thinking_budget",
            "preserve_thinking",
            "temperature",
            "top_p",
            "top_k",
            "parallel_tool_calls",
            "tool_stream",
            "enable_search",
        ):
            self.assertEqual(body[key], normalized[key])
        self.assertNotIn("reasoning_effort", normalized)

    def test_qwen38_responses_uses_provider_defaults_when_unspecified(self):
        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alitoken",
            self.token_config(),
            {
                "model": "qwen3.8-max",
                "input": [{"role": "user", "content": "test"}],
            },
        )

        self.assertNotIn("reasoning", normalized)
        self.assertNotIn("parallel_tool_calls", normalized)

    def test_qwen38_profile_exposes_official_codex_catalog_metadata(self):
        config = self.token_config()

        ciel_runtime.apply_provider_model_profile("alitoken", config)
        catalog = config["codex_model_catalog"]

        self.assertEqual(983_616, catalog["context_window"])
        self.assertEqual(95, catalog["effective_context_window_percent"])
        self.assertFalse(catalog["supports_parallel_tool_calls"])
        self.assertEqual(
            ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
            [item["effort"] for item in catalog["supported_reasoning_levels"]],
        )
        self.assertEqual("xhigh", catalog["default_reasoning_level"])

    def test_qwen38_snapshot_uses_same_official_model_profile(self):
        config = self.config(current_model="qwen3.8-max-0902")

        messages = ciel_runtime.apply_provider_model_profile("alims-intl", config)

        self.assertEqual(1_000_000, config["context_window"])
        self.assertEqual(131_072, config["max_output_tokens"])
        self.assertEqual("xhigh", config["effort_level"])
        self.assertIn("Qwen3.8-Max profile applied", messages[0])

    def test_qwen38_preserves_reasoning_content_for_multi_turn_cache(self):
        config = self.token_config()

        self.assertTrue(
            ciel_runtime.openai_chat_reasoning_passback_enabled(
                "alitoken", "qwen3.8-max", config
            )
        )
        messages = ciel_runtime.anthropic_messages_to_openai(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "thinking",
                                "thinking": "retained chain of thought",
                                "signature": "provider-signature",
                            },
                            {"type": "text", "text": "visible answer"},
                        ],
                    }
                ]
            },
            reasoning_passback=True,
        )
        assistant = next(
            message for message in messages if message.get("role") == "assistant"
        )
        self.assertEqual("retained chain of thought", assistant["reasoning_content"])
        self.assertEqual("visible answer", assistant["content"])

    def test_responses_models_expose_claude_server_web_tools(self):
        config = self.token_config()

        blocked = ciel_runtime.resolve_blocked_tools("alitoken", config)
        self.assertNotIn("WebSearch", blocked)
        self.assertNotIn("WebFetch", blocked)
        self.assertFalse(
            ciel_runtime.should_disallow_claude_server_side_web_tools(
                "alitoken", config, False
            )
        )

        qwen37_plus = self.config(current_model="qwen3.7-plus")
        self.assertNotIn("WebSearch", ciel_runtime.resolve_blocked_tools("alims-intl", qwen37_plus))
        self.assertFalse(
            ciel_runtime.should_disallow_claude_server_side_web_tools(
                "alims-intl", qwen37_plus, False
            )
        )

        responses_only = self.config(current_model="qwen3.7-max")
        self.assertIn(
            "WebSearch", ciel_runtime.resolve_blocked_tools("alims-intl", responses_only)
        )

        third_party = self.config(current_model="deepseek-v4-pro")
        self.assertIn("WebSearch", ciel_runtime.resolve_blocked_tools("alims-intl", third_party))
        self.assertTrue(
            ciel_runtime.should_disallow_claude_server_side_web_tools(
                "alims-intl", third_party, False
            )
        )

    def test_model_studio_uses_chat_for_models_without_responses_support(self):
        config = self.config(current_model="deepseek-v4-pro")

        self.assertEqual(
            "openai_chat",
            ciel_runtime.select_provider_protocol(
                "alims-intl", config, "openai_responses", "deepseek-v4-pro"
            ),
        )

    def test_routed_alias_still_selects_responses_for_supported_qwen(self):
        config = self.config(current_model="qwen3.7-max")

        self.assertEqual(
            "openai_responses",
            ciel_runtime.select_provider_protocol(
                "alims-intl",
                config,
                "openai_responses",
                "ciel-runtime-alims-intl-qwen3.7-max",
            ),
        )

    def test_singapore_plan_models_are_declared_and_served_on_the_responses_wire(self):
        # The Singapore plan page lists these on 2026-09-18.
        expected = {
            "qwen3.8-max",
            "qwen3.8-flash",
            "qwen3.7-plus",
            "qwen3.7-max",
            "qwen3.6-flash",
            "deepseek-v4.1-flash",
            "deepseek-v4-pro-0813",
            "deepseek-v4-pro",
            "deepseek-v4-flash-0731",
            "glm-5.3",
            "glm-5.2",
        }
        for provider in ("alims-intl", "alitoken", "alitoken-individual"):
            config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
            self.assertTrue(expected.issubset(set(config["custom_models"])), provider)

        # The media models on the same page are not chat-capable and stay out.
        for provider in ("alims-intl", "alitoken"):
            config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
            models = set(config["custom_models"])
            for media in ("qwen-audio-3.0-asr-flash", "qwen-image-3.0-pro", "wan2.7-image", "happyhorse-1.1-t2v"):
                self.assertNotIn(media, models, provider)

        for provider in ("alims-intl", "alitoken"):
            config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
            config["current_model"] = "qwen3.8-flash"
            self.assertEqual(
                "openai_responses",
                ciel_runtime.select_provider_protocol(
                    provider, config, "openai_responses", "qwen3.8-flash"
                ),
            )
            self.assertEqual(
                "anthropic_messages",
                ciel_runtime.select_provider_protocol(
                    provider, config, "anthropic_messages", "qwen3.8-flash"
                ),
            )

    def test_migration_adds_new_singapore_plan_models_once(self):
        cfg = {
            "migrations": {},
            "providers": {
                "alims-intl": {"custom_models": ["legacy-custom"]},
                "alitoken": {"custom_models": ["private-token-model"]},
                "alitoken-individual": {"custom_models": []},
            },
        }
        ciel_runtime.apply_config_migrations(cfg)
        ciel_runtime.apply_config_migrations(cfg)

        for provider in ("alims-intl", "alitoken", "alitoken-individual"):
            custom = cfg["providers"][provider]["custom_models"]
            for model in (
                "qwen3.8-flash",
                "deepseek-v4.1-flash",
                "deepseek-v4-pro-0813",
                "deepseek-v4-flash-0731",
                "glm-5.3",
            ):
                self.assertEqual(1, custom.count(model), provider)
        self.assertIn("legacy-custom", cfg["providers"]["alims-intl"]["custom_models"])
        self.assertIn("private-token-model", cfg["providers"]["alitoken"]["custom_models"])
        self.assertTrue(cfg["migrations"]["alibaba_singapore_plan_catalog_20260918"])

    def test_alitoken_snapshot_model_is_kept_in_custom_models(self):
        # The token plan advertises deepseek-v4.1-flash-1017 in GET /models,
        # but an older saved catalog can predate it while already selected.
        cfg = {
            "migrations": {},
            "providers": {
                "alitoken": {
                    "current_model": "deepseek-v4.1-flash-1017",
                    "custom_models": ["deepseek-v4.1-flash"],
                }
            },
        }

        ciel_runtime.apply_config_migrations(cfg)
        ciel_runtime.apply_config_migrations(cfg)

        custom = cfg["providers"]["alitoken"]["custom_models"]
        self.assertEqual(1, custom.count("deepseek-v4.1-flash-1017"))
        self.assertIn("deepseek-v4.1-flash", custom)
        self.assertTrue(cfg["migrations"]["alitoken_deepseek_v41_flash_1017_20261019"])

    def test_all_alibaba_catalogs_include_current_provider_models(self):
        expected_coding = {
            "qwen3.7-plus",
            "qwen3.6-plus",
            "MiniMax-M2.5",
            "qwen3-max-2026-01-23",
            "qwen3-coder-plus",
            "glm-4.7",
        }
        for provider in ("alicode", "alicode-intl"):
            config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
            models = set(ciel_runtime.cached_or_configured_model_ids(provider, config))
            self.assertTrue(expected_coding.issubset(models), provider)

        cfg = {
            "migrations": {},
            "providers": {"alims-intl": self.config(custom_models=["legacy-custom"])},
        }
        ciel_runtime.apply_config_migrations(cfg)
        config = cfg["providers"]["alims-intl"]
        with mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=["qwen3.8-max"]):
            self.assertEqual(
                ["qwen3.8-max"],
                ciel_runtime.cached_or_configured_model_ids("alims-intl", config),
            )
        token = self.token_config()
        with mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=None):
            self.assertEqual([], ciel_runtime.cached_or_configured_model_ids("alitoken", token))

    def test_migration_merges_new_models_without_removing_custom_models(self):
        cfg = {
            "migrations": {},
            "providers": {
                "alicode": {"custom_models": ["private-coding-model"]},
                "alicode-intl": {"custom_models": ["qwen3.5-plus"]},
                "alims-intl": {"custom_models": ["legacy-custom"]},
                "alitoken": {"custom_models": ["private-token-model"]},
                "alitoken-individual": {"custom_models": ["private-individual-model"]},
            },
        }

        ciel_runtime.apply_config_migrations(cfg)

        self.assertIn("private-coding-model", cfg["providers"]["alicode"]["custom_models"])
        self.assertIn("qwen3.7-plus", cfg["providers"]["alicode"]["custom_models"])
        self.assertIn("qwen3-coder-plus", cfg["providers"]["alicode-intl"]["custom_models"])
        self.assertIn("legacy-custom", cfg["providers"]["alims-intl"]["custom_models"])
        self.assertIn("qwen3.8-max", cfg["providers"]["alims-intl"]["custom_models"])
        self.assertIn(
            "qwen3.8-max-0902", cfg["providers"]["alims-intl"]["custom_models"]
        )
        self.assertIn("qwen3.7-max", cfg["providers"]["alims-intl"]["custom_models"])
        self.assertIn("kimi-k3", cfg["providers"]["alims-intl"]["custom_models"])
        self.assertIn("private-token-model", cfg["providers"]["alitoken"]["custom_models"])
        self.assertIn("qwen3.8-max", cfg["providers"]["alitoken"]["custom_models"])
        self.assertIn("kimi-k3", cfg["providers"]["alitoken"]["custom_models"])
        self.assertEqual("ap-southeast-1", cfg["providers"]["alitoken"]["region"])
        self.assertTrue(cfg["migrations"]["alibaba_provider_catalogs_20260806"])
        self.assertTrue(cfg["migrations"]["alibaba_qwen38_singapore_20260821"])
        self.assertTrue(cfg["migrations"]["alibaba_qwen38_0902_catalog_20260902"])
        self.assertTrue(cfg["migrations"]["alibaba_kimi_k3_20260831"])
        self.assertTrue(cfg["migrations"]["alibaba_token_plan_singapore_20260806"])
        self.assertTrue(cfg["migrations"]["alibaba_native_anthropic_routes_20260806"])
        self.assertTrue(cfg["migrations"]["alibaba_token_plan_individual_20260806"])
        for provider in (
            "alicode", "alicode-intl", "alims-intl", "alitoken",
            "alitoken-individual",
        ):
            self.assertTrue(cfg["providers"][provider]["native_compat"])

    def test_qwen38_migration_updates_only_untouched_alibaba_defaults(self):
        cfg = {
            "migrations": {},
            "providers": {
                "alims-intl": {
                    "current_model": "qwen3.7-max",
                    "opus_model": "qwen3.7-max",
                    "custom_models": ["private-model"],
                    "context_window": 1_000_000,
                    "max_model_len": 1_000_000,
                    "max_output_tokens": 65_536,
                    "effort_level": "high",
                },
                "alitoken": {
                    "current_model": "qwen3.8-max",
                    "context_window": 1_048_576,
                    "max_model_len": 1_048_576,
                },
                "alitoken-individual": {
                    "current_model": "private-token-model",
                    "context_window": 1_048_576,
                    "max_model_len": 1_048_576,
                },
            },
        }

        ciel_runtime.apply_config_migrations(cfg)

        model_studio = cfg["providers"]["alims-intl"]
        self.assertEqual("qwen3.8-max", model_studio["current_model"])
        self.assertEqual("qwen3.8-max", model_studio["opus_model"])
        self.assertEqual(1_000_000, model_studio["context_window"])
        self.assertEqual(131_072, model_studio["max_output_tokens"])
        self.assertEqual("xhigh", model_studio["effort_level"])
        self.assertEqual("ap-southeast-1", model_studio["region"])
        self.assertIn("private-model", model_studio["custom_models"])
        self.assertIn("qwen3.8-max", model_studio["custom_models"])
        self.assertIn("qwen3.8-max-0902", model_studio["custom_models"])
        self.assertEqual(1_000_000, cfg["providers"]["alitoken"]["context_window"])
        self.assertEqual(1_000_000, cfg["providers"]["alitoken"]["max_model_len"])
        self.assertEqual(
            1_048_576,
            cfg["providers"]["alitoken-individual"]["context_window"],
        )

    def test_preview_model_id_is_preserved_for_models_endpoint_authority(self):
        cfg = {
            "migrations": {},
            "providers": {
                "alitoken": self.token_config(
                    current_model="qwen3.8-max-preview",
                    opus_model="qwen3.8-max-preview",
                    custom_models=["qwen3.8-max-preview", "private-model"],
                )
            },
        }

        ciel_runtime.apply_config_migrations(cfg)
        provider = cfg["providers"]["alitoken"]

        self.assertEqual("qwen3.8-max-preview", provider["current_model"])
        self.assertEqual("qwen3.8-max-preview", provider["opus_model"])
        self.assertEqual("qwen3.8-max-preview", provider["custom_models"][0])
        self.assertIn("private-model", provider["custom_models"])
        self.assertEqual(
            "qwen3.8-max-preview",
            ciel_runtime.upstream_api_model_id(
                "alitoken", "qwen3.8-max-preview"
            ),
        )

    def test_alibaba_models_endpoint_catalog_is_authoritative(self):
        config = self.token_config()
        adapter = ciel_runtime.PROVIDER_ADAPTERS.create("alitoken")

        policy = adapter.model_catalog_policy(
            ciel_runtime.provider_contract_config("alitoken", config)
        )

        self.assertTrue(policy.authoritative_upstream_catalog)

    def test_token_plan_catalog_adds_preview_alias_with_max_model_metadata(self):
        config = self.token_config(
            custom_models=["qwen3.8-max"],
            current_model="qwen3.8-max",
        )
        write_cache = mock.Mock()
        with (
            mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=None),
            mock.patch.object(ciel_runtime, "write_model_list_cache", write_cache),
            mock.patch.object(ciel_runtime, "write_model_registry"),
            mock.patch.object(
                ciel_runtime,
                "http_json",
                return_value={
                    "data": [
                        {
                            "id": "qwen3.8-max",
                            "max_context_length": 1_000_000,
                        }
                    ]
                },
            ),
        ):
            models = ciel_runtime.upstream_model_ids(
                "alitoken", config, force_refresh=True
            )

        self.assertEqual(["qwen3.8-max", "qwen3.8-max-preview"], models)
        metadata = write_cache.call_args.args[3]
        self.assertEqual(
            metadata["model_info"]["qwen3.8-max"],
            metadata["model_info"]["qwen3.8-max-preview"],
        )

    def test_model_studio_catalog_adds_official_0902_snapshot(self):
        config = self.config(api_key="test-key", custom_models=[])
        write_cache = mock.Mock()
        with (
            mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=None),
            mock.patch.object(ciel_runtime, "write_model_list_cache", write_cache),
            mock.patch.object(ciel_runtime, "write_model_registry"),
            mock.patch.object(
                ciel_runtime,
                "http_json",
                return_value={
                    "data": [
                        {
                            "id": "qwen3.8-max",
                            "max_context_length": 1_000_000,
                        }
                    ]
                },
            ),
        ):
            models = ciel_runtime.upstream_model_ids(
                "alims-intl", config, force_refresh=True
            )

        self.assertEqual(["qwen3.8-max", "qwen3.8-max-0902"], models)
        metadata = write_cache.call_args.args[3]
        self.assertEqual(
            metadata["model_info"]["qwen3.8-max"],
            metadata["model_info"]["qwen3.8-max-0902"],
        )

    def test_token_plan_cached_catalog_is_backfilled_with_preview_alias(self):
        config = self.token_config()
        with (
            mock.patch.object(
                ciel_runtime, "read_model_list_cache", return_value=["qwen3.8-max"]
            ),
            mock.patch.object(ciel_runtime, "write_model_list_cache") as write_cache,
        ):
            models = ciel_runtime.upstream_model_ids("alitoken", config)

        self.assertEqual(["qwen3.8-max", "qwen3.8-max-preview"], models)
        write_cache.assert_not_called()

    def test_individual_token_plan_does_not_inherit_responses_alias(self):
        config = copy.deepcopy(
            ciel_runtime.DEFAULT_CONFIG["providers"]["alitoken-individual"]
        )
        with (
            mock.patch.object(ciel_runtime, "read_model_list_cache", return_value=None),
            mock.patch.object(ciel_runtime, "write_model_list_cache"),
            mock.patch.object(ciel_runtime, "write_model_registry"),
            mock.patch.object(
                ciel_runtime,
                "http_json",
                return_value={"data": [{"id": "qwen3.8-max"}]},
            ),
        ):
            models = ciel_runtime.upstream_model_ids(
                "alitoken-individual", config, force_refresh=True
            )

        self.assertEqual(["qwen3.8-max"], models)

    def test_explicit_cache_uses_four_rolling_markers_within_recent_history(self):
        config = self.config()
        original_messages = [
            {"role": "system", "content": "stable system"},
            *[
                {"role": "user" if index % 2 == 0 else "assistant", "content": f"turn {index}"}
                for index in range(30)
            ],
        ]

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alims-intl",
            config,
            {"model": "qwen3.8-max", "messages": original_messages},
        )

        marked = [
            index
            for index, message in enumerate(normalized["messages"])
            if isinstance(message.get("content"), list)
            and any(
                isinstance(block, dict) and block.get("cache_control") == {"type": "ephemeral"}
                for block in message["content"]
            )
        ]
        self.assertEqual([0, 14, 22, 30], marked)
        self.assertEqual("stable system", original_messages[0]["content"])

    def test_explicit_cache_marker_limit_is_configurable_and_bounded(self):
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"turn {index}",
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            }
            for index in range(12)
        ]

        normalized = ciel_runtime.apply_provider_adapter_request_policy(
            "alims-intl",
            self.config(explicit_cache_markers=2),
            {"model": "qwen3.8-max", "messages": messages},
        )

        marked = [
            message
            for message in normalized["messages"]
            if any(
                isinstance(block, dict) and "cache_control" in block
                for block in message["content"]
            )
        ]
        self.assertEqual(2, len(marked))


if __name__ == "__main__":
    unittest.main()


class AlibabaDeepSeekVisionTests(unittest.TestCase):
    def test_deepseek_v41_flash_advertises_image_input_to_codex(self):
        for provider in ("alims-intl", "alitoken", "alitoken-individual"):
            for model in ("deepseek-v4.1-flash", "deepseek-v4.1-flash-1017"):
                with self.subTest(provider=provider, model=model):
                    config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                    config["current_model"] = model

                    messages = ciel_runtime.apply_provider_model_profile(provider, config)

                    self.assertEqual(["text", "image"], config["codex_model_catalog"]["input_modalities"])
                    self.assertTrue(config["codex_model_catalog"]["supports_image_detail_original"])
                    self.assertIn("text and image input", messages[0])

    def test_text_only_deepseek_model_drops_the_previous_image_catalog(self):
        for provider in ("alims-intl", "alitoken"):
            with self.subTest(provider=provider):
                config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                config["current_model"] = "deepseek-v4.1-flash-1017"
                ciel_runtime.apply_provider_model_profile(provider, config)

                config["current_model"] = "deepseek-v4-pro"
                ciel_runtime.apply_provider_model_profile(provider, config)

                self.assertEqual(["text"], config["codex_model_catalog"]["input_modalities"])

    def test_other_models_keep_their_existing_catalog(self):
        config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["alitoken"])

        ciel_runtime.apply_provider_model_profile("alitoken", config)

        self.assertIn("supported_reasoning_levels", config["codex_model_catalog"])
