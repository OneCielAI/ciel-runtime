import copy
import unittest
from unittest import mock

import ciel_runtime
from ciel_runtime_support.remote_bridge import REMOTE_BRIDGE_CONFIG_MARKER


class OpenRouterProviderTests(unittest.TestCase):
    def setUp(self):
        with ciel_runtime._API_KEY_ROTATION_LOCK:
            ciel_runtime._API_KEY_ROTATION_CURSOR.clear()

    def openrouter_pcfg(self, **overrides):
        pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["openrouter"])
        pcfg.update(overrides)
        return pcfg

    def openrouter_cfg(self, **overrides):
        return {
            "current_provider": "openrouter",
            "providers": {"openrouter": self.openrouter_pcfg(**overrides)},
        }

    def test_provider_alias_and_label(self):
        self.assertEqual("openrouter", ciel_runtime.normalize_provider("or"))
        self.assertEqual("openrouter", ciel_runtime.normalize_provider("open-router"))
        self.assertEqual("OpenRouter", ciel_runtime.PROVIDER_LABELS["openrouter"])

    def test_default_model_is_nemotron_free(self):
        pcfg = ciel_runtime.DEFAULT_CONFIG["providers"]["openrouter"]
        self.assertEqual("nvidia/nemotron-3-ultra-550b-a55b:free", pcfg["current_model"])
        self.assertFalse(pcfg["native_compat"])
        self.assertEqual("https://openrouter.ai/api/v1", pcfg["base_url"])
        self.assertIn("z-ai/glm-5.3-flash", pcfg["custom_models"])

    def test_glm_flash_supports_openai_and_anthropic_sdk_routes(self):
        pcfg = self.openrouter_pcfg(current_model="z-ai/glm-5.3-flash")
        self.assertEqual(
            "openai_chat",
            ciel_runtime.select_provider_protocol(
                "openrouter", pcfg, "openai_responses", "z-ai/glm-5.3-flash"
            ),
        )
        self.assertEqual(
            "anthropic_messages",
            ciel_runtime.select_provider_protocol(
                "openrouter", pcfg, "anthropic_messages", "z-ai/glm-5.3-flash"
            ),
        )
        self.assertEqual(
            "https://openrouter.ai/api/v1/messages",
            ciel_runtime.join_url(
                ciel_runtime.native_anthropic_base_url("openrouter", pcfg),
                "/v1/messages",
            ),
        )

    def test_glm_flash_official_model_profile(self):
        pcfg = self.openrouter_pcfg(current_model="z-ai/glm-5.3-flash")
        messages = ciel_runtime.apply_provider_model_profile("openrouter", pcfg)
        self.assertEqual(1_310_720, pcfg["context_window"])
        self.assertEqual(1_310_720, pcfg["max_model_len"])
        self.assertEqual(131_072, pcfg["max_output_tokens"])
        self.assertTrue(pcfg["supports_tool_choice"])
        self.assertTrue(pcfg["supports_vision"])
        self.assertEqual("openrouter-glm-5.3-flash-1.3m", pcfg["model_profile"])
        self.assertTrue(any("GLM 5.3 Flash profile applied" in message for message in messages))

    def test_pareto_is_a_default_model_with_its_official_profile(self):
        # stealth/union-alpha ended its testing period (404 pointing at
        # unbiased/pareto); the default catalog carries the successor.
        self.assertNotIn(
            "stealth/union-alpha",
            ciel_runtime.DEFAULT_CONFIG["providers"]["openrouter"]["custom_models"],
        )
        self.assertIn(
            "unbiased/pareto",
            ciel_runtime.DEFAULT_CONFIG["providers"]["openrouter"]["custom_models"],
        )
        pcfg = self.openrouter_pcfg(current_model="unbiased/pareto")
        messages = ciel_runtime.apply_provider_model_profile("openrouter", pcfg)
        self.assertEqual(262_144, pcfg["context_window"])
        self.assertEqual(262_144, pcfg["max_model_len"])
        self.assertEqual(131_072, pcfg["max_output_tokens"])
        self.assertTrue(pcfg["supports_tool_choice"])
        self.assertTrue(pcfg["supports_vision"])
        self.assertEqual("openrouter-pareto-262k", pcfg["model_profile"])
        self.assertTrue(any("Pareto profile applied" in message for message in messages))

    def test_pareto_stays_on_the_documented_chat_completions_route(self):
        pcfg = self.openrouter_pcfg(current_model="unbiased/pareto")
        for operation in ("anthropic_messages", "openai_responses", "openai_chat"):
            with self.subTest(operation=operation):
                self.assertEqual(
                    "openai_chat",
                    ciel_runtime.select_provider_protocol(
                        "openrouter", pcfg, operation, "unbiased/pareto"
                    ),
                )

    def test_migration_swaps_union_alpha_for_pareto_once_without_removing_custom_models(self):
        cfg = {
            "migrations": {},
            "providers": {"openrouter": {"custom_models": ["private/model", "stealth/union-alpha"]}},
        }
        ciel_runtime.apply_config_migrations(cfg)
        ciel_runtime.apply_config_migrations(cfg)
        custom = cfg["providers"]["openrouter"]["custom_models"]
        self.assertIn("private/model", custom)
        self.assertNotIn("stealth/union-alpha", custom)
        self.assertEqual(1, custom.count("unbiased/pareto"))
        self.assertTrue(cfg["migrations"]["openrouter_union_alpha_catalog_20260917"])
        self.assertTrue(cfg["migrations"]["openrouter_pareto_catalog_20260917"])

    def test_migration_adds_pareto_when_union_alpha_was_never_added(self):
        cfg = {
            "migrations": {"openrouter_union_alpha_catalog_20260917": True},
            "providers": {"openrouter": {"custom_models": ["private/model"]}},
        }
        ciel_runtime.apply_config_migrations(cfg)
        custom = cfg["providers"]["openrouter"]["custom_models"]
        self.assertIn("private/model", custom)
        self.assertEqual(1, custom.count("unbiased/pareto"))

    def test_reasoning_effort_is_forwarded_from_codex_metadata(self):
        pcfg = self.openrouter_pcfg(current_model="z-ai/glm-5.3-flash")
        request = ciel_runtime.openai_compatible_chat_request(
            "openrouter",
            "z-ai/glm-5.3-flash",
            {
                "model": "z-ai/glm-5.3-flash",
                "messages": [{"role": "user", "content": "inspect"}],
                "metadata": {"ciel_runtime_reasoning_effort": "low"},
            },
            pcfg,
            stream=True,
        )

        self.assertEqual("low", request["reasoning_effort"])

    def test_anthropic_output_config_effort_reaches_chat(self):
        pcfg = self.openrouter_pcfg(current_model="example/model")
        body = {
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "low"},
            "messages": [{"role": "user", "content": "inspect"}],
        }
        normalized = ciel_runtime.normalize_request_for_provider_wire("openrouter", pcfg, body)
        out = ciel_runtime.openai_compatible_chat_request("openrouter", "example/model", normalized, pcfg)
        self.assertEqual("low", out["reasoning_effort"])
        self.assertNotIn("thinking", out)

    def test_explicit_reasoning_effort_takes_precedence(self):
        pcfg = self.openrouter_pcfg(current_model="z-ai/glm-5.3-flash")
        request = ciel_runtime.openai_compatible_chat_request(
            "openrouter",
            "z-ai/glm-5.3-flash",
            {
                "model": "z-ai/glm-5.3-flash",
                "messages": [{"role": "user", "content": "inspect"}],
                "reasoning_effort": "HIGH",
                "metadata": {"ciel_runtime_reasoning_effort": "low"},
            },
            pcfg,
            stream=True,
        )

        self.assertEqual("high", request["reasoning_effort"])

    def test_remote_request_sampling_is_not_overwritten_by_router_config(self):
        pcfg = self.openrouter_pcfg(
            current_model="z-ai/glm-5.3-flash",
            temperature=1.0,
            top_p=0.1,
        )
        pcfg[REMOTE_BRIDGE_CONFIG_MARKER] = True
        body = {
            "model": "z-ai/glm-5.3-flash",
            "messages": [{"role": "user", "content": "inspect"}],
            "temperature": 0.2,
            "top_p": 0.8,
        }

        normalized = ciel_runtime.apply_provider_request_options(
            "openrouter", pcfg, body
        )
        request = ciel_runtime.openai_compatible_chat_request(
            "openrouter",
            "z-ai/glm-5.3-flash",
            normalized,
            pcfg,
            stream=False,
        )

        self.assertIs(body, normalized)
        self.assertEqual(0.2, request["temperature"])
        self.assertEqual(0.8, request["top_p"])

    def test_migration_swaps_the_retired_stealth_model(self):
        cfg = {
            "migrations": {},
            "providers": {
                "openrouter": {"custom_models": ["private/model", "stealth/ox-alpha"]},
                "nvidia-hosted": {"current_model": "qwen/qwen3-coder-480b-a35b-instruct"},
            },
        }
        ciel_runtime.apply_config_migrations(cfg)
        ciel_runtime.apply_config_migrations(cfg)

        custom = cfg["providers"]["openrouter"]["custom_models"]
        self.assertIn("private/model", custom)
        self.assertNotIn("stealth/ox-alpha", custom)
        self.assertEqual(1, custom.count("z-ai/glm-5.3-flash"))
        self.assertEqual("z-ai/glm-5.3", cfg["providers"]["nvidia-hosted"]["current_model"])
        self.assertTrue(cfg["migrations"]["retired_stealth_and_eol_defaults_20260918"])

    def test_migration_adds_ox_alpha_without_removing_custom_models(self):
        cfg = {
            "migrations": {},
            "providers": {
                "openrouter": {"custom_models": ["private/model"]},
            },
        }
        ciel_runtime.apply_config_migrations(cfg)
        self.assertIn("private/model", cfg["providers"]["openrouter"]["custom_models"])
        self.assertIn("z-ai/glm-5.3-flash", cfg["providers"]["openrouter"]["custom_models"])
        self.assertTrue(cfg["migrations"]["ox_alpha_provider_catalogs_20260823"])

    def test_routes_via_openai_compatible_path(self):
        pcfg = self.openrouter_pcfg()
        self.assertTrue(ciel_runtime.provider_openai_router_enabled("openrouter", pcfg))

    def test_base_url_joins_correctly(self):
        base = ciel_runtime.default_base_url("openrouter")
        self.assertEqual(
            "https://openrouter.ai/api/v1/chat/completions",
            ciel_runtime.join_url(base, "/v1/chat/completions"),
        )
        self.assertEqual(
            "https://openrouter.ai/api/v1/models",
            ciel_runtime.join_url(base, "/v1/models"),
        )

    def test_provider_headers_emit_bearer(self):
        headers = ciel_runtime.provider_headers("openrouter", self.openrouter_pcfg(api_key="sk-or-test"))
        self.assertEqual("Bearer sk-or-test", headers["Authorization"])
        self.assertEqual("sk-or-test", headers["x-api-key"])
        self.assertNotIn("authorization", headers)

    def test_multi_key_round_robin(self):
        pcfg = self.openrouter_pcfg(api_key="", api_keys=["sk-or-one", "sk-or-two"])
        first = ciel_runtime.provider_headers("openrouter", pcfg)
        second = ciel_runtime.provider_headers("openrouter", pcfg)
        third = ciel_runtime.provider_headers("openrouter", pcfg)
        self.assertEqual("Bearer sk-or-one", first["Authorization"])
        self.assertEqual("Bearer sk-or-two", second["Authorization"])
        self.assertEqual("Bearer sk-or-one", third["Authorization"])

    def test_select_provider_api_key_rotates(self):
        pcfg = self.openrouter_pcfg(api_key="", api_keys=["sk-or-one", "sk-or-two"])
        self.assertEqual("sk-or-one", ciel_runtime.select_provider_api_key("openrouter", pcfg))
        self.assertEqual("sk-or-two", ciel_runtime.select_provider_api_key("openrouter", pcfg))
        self.assertEqual("sk-or-one", ciel_runtime.select_provider_api_key("openrouter", pcfg))

    def test_provider_headers_require_openrouter_api_key(self):
        with self.assertRaisesRegex(RuntimeError, "OpenRouter requires"):
            ciel_runtime.provider_headers("openrouter", self.openrouter_pcfg(api_key="", api_keys=[]))

    def test_provider_selectable_in_menu(self):
        rows, values = ciel_runtime.provider_panel_rows(self.openrouter_cfg())
        self.assertIn("openrouter", values)
        self.assertTrue(any("OpenRouter" in row for row in rows))

    def test_provider_options_status_full_parity(self):
        status = ciel_runtime.provider_options_status("openrouter", self.openrouter_pcfg())
        self.assertIn("context_window=262144", status)
        self.assertIn("max_output_tokens=8192", status)
        self.assertIn("temperature=", status)

    def test_provider_options_command_accepts_openrouter(self):
        self.assertIn("openrouter", ciel_runtime.PROVIDER_OPTION_PROVIDERS)
        self.assertIn("openrouter", ciel_runtime.PROVIDER_SAMPLING_OPTION_PROVIDERS)

    def test_env_vars_route_through_router(self):
        env = ciel_runtime.env_vars(self.openrouter_cfg(api_key="sk-or-test"))
        self.assertEqual("openrouter", env["CIEL_RUNTIME_PROVIDER"])
        self.assertEqual(ciel_runtime.ROUTER_BASE, env["ANTHROPIC_BASE_URL"])
        self.assertEqual("sk-or-test", env["ANTHROPIC_AUTH_TOKEN"])
        self.assertNotIn("ANTHROPIC_API_KEY", env)

    def test_launch_requires_api_key(self):
        errors = ciel_runtime.launch_readiness_errors(self.openrouter_cfg(api_key=""))
        self.assertTrue(any("OpenRouter requires" in err for err in errors))

    def test_router_dispatches_to_openai_compatible_forwarder(self):
        cfg = self.openrouter_cfg(api_key="sk-or-test")
        cfg["router_debug_message_preview_chars"] = 0
        handler = object.__new__(ciel_runtime.RouterHandler)
        handler.path = "/v1/messages"
        handler.headers = {"content-length": "2"}
        handler.rfile = mock.Mock()
        handler.rfile.read.return_value = b"{}"
        with (
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "reject_external_router_request", return_value=False),
            mock.patch.object(ciel_runtime, "handle_llm_config_post", return_value=False),
            mock.patch.object(ciel_runtime, "handle_channel_mcp_post", return_value=False),
            mock.patch.object(ciel_runtime, "handle_chat_post", return_value=False),
            mock.patch.object(ciel_runtime, "handle_plan_post", return_value=False),
            mock.patch.object(ciel_runtime, "maybe_handle_plan_mode_tool_choice", return_value=False),
            mock.patch.object(ciel_runtime, "filter_blocked_tools", side_effect=lambda _p, _c, b: b),
            mock.patch.object(ciel_runtime, "write_context_usage"),
            mock.patch.object(ciel_runtime, "maybe_handle_router_debug_request", return_value=False),
            mock.patch.object(ciel_runtime, "maybe_handle_advisor_request", return_value=False),
            mock.patch.object(ciel_runtime, "body_with_pending_channel_messages", side_effect=lambda b: b),
            mock.patch.object(ciel_runtime, "dump_request_for_trace"),
            mock.patch.object(ciel_runtime, "forward_openai_compatible_chat") as forward,
        ):
            handler.do_POST()
        forward.assert_called_once()
        self.assertEqual("openrouter", forward.call_args.args[1])

    def test_openrouter_stream_request_sends_authorization_header(self):
        pcfg = self.openrouter_pcfg(api_key="", api_keys=["sk-or-one", "sk-or-two"])
        captured = {}

        class FakeResponse:
            headers = {}

            def read(self):
                return b""

        def fake_urlopen(req, timeout):
            captured["timeout"] = timeout
            captured["headers"] = dict(req.header_items())
            return FakeResponse()

        body = {"model": "test", "messages": [{"role": "user", "content": "hello"}], "stream": True}
        with (
            mock.patch.object(ciel_runtime.urllib.request, "urlopen", side_effect=fake_urlopen),
            mock.patch.object(ciel_runtime, "set_upstream_stream_read_timeout"),
        ):
            ciel_runtime.open_openai_stream_with_rate_retry(
                "https://openrouter.ai/api/v1/chat/completions",
                body,
                ciel_runtime.provider_headers("openrouter", pcfg),
                7.0,
                "openrouter",
                pcfg,
                "test",
            )

        self.assertEqual(7.0, captured["timeout"])
        self.assertEqual("Bearer sk-or-one", captured["headers"].get("Authorization"))
        self.assertEqual("sk-or-one", captured["headers"].get("X-api-key"))


if __name__ == "__main__":
    unittest.main()
