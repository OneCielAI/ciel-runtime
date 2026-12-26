"""Tests for per-agent model inheritance and resumed Work fork tool-less guard."""
import io
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ciel_runtime_support import claude_router as claude
from ciel_runtime_support.agent_request_routing import (
    AGENT_ID_HEADER,
    AgentRequestRouting,
    REQUEST_CLASS_HEADER,
    SESSION_ID_HEADER,
    TOOLS_NOT_LOADED_TEXT,
    cannot_reach_work_tools,
    tools_not_loaded_text,
)
from ciel_runtime_support.work_texts import TEXTS
from ciel_runtime_support.work_workflow_prompts import DEFAULTS, fingerprint, set_prompt


def _ports(kind, **overrides):
    return kind(**{f.name: overrides.get(f.name, mock.Mock()) for f in fields(kind)})


def _truncated_body(model="stub-fork-p3", *, stream=False):
    return {
        "model": model,
        "stream": stream,
        "tools": [{"name": "Agent"}, {"name": "Read"}],
        "messages": [
            {"role": "user", "content": "work assignment"},
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.txt"}},
                    {"type": "tool_use", "id": "t2", "name": "Agent", "input": {"prompt": "hi"}},
                ],
            },
            {"role": "user", "content": "Work recovery: continue"},
        ],
    }


def _healthy_body(model="stub-fork-p3", *, with_tool_search=True, with_report=False):
    tools = [{"name": "Agent"}, {"name": "Read"}]
    if with_tool_search:
        tools.append({"name": "ToolSearch"})
    if with_report:
        tools.append({"name": "mcp__ciel-runtime-router__work_parallel_report"})
    body = _truncated_body(model=model)
    body["tools"] = tools
    return body


class AgentModelRoutingTests(unittest.TestCase):
    def test_derived_requests_inherit_agent_turn_model(self):
        routing = AgentRequestRouting(is_work_fork=lambda *_a: False)
        sub_headers = {
            SESSION_ID_HEADER: "sess-1",
            AGENT_ID_HEADER: "agent-a",
            REQUEST_CLASS_HEADER: "subagent",
        }
        self.assertIsNone(routing.model_for(sub_headers, {"model": "stub-fork-p3"}))

        for cls in ("auxiliary", "compaction"):
            with self.subTest(request_class=cls):
                hdrs = {**sub_headers, REQUEST_CLASS_HEADER: cls}
                self.assertEqual(routing.model_for(hdrs, {"model": "stub-model"}), "stub-fork-p3")
                # Already matching model needs no rewrite.
                self.assertIsNone(routing.model_for(hdrs, {"model": "stub-fork-p3"}))

    def test_workflow_turn_also_records_model(self):
        routing = AgentRequestRouting(is_work_fork=lambda *_a: False)
        wf_headers = {
            SESSION_ID_HEADER: "sess-1",
            AGENT_ID_HEADER: "wf-1",
            REQUEST_CLASS_HEADER: "workflow",
        }
        self.assertIsNone(routing.model_for(wf_headers, {"model": "fork-model-2"}))
        aux_headers = {**wf_headers, REQUEST_CLASS_HEADER: "auxiliary"}
        self.assertEqual(routing.model_for(aux_headers, {"model": "main-model"}), "fork-model-2")

    def test_main_and_unknown_agents_are_untouched(self):
        routing = AgentRequestRouting(is_work_fork=lambda *_a: False)
        routing.model_for(
            {SESSION_ID_HEADER: "sess-1", AGENT_ID_HEADER: "agent-a", REQUEST_CLASS_HEADER: "subagent"},
            {"model": "stub-fork-p3"},
        )
        # Main session auxiliary/compaction has no agent id.
        self.assertIsNone(
            routing.model_for(
                {SESSION_ID_HEADER: "sess-1", REQUEST_CLASS_HEADER: "auxiliary"},
                {"model": "stub-model"},
            )
        )
        # Different agent or different session is not rewritten.
        self.assertIsNone(
            routing.model_for(
                {SESSION_ID_HEADER: "sess-1", AGENT_ID_HEADER: "agent-b", REQUEST_CLASS_HEADER: "auxiliary"},
                {"model": "stub-model"},
            )
        )
        self.assertIsNone(
            routing.model_for(
                {SESSION_ID_HEADER: "sess-2", AGENT_ID_HEADER: "agent-a", REQUEST_CLASS_HEADER: "auxiliary"},
                {"model": "stub-model"},
            )
        )

    def test_lru_eviction_bounds_memory(self):
        routing = AgentRequestRouting(is_work_fork=lambda *_a: False, limit=2)
        for idx in ("a", "b", "c"):
            routing.model_for(
                {SESSION_ID_HEADER: "s", AGENT_ID_HEADER: idx, REQUEST_CLASS_HEADER: "subagent"},
                {"model": f"model-{idx}"},
            )
        self.assertIsNone(
            routing.model_for(
                {SESSION_ID_HEADER: "s", AGENT_ID_HEADER: "a", REQUEST_CLASS_HEADER: "auxiliary"},
                {"model": "main"},
            )
        )
        self.assertEqual(
            routing.model_for(
                {SESSION_ID_HEADER: "s", AGENT_ID_HEADER: "c", REQUEST_CLASS_HEADER: "auxiliary"},
                {"model": "main"},
            ),
            "model-c",
        )


