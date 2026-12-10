"""A CielAiRouter quota notice moves the request to the configured model (Andy 2026-12-10)."""
import copy
import io
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from ciel_runtime_support import claude_router as claude
from ciel_runtime_support import fork_model_quota as q
from ciel_runtime_support import transient_retry

import test_router_raw_context_observers as route_fixtures

NOTICE = "\n⚠ Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 76h11m15s.\n"


def sse(*events):
    return b"".join(b"event: " + e["type"].encode() + b"\ndata: " + json.dumps(e).encode() + b"\n\n" for e in events)


def text_answer(text, *, model="gemini", output_tokens=0):
    return sse(
        {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": model,
                                              "content": [], "usage": {"input_tokens": 0, "output_tokens": 0}}},
        {"type": "ping"},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": output_tokens}},
        {"type": "message_stop"},
    )


class Stream(io.BytesIO):
    """A response that hands out small chunks, like a socket."""

    def read1(self, size=-1):
        return self.read(min(size if size and size > 0 else 64, 64))


class ForkModelQuotaTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.registry = q.QuotaRegistry(clock=lambda: self.now)
        self.logs = []
        self.opened = []
        self.fallback = "_Walkie_P1-SAMA"

    def log(self, level, message):
        self.logs.append((level, message))

    def opener(self, answers):
        def open_request(body, model):
            self.opened.append((model, body.get("model")))
            return Stream(answers[model])
        return open_request

    def test_notice_parsing_is_exact(self):
        self.assertEqual(76 * 3600 + 11 * 60 + 15, q.notice_reset_seconds(NOTICE))
        self.assertIsNone(q.notice_reset_seconds("Here is the analysis. " + NOTICE))
        self.assertIsNone(q.notice_reset_seconds("Individual quota reached. Resets soon"))

    def test_a_fork_model_notice_is_retried_on_the_configured_model_and_remembered(self):
        answers = {"_Walkie_P4-5": text_answer(NOTICE), "_Walkie_P1-SAMA": text_answer("Real work.", output_tokens=3)}
        relay = q.screened_open(self.opener(answers), "cielairouter", {"model": "_Walkie_P4-5"},
                                "_Walkie_P4-5", fallback=self.fallback, stream=True, log=self.log, registry=self.registry)
        self.assertIn(b"Real work.", relay.read())
        self.assertEqual([("_Walkie_P4-5", "_Walkie_P4-5"), ("_Walkie_P1-SAMA", "_Walkie_P1-SAMA")], self.opened)
        self.assertTrue(any("fork_model_quota_notice" in m and "action=fallback" in m for _, m in self.logs), self.logs)
        # The next request for that model goes to the configured model at once.
        self.opened.clear()
        relay = q.screened_open(self.opener(answers), "cielairouter", {"model": "_Walkie_P4-5"},
                                "_Walkie_P4-5", fallback=self.fallback, stream=True, log=self.log, registry=self.registry)
        self.assertIn(b"Real work.", relay.read())
        self.assertEqual([("_Walkie_P1-SAMA", "_Walkie_P1-SAMA")], self.opened)
        # After the reset the fork model is used again.
        self.now += 76 * 3600 + 11 * 60 + 16
        self.opened.clear()
        answers["_Walkie_P4-5"] = text_answer("Fork model back.", output_tokens=4)
        relay = q.screened_open(self.opener(answers), "cielairouter", {"model": "_Walkie_P4-5"},
                                "_Walkie_P4-5", fallback=self.fallback, stream=True, log=self.log, registry=self.registry)
        self.assertIn(b"Fork model back.", relay.read())
        self.assertEqual([("_Walkie_P4-5", "_Walkie_P4-5")], self.opened)

    def test_an_ordinary_answer_is_relayed_byte_for_byte(self):
        tool_first = sse(
            {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": []}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t", "name": "Read", "input": {}}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "{}"}},
            {"type": "content_block_stop", "index": 0}, {"type": "message_stop"})
        for raw in (text_answer("Individual quota reached is what the doc says; here is more."), tool_first,
                    text_answer("Normal text answer.", output_tokens=5)):
            with self.subTest(raw=raw[:60]):
                self.opened.clear()
                relay = q.screened_open(self.opener({"_Walkie_P4-5": raw}), "cielairouter",
                                        {"model": "_Walkie_P4-5"}, "_Walkie_P4-5", fallback=self.fallback, stream=True, log=self.log,
                                        registry=self.registry)
                self.assertEqual(raw, relay.read())
                self.assertEqual(1, len(self.opened))
        self.assertIsNone(self.registry.until("cielairouter", "_Walkie_P4-5"))

    def test_the_configured_model_is_opened_unscreened(self):
        raw = text_answer(NOTICE)
        response = Stream(raw)
        relay = q.screened_open(lambda body, model: response, "cielairouter", {"model": "_Walkie_P1-SAMA"},
                                "_Walkie_P1-SAMA", fallback=self.fallback, stream=True, log=self.log,
                                registry=self.registry)
        self.assertIs(response, relay)
        self.assertEqual(raw, relay.read())
        self.assertEqual([], self.logs)
        self.assertIsNone(self.registry.until("cielairouter", "_Walkie_P1-SAMA"))

    def test_other_providers_and_unstreamed_requests_are_not_screened(self):
        raw = text_answer(NOTICE)
        for provider, stream in (("deepseek", True), ("cielairouter", False)):
            with self.subTest(provider=provider, stream=stream):
                relay = q.screened_open(self.opener({"_Walkie_P4-5": raw}), provider,
                                        {"model": "_Walkie_P4-5"}, "_Walkie_P4-5", fallback=self.fallback,
                                        stream=stream, log=self.log, registry=self.registry)
                self.assertEqual(raw, relay.read())


