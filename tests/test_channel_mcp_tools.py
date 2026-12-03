import json
import unittest
from dataclasses import replace

from ciel_runtime_support.channel_mcp_tools import (
    ChannelMcpRuntimeServices,
    ChannelMcpToolServices,
    channel_mcp_tool_schemas,
    dispatch_channel_mcp_tool,
)


class ChannelMcpToolsTests(unittest.TestCase):
    def setUp(self):
        self.messages = []
        self.compactions = []
        self.services = ChannelMcpToolServices(
            queue_compact=self._queue_compact,
            append_message=self._append_message,
            read_messages=self._read_messages,
            store_file_path=lambda path, name, content_type: {"name": name or str(path)},
            store_file_upload=lambda body: {"name": body["name"]},
            file_message_text=lambda message, uploads: f"{message} [{uploads[0]['name']}]",
            handle_llm_options=lambda action, preset: ([action, preset], action == "apply"),
            runtime=ChannelMcpRuntimeServices(
                telemetry_logs=lambda action, args: {"action": action, "file": args.get("file")},
            ),
        )

    def _queue_compact(self, source, reason, action="compact"):
        self.compactions.append((source, reason, action))
        return {"id": "compact-1", "action": action, "command": "/compact", "expires_at": 123}

    def _append_message(self, message):
        saved = {"id": len(self.messages) + 1, **message}
        self.messages.append(saved)
        return saved

    def _read_messages(self, after_id=0, channel=None, recipient=None, limit=100):
        return [
            message
            for message in self.messages
            if int(message.get("id") or 0) > after_id
            and (channel is None or message.get("channel") == channel)
        ][:limit]

    def test_catalog_exposes_only_supported_tools(self):
        names = {tool["name"] for tool in channel_mcp_tool_schemas()}
        self.assertEqual(
            {
                "submit_input",
                "compact_session",
                "new_session",
                "send_message",
                "send_file",
                "llm_options",
                "restart_session",
                "recover_sse_delivery",
                "provider_fallback",
                "session_backup",
                "telemetry_logs",
            },
            names,
        )

    def test_recover_sse_delivery_reaches_the_runtime_service(self):
        calls = []
        services = replace(
            self.services,
            runtime=replace(
                self.services.runtime,
                recover_sse_delivery=lambda args: calls.append(args) or {
                    "ok": True, "reset": True, "problem": True,
                },
            ),
        )
        response = dispatch_channel_mcp_tool(
            9,
            {"name": "recover_sse_delivery", "arguments": {"action": "auto"}},
            services,
        )
        self.assertEqual("auto", calls[0]["action"])
        self.assertTrue(json.loads(response["result"]["content"][0]["text"])["reset"])

    def test_recover_sse_delivery_requires_a_bound_service(self):
        response = dispatch_channel_mcp_tool(
            9, {"name": "recover_sse_delivery", "arguments": {}}, self.services
        )
        self.assertTrue(response["result"]["isError"])

    def test_submit_input_uses_shared_runtime_gateway(self):
        admitted = []
        services = replace(
            self.services,
            runtime=replace(
                self.services.runtime,
                submit_input=lambda body: admitted.append(body) or {"id": 41, **body},
            ),
        )

        response = dispatch_channel_mcp_tool(
            7,
            {
                "name": "submit_input",
                "arguments": {
                    "message": "from streamable MCP",
                    "input_transport": "session_socket",
                },
            },
            services,
        )

        self.assertEqual("from streamable MCP", admitted[0]["message"])
        self.assertEqual("session_socket", admitted[0]["input_transport"])
        self.assertFalse(response["result"]["isError"])

    def test_submit_input_accepts_btw_and_rejects_malformed_flag(self):
        admitted = []
        services = replace(
            self.services,
            runtime=replace(
                self.services.runtime,
                submit_input=lambda body: admitted.append(body) or {"id": 42, **body},
            ),
        )

        response = dispatch_channel_mcp_tool(
            8,
            {
                "name": "submit_input",
                "arguments": {
                    "message": "/btw what changed?",
                    "input_transport": "session_socket",
                    "btw": True,
                },
            },
            services,
        )
        self.assertFalse(response["result"]["isError"])
        self.assertIs(admitted[0]["btw"], True)

        admitted.clear()
        response = dispatch_channel_mcp_tool(
            9,
            {
                "name": "submit_input",
                "arguments": {"message": "x", "btw": "sometimes"},
            },
            services,
        )
        self.assertTrue(response["result"]["isError"])
        self.assertEqual([], admitted)

    def test_send_message_builds_default_web_delivery(self):
        response = dispatch_channel_mcp_tool(
            7,
            {"name": "send_message", "arguments": {"channel": "chat", "message": "done"}},
            self.services,
        )
        result = json.loads(response["result"]["content"][0]["text"])

        self.assertFalse(response["result"]["isError"])
        self.assertEqual(1, result["message"]["id"])
        self.assertEqual("web", self.messages[0]["recipients"])
        self.assertEqual(["web"], self.messages[0]["delivery"])

    def test_send_message_preserves_structured_web_response(self):
        response = dispatch_channel_mcp_tool(
            11,
            {
                "name": "send_message",
                "arguments": {
                    "channel": "chat",
                    "kind": "reply",
                    "response": {
                        "spoken": "짧게 말할 답변입니다.",
                        "overview": "요약입니다.",
                        "details": "- 근거 하나\n- 근거 둘",
                    },
                },
            },
            self.services,
        )

        self.assertFalse(response["result"]["isError"])
        self.assertEqual("요약입니다.\n\n- 근거 하나\n- 근거 둘", self.messages[0]["message"])
        self.assertEqual(
            {
                "spoken": "짧게 말할 답변입니다.",
                "overview": "요약입니다.",
                "details": "- 근거 하나\n- 근거 둘",
            },
            self.messages[0]["meta"]["web_response"],
        )

    def test_send_message_schema_allows_structured_response_without_legacy_message(self):
        schema = next(tool for tool in channel_mcp_tool_schemas() if tool["name"] == "send_message")["inputSchema"]

        self.assertEqual(["channel"], schema["required"])
        # Claude Code skips a tool whose input schema has top-level anyOf.
        self.assertFalse({"anyOf", "oneOf", "allOf"} & schema.keys())
        self.assertEqual(
            {"spoken", "overview", "details"},
            set(schema["properties"]["response"]["properties"]),
        )

    def test_web_chat_reply_requires_current_parent_request(self):
        response = dispatch_channel_mcp_tool(
            12,
            {
                "name": "send_message",
                "arguments": {
                    "channel": "web-chat-thread-7",
                    "thread_id": "thread-7",
                    "kind": "reply",
                    "message": "must not leak",
                },
            },
            self.services,
        )

        self.assertTrue(response["result"]["isError"])
        self.assertIn("parent_id", response["result"]["content"][0]["text"])
        self.assertEqual([], self.messages)

    def test_web_chat_reply_is_correlated_and_final_reply_is_one_shot(self):
        self.messages.append(
            {
                "id": 1,
                "channel": "web-chat-thread-7",
                "thread_id": "thread-7",
                "kind": "web_chat",
                "message": "typed question",
                "meta": {"source": "ciel-runtime-web-chat", "input_mode": "text"},
            }
        )
        arguments = {
            "channel": "web-chat-thread-7",
            "thread_id": "thread-7",
            "parent_id": "1",
            "kind": "reply",
            "message": "correlated answer",
        }

        first = dispatch_channel_mcp_tool(
            13, {"name": "send_message", "arguments": arguments}, self.services
        )
        duplicate = dispatch_channel_mcp_tool(
            14, {"name": "send_message", "arguments": arguments}, self.services
        )

        self.assertFalse(first["result"]["isError"])
        self.assertTrue(duplicate["result"]["isError"])
        self.assertIn("already delivered", duplicate["result"]["content"][0]["text"])
        self.assertEqual(2, len(self.messages))

    def test_work_tools_receive_the_router_log(self):
        # Andy 2026-11-23: two P0 launches failed workspace preparation and the
        # Git text promised "in the router log" (_workspace_failure) was never
        # written: the router never handed its log to the Work tools.
        from unittest.mock import patch
        lines = []
        services = replace(self.services, runtime=ChannelMcpRuntimeServices(
            load_config=lambda: {}, log=lambda level, message: lines.append((level, message))))
        captured = {}

        def dispatch(request_id, name, args, **kwargs):
            captured.update(kwargs)
            kwargs["log"]("WARN", "work_workspace_failed code=workspace_prepare_failed")
            return {"jsonrpc": "2.0", "id": request_id, "result": {"content": []}}

        with patch("ciel_runtime_support.work_mcp_tools.dispatch_work_tool", dispatch):
            dispatch_channel_mcp_tool(9, {"name": "work_status", "arguments": {}}, services)
        self.assertIn("log", captured)
        self.assertEqual([("WARN", "work_workspace_failed code=workspace_prepare_failed")], lines)

    def test_send_file_converts_expected_storage_errors_to_tool_error(self):
        services = replace(
            self.services,
            store_file_path=lambda path, name, content_type: (_ for _ in ()).throw(FileNotFoundError("missing")),
        )
        response = dispatch_channel_mcp_tool(
            8,
            {"name": "send_file", "arguments": {"channel": "chat", "path": "missing.txt"}},
            services,
        )

        self.assertTrue(response["result"]["isError"])
        self.assertIn("missing", response["result"]["content"][0]["text"])

    def test_work_mode_set_reaches_the_injected_config_writer_while_off(self):
        config = {"work_mode": False}
        saved = []
        services = replace(self.services, runtime=ChannelMcpRuntimeServices(
            load_config=lambda: dict(config), save_config=saved.append))
        listed = {tool["name"] for tool in channel_mcp_tool_schemas(lambda: config)}
        self.assertIn("work_mode_set", listed)
        self.assertNotIn("work_plan_set", listed)
        response = dispatch_channel_mcp_tool(11, {"name": "work_mode_set", "arguments": {"enabled": True}}, services)
        self.assertFalse(response["result"].get("isError"), response)
        self.assertIn("now on", response["result"]["content"][0]["text"])
        self.assertEqual([{"work_mode": True}], saved)
        unbound = dispatch_channel_mcp_tool(12, {"name": "work_mode_set", "arguments": {"enabled": True}},
                                            replace(services, runtime=ChannelMcpRuntimeServices(load_config=lambda: dict(config))))
        self.assertTrue(unbound["result"]["isError"])

    def test_compact_and_llm_options_use_injected_services(self):
        compact = dispatch_channel_mcp_tool(
            9,
            {"name": "compact_session", "arguments": {"reason": "large"}},
            self.services,
        )
        options = dispatch_channel_mcp_tool(
            10,
            {"name": "llm_options", "arguments": {"action": "apply", "preset": "balanced"}},
            self.services,
        )

        self.assertEqual([("ciel-runtime-router-tool", "large", "compact")], self.compactions)
        self.assertEqual("compact-1", json.loads(compact["result"]["content"][0]["text"])["request_id"])
        self.assertTrue(json.loads(options["result"]["content"][0]["text"])["changed"])

    def test_new_session_queues_the_new_session_action(self):
        result = dispatch_channel_mcp_tool(
            11,
            {"name": "new_session", "arguments": {"reason": "fresh start"}},
            self.services,
        )

        self.assertEqual([("ciel-runtime-router-tool", "fresh start", "new_session")], self.compactions)
        payload = json.loads(result["result"]["content"][0]["text"])
        self.assertTrue(payload["queued"])
        self.assertEqual("new_session", payload["action"])

    def test_goal_clear_is_removed(self):
        # Removed 2026-11-16: goals belong to each runtime's own /goal command.
        self.assertNotIn("goal_clear", {tool["name"] for tool in channel_mcp_tool_schemas()})
        result = dispatch_channel_mcp_tool(
            12,
            {"name": "goal_clear", "arguments": {"reason": "goal finished elsewhere"}},
            self.services,
        )

        self.assertEqual([], self.compactions)
        self.assertTrue(result["result"]["isError"])
        self.assertIn("Unknown ciel-runtime-router tool: goal_clear", result["result"]["content"][0]["text"])

    def test_telemetry_logs_read_dispatches_cursor_and_delete_requires_confirmation(self):
        read = dispatch_channel_mcp_tool(
            15,
            {
                "name": "telemetry_logs",
                "arguments": {"action": "read", "file": "agent.log", "segment": 2, "offset": 10},
            },
            self.services,
        )
        denied = dispatch_channel_mcp_tool(
            16,
            {"name": "telemetry_logs", "arguments": {"action": "delete", "file": "agent.log"}},
            self.services,
        )

        self.assertEqual("read", json.loads(read["result"]["content"][0]["text"])["action"])
        self.assertTrue(denied["result"]["isError"])
        self.assertIn("confirm=true", denied["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