class ToolsNotLoadedTests(unittest.TestCase):
    def test_cannot_reach_work_tools_detection(self):
        self.assertTrue(cannot_reach_work_tools(_truncated_body()))
        self.assertFalse(cannot_reach_work_tools(_healthy_body(with_tool_search=True)))
        self.assertFalse(cannot_reach_work_tools(_healthy_body(with_tool_search=False, with_report=True)))
        # Extra uncalled tool in declaration means the pool wasn't truncated to called-only.
        extra = _truncated_body()
        extra["tools"].append({"name": "Bash"})
        self.assertFalse(cannot_reach_work_tools(extra))
        # No tools field or no called tools -> False.
        self.assertFalse(cannot_reach_work_tools({"messages": []}))
        no_calls = _truncated_body()
        no_calls["messages"] = [{"role": "user", "content": "hi"}]
        self.assertFalse(cannot_reach_work_tools(no_calls))

    def test_tools_not_loaded_fires_once_for_owned_work_fork(self):
        calls = []
        routing = AgentRequestRouting(
            is_work_fork=lambda _cfg, sid, aid: calls.append((sid, aid)) or (sid == "s1" and aid == "fork-1")
        )
        hdrs = {
            SESSION_ID_HEADER: "s1",
            AGENT_ID_HEADER: "fork-1",
            REQUEST_CLASS_HEADER: "subagent",
        }
        # First truncated turn -> True.
        self.assertTrue(routing.tools_not_loaded(hdrs, _truncated_body(), {}))
        # Second truncated turn for same agent -> False (at most once).
        self.assertFalse(routing.tools_not_loaded(hdrs, _truncated_body(), {}))
        self.assertEqual(calls, [("s1", "fork-1")])

    def test_tools_not_loaded_ignores_non_work_and_non_subagent(self):
        routing = AgentRequestRouting(is_work_fork=lambda _cfg, _sid, aid: aid == "fork-1")
        # Auxiliary request is ignored even if tools match.
        self.assertFalse(
            routing.tools_not_loaded(
                {SESSION_ID_HEADER: "s1", AGENT_ID_HEADER: "fork-1", REQUEST_CLASS_HEADER: "auxiliary"},
                _truncated_body(),
                {},
            )
        )
        # Non-Work agent is ignored.
        self.assertFalse(
            routing.tools_not_loaded(
                {SESSION_ID_HEADER: "s1", AGENT_ID_HEADER: "other", REQUEST_CLASS_HEADER: "subagent"},
                _truncated_body(),
                {},
            )
        )

    def test_tools_not_loaded_fails_open_when_ledger_errors(self):
        def boom(*_args):
            raise OSError("ledger locked")

        routing = AgentRequestRouting(is_work_fork=boom)
        hdrs = {SESSION_ID_HEADER: "s1", AGENT_ID_HEADER: "fork-1", REQUEST_CLASS_HEADER: "subagent"}
        self.assertFalse(routing.tools_not_loaded(hdrs, _truncated_body(), {}))


