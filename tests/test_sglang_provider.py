"""SGLang provider: registration, wire policy, model selection and context discovery."""

import io
import json
import unittest
from unittest import mock

import ciel_runtime
from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.provider_adapters import (
    PROVIDER_ADAPTERS,
    PROVIDER_ALIASES,
    PROVIDER_LABELS,
)
from ciel_runtime_support.provider_compatibility import PROVIDER_COMPATIBILITY


def _config(**options):
    return ProviderConfig(name="sglang", base_url="http://127.0.0.1:30000", model="", options=options)


class SglangProviderTests(unittest.TestCase):
    def setUp(self):
        self.pcfg = dict(ciel_runtime.DEFAULT_CONFIG["providers"]["sglang"])

    def test_registered_with_label_aliases_and_local_default_root(self):
        self.assertIn("sglang", PROVIDER_ADAPTERS.names())
        self.assertEqual("SGLang", PROVIDER_LABELS["sglang"])
        self.assertEqual("sglang", PROVIDER_ALIASES["sgl"])
        self.assertEqual("sglang", ciel_runtime.normalize_provider("sgl"))
        self.assertEqual("http://127.0.0.1:30000", self.pcfg["base_url"])
        self.assertTrue(self.pcfg["native_compat"])
        self.assertEqual("", self.pcfg["current_model"])

    def test_native_messages_by_default_and_chat_fallback(self):
        adapter = PROVIDER_ADAPTERS.create("sglang")
        self.assertEqual(
            "anthropic_messages",
            adapter.select_protocol("anthropic_messages", _config(native_compat=True)),
        )
        self.assertEqual(
            "openai_chat",
            adapter.select_protocol("anthropic_messages", _config(native_compat=False)),
        )
        self.assertTrue(ciel_runtime.provider_native_compat_enabled("sglang", self.pcfg))

    def test_tool_search_parts_reach_messages_upstream_as_tool_names(self):
        # SGLang answered tool_reference with 400 "unsupported content part
        # type: 'tool_reference'" in the live router log (2026-12-17/18).
        body = {
            "model": "served",
            "tools": [
                {"name": "ToolSearch", "input_schema": {"type": "object"}},
                {"name": "NotebookEdit", "input_schema": {"type": "object"}, "defer_loading": True},
            ],
            "messages": [
                {"role": "user", "content": "load a tool"},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "toolu_ts", "name": "ToolSearch", "input": {"query": "select:NotebookEdit,Monitor"}},
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_ts", "content": [
                        {"type": "tool_reference", "tool_name": "NotebookEdit"},
                        {"type": "tool_reference", "tool_name": "Monitor"},
                    ]},
                    {"type": "text", "text": "go on"},
                ]},
            ],
        }
        out = ciel_runtime.normalize_request_for_provider_wire("sglang", self.pcfg, body)
        result = out["messages"][2]["content"][0]
        self.assertEqual("toolu_ts", result["tool_use_id"])
        self.assertEqual([{"type": "text", "text": "NotebookEdit\nMonitor"}], result["content"])
        self.assertEqual({"type": "text", "text": "go on"}, out["messages"][2]["content"][1])
        self.assertNotIn("tool_reference", json.dumps(out))
        self.assertEqual(["ToolSearch", "NotebookEdit"], [tool["name"] for tool in out["tools"]])
        self.assertFalse(any("defer_loading" in tool for tool in out["tools"]))
        # The caller's body is not mutated.
        self.assertEqual("tool_reference", body["messages"][2]["content"][0]["content"][0]["type"])
        self.assertTrue(body["tools"][1]["defer_loading"])

    def test_tool_search_parts_are_forwarded_where_the_upstream_takes_them(self):
        body = {
            "model": "claude-sonnet-5-5",
            "tools": [{"name": "NotebookEdit", "input_schema": {"type": "object"}, "defer_loading": True}],
            "messages": [
                {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "toolu_ts", "name": "ToolSearch", "input": {"query": "x"}},
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_ts", "content": [
                        {"type": "tool_reference", "tool_name": "NotebookEdit"},
                    ]},
                ]},
            ],
        }
        anthropic = dict(ciel_runtime.DEFAULT_CONFIG["providers"]["anthropic"])
        out = ciel_runtime.normalize_request_for_provider_wire("anthropic", anthropic, body)
        self.assertEqual("tool_reference", out["messages"][1]["content"][0]["content"][0]["type"])
        self.assertTrue(out["tools"][0]["defer_loading"])

    def test_chat_projection_keeps_loaded_tool_names(self):
        from ciel_runtime_support.protocols.anthropic_content import content_to_text

        self.assertEqual(
            "NotebookEdit\nMonitor",
            content_to_text([
                {"type": "tool_reference", "tool_name": "NotebookEdit"},
                {"type": "tool_reference", "tool_name": "Monitor"},
            ]),
        )

    def test_messages_forwards_control_without_preserving_signed_history(self):
        body = {
            "model": "served",
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "low"},
            "messages": [
                {"role": "assistant", "content": [
                    {"type": "thinking", "thinking": "old", "signature": "old-signature"},
                    {"type": "text", "text": "old answer"},
                ]},
                {"role": "user", "content": "continue"},
            ],
        }
        out = ciel_runtime.normalize_request_for_provider_wire("sglang", self.pcfg, body)
        self.assertEqual(body["thinking"], out["thinking"])
        self.assertEqual(body["output_config"], out["output_config"])
        self.assertEqual(0, ciel_runtime.anthropic_thinking_block_count(out))
        self.assertEqual(1, ciel_runtime.anthropic_thinking_block_count(body))
        self.assertEqual("old answer", out["messages"][0]["content"][0]["text"])
        response = {"content": body["messages"][0]["content"]}
        response = ciel_runtime.normalize_response_thinking_for_non_anthropic_provider(
            "sglang", self.pcfg, response
        )
        self.assertEqual(["text"], [block["type"] for block in response["content"]])
        disabled = {**body, "thinking": {"type": "disabled"}}
        out = ciel_runtime.normalize_request_for_provider_wire("sglang", self.pcfg, disabled)
        self.assertEqual({"type": "disabled"}, out["thinking"])
        self.assertEqual(0, ciel_runtime.anthropic_thinking_block_count(out))

    def test_chat_projects_client_effort_not_anthropic_controls(self):
        self.pcfg["native_compat"] = False
        for input_effort, expected in (("low", "low"), ("high", "high"), ("xhigh", "xhigh")):
            with self.subTest(effort=input_effort):
                body = {
                    "model": "served",
                    "thinking": {"type": "adaptive"},
                    "output_config": {"effort": input_effort},
                    "messages": [{"role": "user", "content": "hello"}],
                }
                normalized = ciel_runtime.normalize_request_for_provider_wire("sglang", self.pcfg, body)
                out = ciel_runtime.openai_compatible_chat_request("sglang", "served", normalized, self.pcfg)
                self.assertEqual(expected, out["reasoning_effort"])
                self.assertNotIn("thinking", out)
                self.assertNotIn("output_config", out)

    def test_bearer_only_auth_with_placeholder_when_no_key(self):
        adapter = PROVIDER_ADAPTERS.create("sglang")
        self.assertEqual({"authorization": "Bearer not-used"}, dict(adapter.build_headers(_config(), "")))
        self.assertEqual({"authorization": "Bearer secret"}, dict(adapter.build_headers(_config(), "secret")))
        self.assertFalse(adapter.capabilities(_config()).requires_api_key)

    def test_native_base_url_strips_v1_suffix(self):
        self.pcfg["base_url"] = "http://gpu-box:30000/v1"
        self.assertEqual("http://gpu-box:30000", ciel_runtime.native_anthropic_base_url("sglang", self.pcfg))

    def test_system_role_messages_are_hoisted_for_chat_templates(self):
        body = {
            "model": "served",
            "system": "Original system",
            "messages": [
                {"role": "user", "content": "hello"},
                {"role": "system", "content": "Runtime state"},
            ],
        }
        normalized = ciel_runtime.normalize_anthropic_system_role_messages_for_provider("sglang", self.pcfg, body)
        self.assertEqual(["user"], [message["role"] for message in normalized["messages"]])
        self.assertIn("Runtime state", ciel_runtime.anthropic_content_to_text(normalized["system"]))

    def test_single_served_model_is_selected_from_v1_models(self):
        with (
            mock.patch.object(ciel_runtime, "upstream_model_ids", return_value=["qwen4-test"]),
            mock.patch.object(ciel_runtime, "apply_current_model_specs_to_provider", return_value=[]),
            mock.patch.object(ciel_runtime, "apply_recommended_timeout_for_model_context", return_value=[]),
        ):
            selected, lines = ciel_runtime.ensure_current_model_from_provider_list("sglang", self.pcfg)
        self.assertTrue(selected)
        self.assertEqual("qwen4-test", self.pcfg["current_model"])
        self.assertTrue(any("Model auto-selected" in line for line in lines))

    def test_server_context_length_comes_from_model_card(self):
        self.pcfg["current_model"] = "qwen4-test"
        card = {"object": "list", "data": [
            {"id": "qwen4-test", "object": "model", "owned_by": "sglang", "root": "qwen4-test", "max_model_len": 32768}
        ]}
        with mock.patch.object(ciel_runtime, "http_json", return_value=card):
            self.assertEqual(32768, ciel_runtime.upstream_model_context_limit("sglang", self.pcfg))
            self.assertEqual(32768, ciel_runtime.provider_model_context_capacity("sglang", self.pcfg))
            self.assertEqual(32768, ciel_runtime.openai_context_limit_for_budget("sglang", self.pcfg))

    def test_tool_parser_diagnosis_names_sglang_flags(self):
        policy = PROVIDER_COMPATIBILITY.resolve("sglang")
        self.assertIn("--tool-call-parser", policy.failure_diagnosis(400, "tool call parse failed") or "")
        self.assertIsNone(policy.failure_diagnosis(500, "out of memory"))
        self.assertEqual("openai", policy.runtime_model_info_strategy)

    def test_tool_guard_treats_sglang_as_non_native(self):
        import importlib.util
        from pathlib import Path
        path = Path(ciel_runtime.__file__).with_name("ciel-runtime-tool-guard.py")
        spec = importlib.util.spec_from_file_location("ciel_tool_guard_for_sglang_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIn("sglang", module.NON_NATIVE_PROVIDERS)


class SglangStopReasonTests(unittest.TestCase):
    """Small protocol-shaped fixtures; no upstream model or credentials needed."""

    def setUp(self):
        ciel_runtime.clear_suppressed_thinking_passback_cache()
        self.body = {
            "messages": [{"role": "user", "content": "continue implementation"}],
            "tools": [{"name": "TaskList", "input_schema": {"type": "object"}}],
        }

    @staticmethod
    def events(raw):
        return [
            json.loads(line[6:])
            for line in raw.decode().splitlines()
            if line.startswith("data: ")
        ]

    @staticmethod
    def native_message(stop_reason):
        # Anthropic Message JSON shape served by SGLang's /v1/messages.
        return {
            "id": "msg_sglang_fixture", "type": "message", "role": "assistant",
            "model": "fixture-model",
            "content": [{"type": "thinking", "thinking": "private reasoning", "signature": ""}],
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 11, "output_tokens": 32},
        }

    def test_native_json_preserves_exhaustion_after_thinking_normalization(self):
        message = self.native_message("max_tokens")
        normalized = ciel_runtime.normalize_response_thinking_for_non_anthropic_provider(
            "sglang", {"native_compat": True}, message, "fixture-model"
        )
        with mock.patch.object(ciel_runtime, "should_auto_continue_choice_question_with_tasklist", return_value=True):
            result = ciel_runtime.append_synthetic_tasklist_to_message(
                normalized, "fixture-model", self.body, "native_json", provider="sglang"
            )
        self.assertEqual("max_tokens", result["stop_reason"])
        self.assertFalse(any(block["type"] == "tool_use" for block in result["content"]))
        self.assertNotIn("empty end_turn", json.dumps(result))
        self.assertEqual(32, result["usage"]["output_tokens"])

    def test_native_sse_preserves_non_end_turn_reasons_without_recovery(self):
        for stop_reason in ("max_tokens", "stop_sequence", "pause_turn"):
            for tools in ([], self.body["tools"]):
                with self.subTest(stop_reason=stop_reason, tools=bool(tools)):
                    message = self.native_message(stop_reason)
                    upstream = io.BytesIO()
                    handler = type("Handler", (), {"wfile": upstream})()
                    ciel_runtime.anthropic_response_writer().blocks(handler, message["content"])
                    ciel_runtime.anthropic_response_writer().stop(handler, message)
                    downstream = type("Handler", (), {"wfile": io.BytesIO()})()
                    ciel_runtime._rebatch_anthropic_sse_text(
                        downstream, upstream.getvalue().splitlines(keepends=True), "fixture-model",
                        word_chunking=False, source_body={**self.body, "tools": tools},
                        preserve_thinking=False, normalize_tool_use=True, provider="sglang",
                    )
                    raw = downstream.wfile.getvalue()
                    events = self.events(raw)
                    final = [event for event in events if event["type"] == "message_delta"]
                    self.assertEqual([stop_reason], [event["delta"]["stop_reason"] for event in final])
                    self.assertEqual(32, final[0]["usage"]["output_tokens"])
                    self.assertEqual("message_stop", events[-1]["type"])
                    self.assertNotIn(b"empty end_turn", raw)
                    self.assertNotIn(b"No active", raw)
                    self.assertFalse(any(event["type"] == "content_block_start" and event["content_block"]["type"] == "tool_use" for event in events))

    def test_openai_json_length_does_not_synthesize_empty_turn_tools(self):
        for reasoning in ("private reasoning", ""):
            with self.subTest(reasoning=bool(reasoning)):
                result = ciel_runtime.openai_chat_to_anthropic({
                    "choices": [{"message": {"content": "", "reasoning_content": reasoning}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 32},
                }, "fixture-model", source_body=self.body)
                self.assertEqual("max_tokens", result["stop_reason"])
                self.assertEqual(32, result["usage"]["output_tokens"])
                self.assertNotIn("empty end_turn", json.dumps(result))
                self.assertFalse(any(block["type"] == "tool_use" for block in result["content"]))

    def test_openai_sse_partial_tool_call_length_keeps_exhaustion(self):
        chunks = [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_fixture", "function": {"name": "TaskList", "arguments": "{}"}}]}, "finish_reason": "length"}], "usage": {"completion_tokens": 32}}]
        handler = type("Handler", (), {"wfile": io.BytesIO()})()
        with mock.patch.object(ciel_runtime, "write_router_activity"):
            ciel_runtime.stream_openai_chat_to_anthropic_sse(
                handler, [f"data: {json.dumps(chunks[0])}\n\n".encode(), b"data: [DONE]\n\n"],
                "fixture-model", "sglang", source_body=self.body,
            )
        final = [event for event in self.events(handler.wfile.getvalue()) if event["type"] == "message_delta"]
        self.assertEqual("max_tokens", final[0]["delta"]["stop_reason"])

    def test_openai_sse_length_preserves_exhaustion_without_empty_turn_notice(self):
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "private reasoning"}, "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "length"}], "usage": {"prompt_tokens": 11, "completion_tokens": 32}},
        ]
        lines = [f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks] + [b"data: [DONE]\n\n"]
        handler = type("Handler", (), {"wfile": io.BytesIO()})()
        with mock.patch.object(ciel_runtime, "write_router_activity"):
            result = ciel_runtime.stream_openai_chat_to_anthropic_sse(
                handler, lines, "fixture-model", "sglang", source_body=self.body
            )
        self.assertTrue(result)
        raw = handler.wfile.getvalue()
        events = self.events(raw)
        final = [event for event in events if event["type"] == "message_delta"]
        self.assertEqual(["max_tokens"], [event["delta"]["stop_reason"] for event in final])
        self.assertEqual(32, final[0]["usage"]["output_tokens"])
        self.assertNotIn(b"empty end_turn", raw)
        self.assertFalse(any(event["type"] == "content_block_start" and event["content_block"]["type"] == "tool_use" for event in events))


if __name__ == "__main__":
    unittest.main()