class TransientRetryScopeTests(unittest.TestCase):
    """E2E 2026-12-10: reading the notice commits the first open's retry operation."""

    def open_under_retry(self, answers, opened):
        config = {"gateway_retries": 3}

        def open_request(body, model):
            def open_once():
                opened.append(model)
                response = Stream(answers[model])
                response.status = 200
                response.headers = {"content-type": "text/event-stream"}
                return response
            return transient_retry.open_with_transient_retry(
                open_once, provider="cielairouter", config=config, log=lambda *_a: None, sleep=lambda _s: None)
        return config, open_request

    def test_the_configured_model_opens_in_a_new_operation_of_the_same_request(self):
        answers = {"_Walkie_P4-5": text_answer(NOTICE), "_Walkie_P1-SAMA": text_answer("Done.", output_tokens=2)}
        for scoped in (False, True):
            with self.subTest(scoped=scoped):
                opened = []
                config, open_request = self.open_under_retry(answers, opened)
                kwargs = {"fallback_scope": lambda: transient_retry.request_scope(config, "cielairouter")} if scoped else {}
                with transient_retry.request_scope(config, "cielairouter"):
                    if not scoped:
                        with self.assertRaisesRegex(RuntimeError, "already committed"):
                            q.screened_open(open_request, "cielairouter", {"model": "_Walkie_P4-5"}, "_Walkie_P4-5",
                                            fallback="_Walkie_P1-SAMA", stream=True, log=lambda *_a: None,
                                            registry=q.QuotaRegistry(), **kwargs)
                        continue
                    relay = q.screened_open(open_request, "cielairouter", {"model": "_Walkie_P4-5"}, "_Walkie_P4-5",
                                            fallback="_Walkie_P1-SAMA", stream=True, log=lambda *_a: None,
                                            registry=q.QuotaRegistry(), **kwargs)
                    self.assertIn(b"Done.", relay.read())
                self.assertEqual(["_Walkie_P4-5", "_Walkie_P1-SAMA"], opened)