class ClaudeRouterAgentIntegrationTests(unittest.TestCase):
    def _post(self, services, agents, handler, body):
        with mock.patch.object(claude, "default_agent_routing", return_value=agents):
            claude.handle_claude_messages_post(services, handler, {}, "cielairouter", {}, "/v1/messages", body)

    def _services(self, *, forward_responses=None, write_json=None):
        return claude.ClaudeRouterServices(
            core=_ports(claude.ClaudeRouterCore),
            count_tokens=_ports(claude.ClaudeRouterCountTokens),
            pipeline=_ports(
                claude.ClaudeRouterPipeline,
                router_event_message_preview=lambda *_a: {},
                filter_blocked_tools=lambda _p, _c, body: body,
                normalize_tool_choice=lambda _p, _c, body: body,
                strip_advisor_tools=lambda _p, body: body,
                inject_channel_context=lambda body: body,
                inject_tool_result_context=lambda body: body,
            ),
            shortcuts=_ports(
                claude.ClaudeRouterShortcuts,
                **{f.name: (lambda *_a, **_k: False) for f in fields(claude.ClaudeRouterShortcuts)},
            ),
            delivery=_ports(claude.ClaudeRouterDelivery, is_client_disconnect=lambda _e: False),
            routing=_ports(
                claude.ClaudeRouterRouting,
                resolve_model=lambda _p, _pcfg, model: model or "default-model",
                select_protocol=lambda *_a: "openai_responses",
                provider_labels={},
                forward_responses=forward_responses or mock.Mock(),
                write_json=write_json or mock.Mock(),
            ),
            normalization=_ports(claude.ClaudeRouterNativeNormalization),
            transport=_ports(claude.ClaudeRouterTransport),
            response=_ports(claude.ClaudeRouterResponse),
            context_recovery=_ports(
                claude.ClaudeRouterContextRecovery,
                reject_request=lambda *_a: None,
                stream_scope=lambda *_a: None,
            ),
        )

    def test_auxiliary_request_forwarded_with_recorded_fork_model(self):
        forwarded = []
        agents = AgentRequestRouting(is_work_fork=lambda *_a: False)

        def capture_forward(_handler, _provider, _pcfg, body, upstream_model, *_rest):
            forwarded.append((body["model"], upstream_model))

        services = self._services(forward_responses=capture_forward)
        sub_handler = SimpleNamespace(
            headers={
                SESSION_ID_HEADER: "s1",
                AGENT_ID_HEADER: "fork-1",
                REQUEST_CLASS_HEADER: "subagent",
            }
        )
        self._post(services, agents, sub_handler, _healthy_body(model="stub-fork-p3"))
        aux_handler = SimpleNamespace(
            headers={
                SESSION_ID_HEADER: "s1",
                AGENT_ID_HEADER: "fork-1",
                REQUEST_CLASS_HEADER: "auxiliary",
            }
        )
        self._post(services, agents, aux_handler,
                   {"model": "stub-model", "messages": [{"role": "user", "content": "summarize"}]})
        self.assertEqual(
            forwarded,
            [("stub-fork-p3", "stub-fork-p3"), ("stub-fork-p3", "stub-fork-p3")],
        )

    def test_resumed_fork_truncated_tools_answered_locally_once_json_and_sse(self):
        forwarded = mock.Mock()
        written = []
        agents = AgentRequestRouting(is_work_fork=lambda _cfg, sid, aid: sid == "s1" and aid == "fork-1")
        services = self._services(
            forward_responses=forwarded,
            write_json=lambda _h, payload, status=200: written.append((status, payload)),
        )
        handler = SimpleNamespace(
            headers={
                SESSION_ID_HEADER: "s1",
                AGENT_ID_HEADER: "fork-1",
                REQUEST_CLASS_HEADER: "subagent",
            }
        )
        # First call (non-stream): answered locally, upstream not called.
        self._post(services, agents, handler, _truncated_body(stream=False))
        forwarded.assert_not_called()
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0][1]["content"][0]["text"], TEXTS[TOOLS_NOT_LOADED_TEXT])

        # Second call for same agent: passes through to upstream.
        self._post(services, agents, handler, _truncated_body(stream=False))
        forwarded.assert_called_once()

        # SSE streaming path for a second agent.
        buf = io.BytesIO()
        sse_handler = SimpleNamespace(
            headers={
                SESSION_ID_HEADER: "s1",
                AGENT_ID_HEADER: "fork-2",
                REQUEST_CLASS_HEADER: "subagent",
            },
            wfile=buf,
            send_response=mock.Mock(),
            send_header=mock.Mock(),
            end_headers=mock.Mock(),
        )
        agents2 = AgentRequestRouting(is_work_fork=lambda _cfg, sid, aid: sid == "s1" and aid == "fork-2")
        self._post(self._services(forward_responses=mock.Mock()), agents2, sse_handler, _truncated_body(stream=True))
        sse_text = buf.getvalue().decode("utf-8")
        self.assertIn("event: message_start", sse_text)
        self.assertIn("event: message_stop", sse_text)
        self.assertIn("work_parallel_report", sse_text)

    def test_managed_text_is_registered_and_overridable(self):
        self.assertIn(TOOLS_NOT_LOADED_TEXT, TEXTS)
        self.assertIn(TOOLS_NOT_LOADED_TEXT, DEFAULTS)
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            set_prompt(
                state,
                TOOLS_NOT_LOADED_TEXT,
                "custom fork notice",
                fingerprint(TEXTS[TOOLS_NOT_LOADED_TEXT]),
            )
            with mock.patch("ciel_runtime_support.runtime_paths.WORKSPACE_STATE_DIR", state):
                self.assertEqual(tools_not_loaded_text(), "custom fork notice")


if __name__ == "__main__":
    unittest.main()
