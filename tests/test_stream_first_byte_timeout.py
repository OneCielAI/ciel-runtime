"""Before an upstream stream's first byte, the request timeout bounds the wait.

H:/ciel-kimbob 2026-12-08: an sglang provider (request_timeout_ms 600000,
stream_idle_timeout_ms 300000) answered HTTP 200 and then prefilled a
~530,000-token prompt for longer than 300 s. The relay read the socket with the
300 s idle timeout from the start, so every turn ended with
``anthropic_sse_forward_error ... message_start=False ... TimeoutError`` and the
client resent the same prompt, queueing more prefills. The idle timeout applies
between events; the wait for the first event is the request timeout.

Scripted sockets and responses only; no router, provider or session is started.
"""

import copy
import io
import os
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import ciel_runtime
from ciel_runtime_support import claude_router as claude
from ciel_runtime_support.upstream_stream_io import (first_byte_timeout, get_stream_read_timeout,
                                                     iter_lines_until_disconnect)

import test_router_raw_context_observers as route_fixtures
from test_anthropic_stream_integrity import GuardedHandler, ScriptedUpstream, complete_text_stream


class FakeSocket:
    def __init__(self, timeout):
        self.timeout = timeout
        self.history = []

    def gettimeout(self):
        return self.timeout

    def settimeout(self, value):
        self.timeout = value
        self.history.append(value)


class FakeResponse:
    """http.client.HTTPResponse shape: fp.raw._sock carries the socket timeout."""

    def __init__(self, lines, timeout):
        self.sock = FakeSocket(timeout)
        self.fp = SimpleNamespace(raw=SimpleNamespace(_sock=self.sock))
        self.lines = list(lines)
        self.timeouts_at_read = []

    def readline(self):
        self.timeouts_at_read.append(self.sock.timeout)
        return self.lines.pop(0) if self.lines else b""


def set_timeout(response, value):
    response.sock.settimeout(value)


class FirstByteTimeoutValueTests(unittest.TestCase):
    def test_longer_request_timeout_bounds_the_first_byte(self):
        self.assertEqual(600.0, first_byte_timeout(600.0, 300.0))
        self.assertEqual(900, first_byte_timeout(900, 300.0))

    def test_idle_timeout_is_kept_when_not_shorter_or_not_numeric(self):
        sentinel = mock.Mock()
        for request, idle in ((120.0, 300.0), (300.0, 300.0), (None, 300.0), (sentinel, 300.0),
                              (600.0, sentinel), (float("nan"), 300.0)):
            self.assertIs(idle, first_byte_timeout(request, idle), (request, idle))


class IterLinesFirstByteTests(unittest.TestCase):
    def test_first_read_keeps_the_longer_request_timeout_then_idle_applies(self):
        response = FakeResponse([b"event: a\n", b"data: {}\n", b"\n"], timeout=600.0)
        lines = list(iter_lines_until_disconnect(object(), response, 300.0,
                                                 set_timeout=set_timeout, disconnected=lambda _h: False))
        self.assertEqual(3, len(lines))
        self.assertEqual([600.0, 300.0, 300.0, 300.0], response.timeouts_at_read)
        self.assertEqual([600.0, 300.0], response.sock.history)

    def test_without_a_longer_socket_timeout_the_idle_timeout_is_used_throughout(self):
        for initial in (None, 120.0, 300.0):
            response = FakeResponse([b"x\n", b"y\n"], timeout=initial)
            list(iter_lines_until_disconnect(object(), response, 300.0,
                                             set_timeout=set_timeout, disconnected=lambda _h: False))
            self.assertEqual([300.0, 300.0, 300.0], response.timeouts_at_read, initial)

    def test_get_stream_read_timeout_reads_the_response_socket(self):
        self.assertEqual(600.0, get_stream_read_timeout(FakeResponse([], timeout=600.0)))
        self.assertIsNone(get_stream_read_timeout(FakeResponse([], timeout=None)))
        self.assertIsNone(get_stream_read_timeout(object()))


