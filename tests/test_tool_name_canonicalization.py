import json
import unittest

import ciel_runtime


class ToolNameCanonicalizationTests(unittest.TestCase):
    def test_matches_mcp_server_hyphen_underscore_drift_when_unique(self):
        available = {
            "mcp__ai-net-http__list_assignments",
            "mcp__other-server__list_assignments",
        }

        self.assertEqual(
            "mcp__ai-net-http__list_assignments",
            ciel_runtime._match_available_tool_name("mcp__ai-net_http__list_assignments", available),
        )
        self.assertEqual(
            "mcp__ai-net-http__list_assignments",
            ciel_runtime._match_available_tool_name("mcp__ai_net_http__list_assignments", available),
        )

    def test_does_not_match_ambiguous_mcp_server_normalization(self):
        available = {
            "mcp__ab__get_messages",
            "mcp__a-b__get_messages",
        }

        self.assertIsNone(
            ciel_runtime._match_available_tool_name("mcp__a_b__get_messages", available)
        )

    def test_does_not_normalize_mcp_tool_segment(self):
        available = {"mcp__ai-net-http__get_messages"}

        self.assertIsNone(
            ciel_runtime._match_available_tool_name("mcp__ai-net_http__get-messages", available)
        )

    def test_matches_non_mcp_tool_separator_drift_when_unique(self):
        available = {"WebSearch", "WebFetch"}

        self.assertEqual(
            "WebSearch",
            ciel_runtime._match_available_tool_name("web_search", available),
        )
        self.assertEqual(
            "WebFetch",
            ciel_runtime._match_available_tool_name("web-fetch", available),
        )

    def test_ollama_nonstream_forwards_tool_call_missing_required_input(self):
        # User 2026-12-18: a dropped call ended the turn. It is forwarded with
        # the required field still absent; the client's validation answers.
        source_body = {
            "model": "ciel-runtime-ollama-qwen",
            "tools": [
                {
                    "name": "WebSearch",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                }
            ],
            "messages": [{"role": "user", "content": "search"}],
        }
        data = {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {"function": {"name": "web_search", "arguments": "{}"}}
                ],
            }
        }

        out = ciel_runtime.ollama_chat_to_anthropic(data, "qwen", source_body)

        self.assertEqual("tool_use", out["stop_reason"])
        calls = [block for block in out["content"] if block.get("type") == "tool_use"]
        self.assertEqual(["WebSearch"], [call["name"] for call in calls])
        self.assertNotIn("query", calls[0]["input"])

    def test_ollama_nonstream_keeps_tool_call_with_required_input(self):
        source_body = {
            "model": "ciel-runtime-ollama-qwen",
            "tools": [
                {
                    "name": "WebSearch",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                    },
                }
            ],
            "messages": [{"role": "user", "content": "search"}],
        }
        data = {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "function": {
                            "name": "web_search",
                            "arguments": '{"query":"2026 technology trends"}',
                        }
                    }
                ],
            }
        }

        out = ciel_runtime.ollama_chat_to_anthropic(data, "qwen", source_body)

        self.assertEqual("tool_use", out["stop_reason"])
        self.assertEqual("WebSearch", out["content"][0]["name"])
        self.assertEqual({"query": "2026 technology trends"}, out["content"][0]["input"])

    def test_ollama_nonstream_repairs_exec_input_alias_to_cmd(self):
        source_body = {
            "model": "ciel-runtime-ollama-cloud-kimi-k3",
            "tools": [
                {
                    "name": "exec_command",
                    "input_schema": {
                        "type": "object",
                        "properties": {"cmd": {"type": "string"}},
                        "required": ["cmd"],
                    },
                }
            ],
            "messages": [{"role": "user", "content": "inspect the repository"}],
        }
        data = {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "function": {
                            "name": "exec",
                            "arguments": {"input": "git status --short"},
                        }
                    }
                ],
            }
        }

        out = ciel_runtime.ollama_chat_to_anthropic(data, "kimi-k3", source_body)

        self.assertEqual("tool_use", out["stop_reason"])
        self.assertEqual("exec_command", out["content"][0]["name"])
        self.assertEqual("git status --short", out["content"][0]["input"]["cmd"])

    def test_ollama_nonstream_does_not_treat_node_js_as_shell_command(self):
        source_body = {
            "model": "ciel-runtime-ollama-cloud-kimi-k3",
            "tools": [
                {
                    "name": "exec_command",
                    "input_schema": {
                        "type": "object",
                        "properties": {"cmd": {"type": "string"}},
                        "required": ["cmd"],
                    },
                }
            ],
            "messages": [{"role": "user", "content": "inspect the repository"}],
        }
        data = {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "function": {
                            "name": "exec",
                            "arguments": {"js": "await inspectWorkspace()"},
                        }
                    }
                ],
            }
        }

        out = ciel_runtime.ollama_chat_to_anthropic(data, "kimi-k3", source_body)

        # The JavaScript never becomes a shell command: the call is forwarded
        # with `cmd` absent, so the client rejects it instead of running it.
        calls = [block for block in out["content"] if block.get("type") == "tool_use"]
        self.assertEqual(["exec_command"], [call["name"] for call in calls])
        self.assertNotIn("cmd", calls[0]["input"])
        self.assertNotIn("await inspectWorkspace()", json.dumps(calls[0]["input"].get("cmd", "")))

    def test_ollama_nonstream_emits_available_mcp_tool_name(self):
        source_body = {
            "model": "ciel-runtime-ollama-gemma4-12b",
            "tools": [
                {
                    "name": "mcp__ai-net-http__list_assignments",
                    "input_schema": {"type": "object", "properties": {}},
                }
            ],
            "messages": [{"role": "user", "content": "check assignments"}],
        }
        data = {
            "message": {
                "role": "assistant",
                "tool_calls": [
                    {
                        "function": {
                            "name": "mcp__ai-net_http__list_assignments",
                            "arguments": "{}",
                        }
                    }
                ],
            }
        }

        out = ciel_runtime.ollama_chat_to_anthropic(data, "gemma4:12b", source_body)

        self.assertEqual("tool_use", out["stop_reason"])
        self.assertEqual("mcp__ai-net-http__list_assignments", out["content"][0]["name"])


if __name__ == "__main__":
    unittest.main()
