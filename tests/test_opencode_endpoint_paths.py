"""OpenCode owns its documented API-family endpoints (/anthropic, /openai)."""
import unittest

import ciel_runtime
from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.providers.opencode import OpenCodeProviderAdapter
from ciel_runtime_support.providers.opencode_go import OpenCodeGoProviderAdapter

PLANS = (("opencode", "https://opencode.ai/inference"), ("opencode-go", "https://opencode.ai/inference/go"))
FAMILY_PATHS = (
    ("anthropic_messages", "/anthropic/v1/messages"),
    ("openai_chat", "/openai/v1/chat/completions"),
    ("openai_responses", "/openai/v1/responses"),
    ("models", "/v1/models"),
)


class OpenCodeEndpointPathsTests(unittest.TestCase):
    def test_documented_family_urls_for_both_plans_and_custom_roots(self):
        for name, base in (*PLANS, ("opencode", "https://custom.invalid/root"), ("opencode-go", "https://custom.invalid/go/")):
            cfg = {"base_url": base, "current_model": "kimi-k3"}
            for operation, path in FAMILY_PATHS:
                with self.subTest(provider=name, base=base, operation=operation):
                    self.assertEqual(base.rstrip("/") + path, ciel_runtime.provider_endpoint(name, cfg, operation))

    def test_chat_operation_follows_model_protocol_and_explicit_override(self):
        base = "https://opencode.ai/inference"
        for model, path in (
            ("gpt-6.3-astra", "/openai/v1/responses"),
            ("kimi-k3", "/openai/v1/chat/completions"),
            ("claude-sonnet-5-5", "/anthropic/v1/messages"),
            ("gemini-4-neon", "/anthropic/v1/messages"),
        ):
            with self.subTest(model=model):
                self.assertEqual(base + path, ciel_runtime.provider_endpoint(
                    "opencode", {"base_url": base, "current_model": model}, "chat"))
        cfg = {"base_url": base, "current_model": "kimi-k3", "model_endpoints": {"kimi-k3": "messages"}}
        self.assertEqual(base + "/anthropic/v1/messages", ciel_runtime.provider_endpoint("opencode", cfg, "chat"))

    def test_responses_compact_and_other_providers_unchanged(self):
        self.assertEqual("https://opencode.ai/inference/go/openai/v1/responses",
                         ciel_runtime.provider_endpoint("opencode-go", {"current_model": "gpt-6-luna"}, "openai_responses"))
        self.assertEqual("https://api.deepseek.com/anthropic/v1/messages", ciel_runtime.provider_endpoint(
            "deepseek", {"base_url": "https://api.deepseek.com/anthropic"}, "anthropic_messages"))

    def test_native_compatibility_and_api_key_probe_urls(self):
        for name, base in PLANS:
            with self.subTest(provider=name):
                cfg = {"base_url": base, "current_model": "claude-haiku-5-5", "api_key": "test-only-placeholder"}
                self.assertEqual(base + "/anthropic", ciel_runtime.native_anthropic_base_url(name, cfg))
                url, _body, _headers = ciel_runtime.compatibility_api_key_probe_request(
                    name, cfg, "claude-haiku-5-5",
                    {"model": "claude-haiku-5-5", "max_tokens": 16, "messages": [{"role": "user", "content": "ping"}]})
                self.assertEqual(base + "/anthropic/v1/messages", url)
                cfg["current_model"] = "kimi-k3"
                url, body, _headers = ciel_runtime.compatibility_api_key_probe_request(
                    name, cfg, "kimi-k3",
                    {"model": "kimi-k3", "max_tokens": 16, "messages": [{"role": "user", "content": "ping"}]})
                self.assertEqual(base + "/openai/v1/chat/completions", url)
                self.assertEqual("kimi-k3", body["model"])

    def test_endpoint_probe_report_reaches_family_urls(self):
        seen = []
        policy = ciel_runtime.provider_endpoint_probe_policy()
        policy = type(policy)(policy.projection, type(policy.query)(
            lambda p, c: {}, lambda p, c: {}, lambda url, headers, timeout: seen.append(url) or True))
        for name, base in PLANS:
            with self.subTest(provider=name):
                seen.clear()
                lines = policy.report(name, {"base_url": base, "current_model": "kimi-k3"}, frozenset(), 0.5)
                self.assertEqual([base + "/anthropic/v1/messages", base + "/openai/v1/chat/completions"], seen)
                self.assertIn(base + "/openai/v1/chat/completions", "\n".join(lines))
        seen.clear()
        policy.report("deepseek", {"base_url": "https://api.deepseek.com/anthropic"}, frozenset(), 0.5)
        self.assertEqual("https://api.deepseek.com/anthropic/v1/messages", seen[0])

    def test_catalog_execution_metadata_never_replaces_configured_root(self):
        adapter = OpenCodeProviderAdapter()
        config = ProviderConfig(adapter.name, "https://custom.invalid/proxy", "kimi-k3",
                                options={"opencode_catalog_model": "kimi-k3", "opencode_catalog_card": {
                                    "api": {"chat-completions": {"base_url": "https://untrusted.invalid"}},
                                    "recommended_api": "chat-completions"}})
        self.assertEqual("https://custom.invalid/proxy/openai", adapter.operation_base_url("chat", config))
        go = OpenCodeGoProviderAdapter()
        self.assertEqual("https://opencode.ai/inference/go/anthropic",
                         go.anthropic_base_url(ProviderConfig(go.name, go.base_url, "minimax-m3")))
