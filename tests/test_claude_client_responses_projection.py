"""Claude Code turns reach a Responses-only model (OpenCode Console, 2026-12-22).

Every turn carried ``context_management`` (and often signed thinking history or
a failed tool result), which the strict projection refused with a local 400.
"""

import copy
import io
import json
import unittest
from unittest import mock

from ciel_runtime_support.anthropic_responses_bridge import (
    AnthropicResponsesBridge, AnthropicResponsesBridgePorts, AnthropicResponsesOutputPorts,
    AnthropicResponsesProjectionPorts, AnthropicResponsesTransportPorts,
)
from ciel_runtime_support.protocols.claude_client_responses import localize_for_responses
from ciel_runtime_support.protocols.openai_responses import (
    anthropic_messages_to_openai_responses, openai_response_to_anthropic_message,
)
from ciel_runtime_support.remote_bridge import REMOTE_BRIDGE_CONFIG_MARKER
from ciel_runtime_support.responses_anthropic_stream import ResponsesAnthropicStreamWriter

CACHE = {"type": "ephemeral"}


def claude_turn():
    return {
        "model": "alias", "max_tokens": 64000, "stream": False,
        "context_management": {"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]},
        "thinking": {"type": "enabled", "budget_tokens": 31999},
        "metadata": {"user_id": '{"device_id":"' + "d" * 90 + '"}'},
        "system": [{"type": "text", "text": "rules", "cache_control": CACHE}],
        "tools": [{"name": "Bash", "description": "run", "input_schema": {"type": "object"},
                   "cache_control": CACHE, "eager_input_streaming": True}],
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "go", "cache_control": CACHE}]},
            {"role": "assistant", "content": [{"type": "thinking", "thinking": "hm", "signature": "sig"}]},
            {"role": "assistant", "content": [
                {"type": "redacted_thinking", "data": "foreign"},
                {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "x"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "is_error": True,
                                          "content": [{"type": "text", "text": "boom", "cache_control": CACHE},
                                                      {"type": "tool_reference", "tool_name": "Monitor"}]}]},
        ],
    }


class LocalizeForResponsesTests(unittest.TestCase):
    def test_a_claude_code_turn_projects_after_localizing(self):
        body = claude_turn()
        before = copy.deepcopy(body)
        with self.assertRaises(ValueError):
            anthropic_messages_to_openai_responses(body, "m", strict=True)

        request = anthropic_messages_to_openai_responses(localize_for_responses(body), "m", strict=True)

        self.assertEqual(before, body)
        self.assertEqual(["message", "function_call", "function_call_output"],
                         [item["type"] for item in request["input"]])
        output = request["input"][-1]["output"]
        self.assertEqual(["[tool_error]", "boom", "Loaded tool: Monitor"], [part["text"] for part in output])
        self.assertEqual("rules", request["instructions"])
        self.assertEqual(64, len(request["safety_identifier"]))
        self.assertNotIn("cache_control", repr(request))

    def test_text_tool_error_and_bridge_reasoning_are_kept(self):
        envelope = {"type": "redacted_thinking", "data": "ciel-responses-reasoning-v1:abc"}
        body = {"messages": [
            {"role": "assistant", "content": [envelope]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "is_error": True,
                                          "content": "failed"}]},
        ]}
        out = localize_for_responses(body)
        self.assertEqual([envelope], out["messages"][0]["content"])
        self.assertEqual("[tool_error]\nfailed", out["messages"][1]["content"][0]["content"])

    def test_sampling_controls_are_left_to_the_projection(self):
        out = localize_for_responses({"messages": [], "top_k": 5, "stop_sequences": ["x"]})
        self.assertEqual((5, ["x"]), (out["top_k"], out["stop_sequences"]))

    def test_disabled_thinking_drops_the_effort_it_contradicts(self):
        out = localize_for_responses({"messages": [], "output_config": {"effort": "high"},
                                      "thinking": {"type": "disabled", "budget_tokens": 0}})
        self.assertEqual({"type": "disabled"}, out["thinking"])
        self.assertNotIn("output_config", out)