class RouterFallbackTests(unittest.TestCase):
    """The Claude router hands the configured model's answer to the fork."""

    def run_router(self, request_model, answers):
        opened, relayed, logs = [], [], []
        pcfg = {"current_model": "_Walkie_P1-SAMA"}

        def open_request(_url, body, _headers, _timeout, _provider, _config, model, stream=True):
            opened.append((model, body.get("model"), stream))
            response = Stream(answers[model])
            response.status = 200
            response.headers = {"content-type": "text/event-stream"}
            return response

        def relay(_handler, response, _model, **_kwargs):
            relayed.append(response.read())

        def identity(_provider, _config, request):
            return request

        services = route_fixtures.RawContextObserverTests().claude_services(None, [])
        services = replace(services,
            core=replace(services.core, log=lambda level, message: logs.append((level, message))),
            routing=replace(services.routing, select_protocol=lambda *_a: "anthropic_messages",
                request_policy=lambda *_a: SimpleNamespace(model_alias_strategy=""),
                resolve_model=lambda _p, config, requested: requested or config["current_model"]),
            normalization=route_fixtures.ports(claude.ClaudeRouterNativeNormalization,
                normalize_provider_wire=identity, normalize_thinking=identity,
                normalize_system_roles=identity, cap_body=identity,
                apply_request_options=identity, rehydrate_thinking=identity,
                resolve_tool_models=identity,
                normalize_model_options=lambda _p, _c, request, _m: request,
                strip_internal_metadata=lambda request, **_kw: request),
            transport=route_fixtures.ports(claude.ClaudeRouterTransport,
                provider_endpoint=lambda *_a: "https://gateway.test/v1/messages",
                upstream_query=lambda *_a: "", provider_headers=lambda *_a: {},
                apply_rate_limit=lambda *_a: (0, 0, 0), open_request=open_request,
                request_timeout=lambda _config: 600.0, idle_timeout=lambda _config: 300.0),
            response=route_fixtures.ports(claude.ClaudeRouterResponse,
                rebatch_sse=relay, set_stream_timeout=lambda *_a: None),
            context_recovery=replace(services.context_recovery,
                reject_request=lambda *_a: None, stream_scope=mock.Mock(return_value=None)))
        handler = SimpleNamespace(path="/v1/messages", headers={}, wfile=io.BytesIO(),
                                  send_response=mock.Mock(), send_header=mock.Mock(), end_headers=mock.Mock())
        body = {"model": request_model, "stream": True, "messages": [{"role": "user", "content": "work"}]}
        with mock.patch.object(claude, "anthropic_request_run"), mock.patch.object(
            claude, "open_with_oauth", side_effect=lambda _run, headers, opener: opener(headers)
        ), mock.patch.object(q, "REGISTRY", q.QuotaRegistry()):
            claude.handle_claude_messages_post(services, handler, {}, "cielairouter", pcfg, "/v1/messages",
                                               copy.deepcopy(body))
        return opened, relayed, logs

    def test_fork_model_notice_reaches_the_client_as_the_configured_models_answer(self):
        answers = {"_Walkie_P4-5": text_answer(NOTICE), "_Walkie_P1-SAMA": text_answer("Done.", output_tokens=2)}
        opened, relayed, logs = self.run_router("_Walkie_P4-5", answers)
        self.assertEqual([("_Walkie_P4-5", "_Walkie_P4-5", True), ("_Walkie_P1-SAMA", "_Walkie_P1-SAMA", True)],
                         opened)
        self.assertEqual(1, len(relayed))
        self.assertIn(b"Done.", relayed[0])
        self.assertNotIn(b"Individual quota", relayed[0])
        self.assertTrue(any("fork_model_quota_notice" in m and "fallback=_Walkie_P1-SAMA" in m for _, m in logs),
                        logs)

    def test_main_model_request_is_relayed_as_before(self):
        raw = text_answer("Main answer.", output_tokens=2)
        opened, relayed, logs = self.run_router("_Walkie_P1-SAMA", {"_Walkie_P1-SAMA": raw})
        self.assertEqual([("_Walkie_P1-SAMA", "_Walkie_P1-SAMA", True)], opened)
        self.assertEqual([raw], relayed)
        self.assertFalse(any("fork_model_quota" in m for _, m in logs), logs)


if __name__ == "__main__":
    unittest.main()
