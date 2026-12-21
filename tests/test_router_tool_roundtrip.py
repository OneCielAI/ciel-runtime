"""Client declarations survive upstream tool renaming (OpenCode, 2026-12-20)."""
import copy
import io
import json
import unittest
from dataclasses import fields, replace
from types import SimpleNamespace
from unittest.mock import Mock

import ciel_runtime as runtime
from ciel_runtime_support.claude_router import ClaudeRouter
from ciel_runtime_support.remote_bridge import REMOTE_BRIDGE_CONTEXT_ATTRIBUTE
from ciel_runtime_support.tool_response_names import client_tool_body, client_tool_name, restore_message_tool_names


TOOLS = [
    {"name": "Bash", "input_schema": {"type": "object", "properties": {"command": {"type": "string"}},
                                       "required": ["command"]}},
    {"name": "Read", "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}},
                                       "required": ["file_path"]}},
]
CALLS = [("read", {"file_path": "a.txt"}), ("bash", {"command": "echo hi"})]


def frames():
    events = [{"type": "message_start", "message": {"id": "msg", "role": "assistant", "content": [], "model": "m"}}]
    for i, (name, args) in enumerate(CALLS):
        events.extend([
            {"type": "content_block_start", "index": i,
             "content_block": {"type": "tool_use", "id": f"toolu_{i}", "name": name, "input": {}}},
            {"type": "content_block_delta", "index": i,
             "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)}},
            {"type": "content_block_stop", "index": i},
        ])
    events.extend([{"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 5}},
                   {"type": "message_stop"}])
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def handler(remote=False):
    value = SimpleNamespace(path="/v1/messages", headers={}, wfile=io.BytesIO(),
                            send_response=Mock(), send_header=Mock(), end_headers=Mock())
    if remote:
        setattr(value, REMOTE_BRIDGE_CONTEXT_ATTRIBUTE, True)
    return value


class RouterToolRoundtripTests(unittest.TestCase):
    def route(self, provider, *, protocol="anthropic_messages", stream=True, remote=False,
              headers=None, pending_injector=None):
        pcfg = copy.deepcopy(runtime.DEFAULT_CONFIG["providers"][provider])
        pcfg.update(api_key="stub-key", current_model="claude-sonnet-4-6", stream_enabled=stream)
        body = {"model": "claude-sonnet-4-6", "tools": copy.deepcopy(TOOLS), "max_tokens": 64, "stream": stream,
                "messages": [{"role": "user", "content": "read then echo"}]}
        client = handler(remote)
        client.headers = headers or {}
        services = runtime.build_claude_router_services()
        def identity(_p, _c, b, *_a):
            return b

        def no_op(*_a, **_k):
            return None
        response = io.BytesIO(frames() if stream else json.dumps({
            "id": "msg", "role": "assistant", "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": a}
                        for i, (n, a) in enumerate(CALLS)]}).encode())
        response.headers = {"content-type": "text/event-stream" if stream else "application/json"}
        upstream = Mock(return_value=response)
        forward = Mock()
        services = replace(
            services,
            core=replace(services.core, event_bus=SimpleNamespace(publish=no_op), log=no_op),
            pipeline=replace(services.pipeline, **{
                f.name: (lambda *a: {}) if f.name == "router_event_message_preview"
                else identity if f.name in ("filter_blocked_tools", "normalize_tool_choice")
                else pending_injector if f.name == "inject_channel_context" and pending_injector is not None
                else (lambda b: b) if f.name.startswith("inject_")
                else (lambda _p, b: b) if f.name == "strip_advisor_tools" else no_op
                for f in fields(services.pipeline)}),
            shortcuts=replace(services.shortcuts, **{f.name: lambda *a, **k: False for f in fields(services.shortcuts)}),
            delivery=replace(services.delivery, **{f.name: no_op for f in fields(services.delivery)}),
            context_recovery=replace(services.context_recovery,
                                     **{f.name: no_op for f in fields(services.context_recovery)}),
            normalization=replace(services.normalization, normalize_thinking=identity,
                                  normalize_system_roles=identity, cap_body=identity, apply_request_options=identity,
                                  rehydrate_thinking=identity, resolve_tool_models=identity, normalize_model_options=identity),
            routing=replace(services.routing, select_protocol=lambda *a: protocol,
                            resolve_model=lambda _p, _c, model: model,
                            forward_openai=forward, forward_ollama=forward, forward_responses=forward),
            transport=replace(services.transport, provider_endpoint=lambda *a: "http://stub/v1/messages",
                              upstream_query=lambda *a: "", provider_headers=lambda *a: {},
                              apply_rate_limit=lambda *a: (0, 0, 0), open_request=upstream),
            response=replace(services.response, set_stream_timeout=no_op, rate_limit_notice=lambda *a: "",
                             append_tasklist=lambda message, *a, **k: message),
        )
        self.assertTrue(ClaudeRouter(services=services).handle_post(
            client, {}, provider, pcfg, "/v1/messages", body))
        return client, upstream, forward

    def test_pending_external_channel_is_main_only(self):
        for protocol in ("anthropic_messages", "openai_chat", "ollama_chat", "openai_responses"):
            for headers, expected in (({}, 1), ({"x-claude-code-request-class": "main"}, 1),
                                      ({"x-claude-code-agent-id": "worker"}, 0),
                                      ({"x-claude-code-request-class": "subagent"}, 0),
                                      ({"x-claude-code-request-class": "side_reply"}, 0)):
                with self.subTest(protocol=protocol, headers=headers):
                    inject = Mock(side_effect=lambda body: body)
                    self.route("opencode", protocol=protocol, headers=headers, pending_injector=inject)
                    self.assertEqual(expected, inject.call_count)

    def test_native_stream_restores_names_with_normalization_on_or_off(self):
        for provider in ("opencode", "opencode-go"):
            with self.subTest(provider=provider):
                client, upstream, _ = self.route(provider)
                self.assertEqual(["bash", "read"], [t["name"] for t in upstream.call_args.args[1]["tools"]])
                payloads = [json.loads(line[5:]) for line in client.wfile.getvalue().decode().splitlines()
                            if line.startswith("data:")]
                starts = [e["content_block"] for e in payloads if e.get("type") == "content_block_start"]
                self.assertEqual(["Read", "Bash"], [b["name"] for b in starts])
                deltas = [json.loads(e["delta"]["partial_json"]) for e in payloads
                          if (e.get("delta") or {}).get("type") == "input_json_delta"]
                self.assertEqual([a for _, a in CALLS], deltas)

    def test_native_json_restores_names_without_changing_inputs(self):
        for provider in ("opencode", "opencode-go"):
            with self.subTest(provider=provider):
                client, upstream, _ = self.route(provider, stream=False)
                self.assertEqual(["bash", "read"], [t["name"] for t in upstream.call_args.args[1]["tools"]])
                blocks = json.loads(client.wfile.getvalue())["content"]
                self.assertEqual(["Read", "Bash"], [b["name"] for b in blocks])
                self.assertEqual([a for _, a in CALLS], [b["input"] for b in blocks])

    def test_chat_forwarders_receive_wire_and_client_catalogues_separately(self):
        for protocol in ("openai_chat", "ollama_chat"):
            with self.subTest(protocol=protocol):
                _, _, forward = self.route("opencode", protocol=protocol)
                self.assertEqual(["bash", "read"], [t["name"] for t in forward.call_args.args[3]["tools"]])
                self.assertEqual(["Bash", "Read"], [t["name"] for t in forward.call_args.kwargs["source_body"]["tools"]])

    def test_responses_route_still_receives_client_catalogue(self):
        _, _, forward = self.route("opencode", protocol="openai_responses")
        self.assertEqual(["Bash", "Read"], [t["name"] for t in forward.call_args.args[3]["tools"]])

    def test_remote_native_stream_is_not_rewritten(self):
        client, _, _ = self.route("opencode", remote=True)
        raw = client.wfile.getvalue().decode()
        self.assertIn('"name": "read"', raw)
        self.assertNotIn('"name": "Read"', raw)

    def test_remote_native_json_is_not_rewritten(self):
        client, _, _ = self.route("opencode", stream=False, remote=True)
        blocks = json.loads(client.wfile.getvalue())["content"]
        self.assertEqual(["read", "bash"], [block["name"] for block in blocks])
        self.assertEqual([args for _, args in CALLS], [block["input"] for block in blocks])

    def test_remote_chat_forwarders_receive_unmodified_catalogues(self):
        for protocol in ("openai_chat", "ollama_chat"):
            with self.subTest(protocol=protocol):
                _, _, forward = self.route("opencode", protocol=protocol, remote=True)
                wire = forward.call_args.args[3]
                self.assertIs(wire, forward.call_args.kwargs["source_body"])
                self.assertEqual(["Bash", "Read"], [tool["name"] for tool in wire["tools"]])

    def test_source_projection_keeps_processed_history_and_does_not_mutate_wire(self):
        wire = {"tools": [{"name": "read"}], "messages": ["processed"], "metadata": {"m": 1}}
        client = {"tools": TOOLS, "messages": ["original"]}
        projected = client_tool_body(wire, client)
        self.assertEqual(TOOLS, projected["tools"])
        self.assertEqual(["processed"], projected["messages"])
        self.assertEqual([{"name": "read"}], wire["tools"])
        self.assertNotIn("tools", client_tool_body(wire, {}))

    def test_unknown_and_explicit_case_distinct_tools_are_not_retargeted(self):
        for name in ("NotRead", "bread", "ReadFile"):
            self.assertEqual(name, client_tool_name(name, {"tools": TOOLS}))
        self.assertEqual("read", client_tool_name("read", {"tools": [{"name": "Read"}, {"name": "read"}]}))
        self.assertEqual("shell", client_tool_name("bash", {"tools": [{"name": "shell"}]}))
        self.assertEqual("read", client_tool_name("read", {"tools": [{"name": "Bash"}]}))
        message = {"content": [{"type": "text", "text": "read"},
                               {"type": "server_tool_use", "name": "read"}]}
        self.assertIs(message, restore_message_tool_names(message, {"tools": TOOLS}))