class AnthropicRelayFirstLineTests(unittest.TestCase):
    def relay(self, upstream, keepalive):
        calls = []
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_ANTHROPIC_STREAM_KEEPALIVE_SECONDS": keepalive}), \
                mock.patch.object(ciel_runtime, "router_log"):
            ciel_runtime._rebatch_anthropic_sse_text(
                GuardedHandler(), upstream, "model", word_chunking=False,
                source_body={"messages": [{"role": "user", "content": "hi"}]},
                provider="sglang", on_first_line=lambda: calls.append("first"))
        return calls

    def test_first_line_is_signalled_once_with_and_without_keepalive(self):
        for keepalive in ("0", "1"):
            self.assertEqual(["first"], self.relay(ScriptedUpstream(complete_text_stream()), keepalive), keepalive)

    def test_no_first_line_signal_when_upstream_fails_before_any_byte(self):
        for keepalive in ("0", "1"):
            self.assertEqual([], self.relay(ScriptedUpstream([], TimeoutError("timed out")), keepalive), keepalive)


class ClaudeRouterFirstByteTimeoutTests(unittest.TestCase):
    def test_stream_waits_request_timeout_for_first_byte_then_idle_timeout(self):
        events = []
        body = {"model": "model", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
        handler = SimpleNamespace(path="/v1/messages", headers={}, wfile=io.BytesIO(),
                                  send_response=mock.Mock(), send_header=mock.Mock(), end_headers=mock.Mock())
        response = SimpleNamespace(status=200, headers={"content-type": "text/event-stream"})
        timeouts = []
        seen = {}

        def identity(_provider, _config, request):
            return request

        def relay(_handler, actual_response, _model, **kwargs):
            seen["before_first_line"] = list(timeouts)
            kwargs["on_first_line"]()
            seen["after_first_line"] = list(timeouts)
            self.assertIs(response, actual_response)

        services = route_fixtures.RawContextObserverTests().claude_services(None, events)
        services = replace(services,
            routing=replace(services.routing, select_protocol=lambda *_a: "anthropic_messages",
                request_policy=lambda *_a: SimpleNamespace(model_alias_strategy="")),
            normalization=route_fixtures.ports(claude.ClaudeRouterNativeNormalization,
                normalize_provider_wire=identity, normalize_thinking=identity,
                normalize_system_roles=identity, cap_body=identity,
                apply_request_options=identity, rehydrate_thinking=identity,
                resolve_tool_models=identity,
                normalize_model_options=lambda _p, _c, request, _m: request,
                strip_internal_metadata=lambda request, **_kw: request),
            transport=route_fixtures.ports(claude.ClaudeRouterTransport,
                provider_endpoint=lambda *_a: "http://127.0.0.1:30000/v1/messages",
                upstream_query=lambda *_a: "", provider_headers=lambda *_a: {},
                apply_rate_limit=lambda *_a: (0, 0, 0), open_request=mock.Mock(return_value=response),
                request_timeout=lambda _config: 600.0, idle_timeout=lambda _config: 300.0),
            response=route_fixtures.ports(claude.ClaudeRouterResponse,
                rebatch_sse=mock.Mock(side_effect=relay),
                set_stream_timeout=lambda _resp, value: timeouts.append(value)),
            context_recovery=replace(services.context_recovery,
                reject_request=lambda *_a: None, stream_scope=mock.Mock(return_value=None)))
        with mock.patch.object(claude, "anthropic_request_run"), mock.patch.object(
            claude, "open_with_oauth", side_effect=lambda _run, headers, opener: opener(headers)
        ):
            claude.handle_claude_messages_post(services, handler, {}, "sglang", {}, "/v1/messages",
                                               copy.deepcopy(body))
        services.response.rebatch_sse.assert_called_once()
        self.assertEqual([600.0], seen["before_first_line"])
        self.assertEqual([600.0, 300.0], seen["after_first_line"])


if __name__ == "__main__":
    unittest.main()