class BridgeAudienceTests(unittest.TestCase):
    def forward(self, config):
        post_json = mock.Mock(return_value={"id": "r", "status": "completed", "model": "m", "output": [
            {"type": "message", "status": "completed", "role": "assistant",
             "content": [{"type": "output_text", "text": "done"}]}]})
        write_json = mock.Mock()
        bridge = AnthropicResponsesBridge(AnthropicResponsesBridgePorts(
            AnthropicResponsesProjectionPorts(
                anthropic_messages_to_openai_responses, openai_response_to_anthropic_message,
                lambda _p, _c, model: model, lambda _p, _c, body, _w: body),
            AnthropicResponsesTransportPorts(
                lambda *_: "http://127.0.0.1/responses", lambda *_: {}, post_json, mock.Mock(), lambda _c: 5.0),
            AnthropicResponsesOutputPorts(mock.Mock(), write_json, mock.Mock()),
        ))
        handler = mock.Mock(headers={})
        bridge.forward(handler, "opencode", config, claude_turn(), "m")
        return post_json, write_json

    def test_local_claude_code_reaches_the_upstream(self):
        post_json, write_json = self.forward({})
        post_json.assert_called_once()
        write_json.assert_not_called()

    def test_a_remote_messages_client_is_still_told_what_cannot_be_carried(self):
        post_json, write_json = self.forward({REMOTE_BRIDGE_CONFIG_MARKER: True})
        post_json.assert_not_called()
        self.assertEqual(400, write_json.call_args.kwargs["status"])


class ClientToolNameTests(unittest.TestCase):
    """OpenCode serves lower-case ``read``; Claude Code declared ``Read``."""

    CLIENT = {"tools": [{"name": "Read", "input_schema": {"type": "object"}}]}

    def test_streamed_calls_carry_the_declared_name(self):
        item = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read",
                "arguments": "{}", "status": "completed"}
        response = {"id": "resp_1", "object": "response", "status": "completed", "model": "m", "output": [item],
                    "usage": {"input_tokens": 1, "output_tokens": 1}}
        events = [
            {"type": "response.output_item.added", "output_index": 0, "item": {**item, "arguments": ""}},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        lines = [f"data: {json.dumps(event)}\n".encode() for event in events]
        wire = [part for line in lines for part in (line, b"\n")]
        for client_tools, expected in ((self.CLIENT, "Read"), (None, "read")):
            with self.subTest(expected=expected):
                handler = mock.Mock(headers={}, wfile=io.BytesIO())
                ResponsesAnthropicStreamWriter(openai_response_to_anthropic_message).forward(
                    handler, wire, "m", client_tools=client_tools)
                self.assertIn(f'"name":"{expected}"', handler.wfile.getvalue().decode())

    def test_a_collected_call_carries_the_declared_name(self):
        write_message = mock.Mock()
        post_json = mock.Mock(return_value={"id": "r", "status": "completed", "model": "m", "output": [
            {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read",
             "arguments": "{}", "status": "completed"}]})
        bridge = AnthropicResponsesBridge(AnthropicResponsesBridgePorts(
            AnthropicResponsesProjectionPorts(
                anthropic_messages_to_openai_responses, openai_response_to_anthropic_message,
                lambda _p, _c, model: model, lambda _p, _c, body, _w: body),
            AnthropicResponsesTransportPorts(
                lambda *_: "http://127.0.0.1/responses", lambda *_: {}, post_json, mock.Mock(), lambda _c: 5.0),
            AnthropicResponsesOutputPorts(write_message, mock.Mock(), mock.Mock()),
        ))
        bridge.forward(mock.Mock(headers={}), "opencode", {}, claude_turn(), "m", self.CLIENT)
        self.assertEqual("Read", write_message.call_args.args[1]["content"][0]["name"])


if __name__ == "__main__":
    unittest.main()
