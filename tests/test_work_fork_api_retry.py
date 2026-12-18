"""Fork transient API error detection and work_parallel_status projection."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.fork_turn_watch import EMPTY_STREAM_ERROR, subagents_dir
from ciel_runtime_support.work_parallel import WorkParallelStore
from ciel_runtime_support.work_parallel_mcp import project as project_parallel

IDENTITY = "claude:fork-retry-sess"
SESSION_ID = "fork-retry-sess"


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


class WorkForkApiRetryTests(unittest.TestCase):
    def test_classify_transient_api_errors_compact_and_empty_stream(self):
        from ciel_runtime_support.work_fork_api_retry import classify_fork_transcript

        cases = [
            ("503", {"type": "assistant", "uuid": "u-503", "isApiErrorMessage": True,
                     "error": "server_error", "apiErrorStatus": 503,
                     "timestamp": "2026-11-22T07:00:00Z"}, False, "server_error 503"),
            ("overloaded", {"type": "assistant", "uuid": "u-529", "isApiErrorMessage": True,
                            "error": "overloaded_error", "apiErrorStatus": 529,
                            "timestamp": "2026-11-22T07:01:00Z"}, False, "overloaded_error 529"),
            ("terminated", {"type": "assistant", "uuid": "u-term", "isApiErrorMessage": True,
                            "error": "unknown",
                            "message": {"content": [{"type": "text", "text": "API Error: terminated"}]},
                            "timestamp": "2026-11-22T07:02:00Z"}, False, "transport_interrupted"),
            # Andy 2026-11-27 12:21Z (n2956 a77850735eb2): the router's own
            # incomplete-stream text (streaming_anthropic report_incomplete_stream)
            # was not retried, so the fork sat with its P5 slot held.
            ("upstream_incomplete", {"type": "assistant", "uuid": "u-inc", "isApiErrorMessage": True,
                                     "error": "unknown", "apiErrorType": "api_error",
                                     "message": {"content": [{"type": "text", "text":
                                         "API Error: Upstream Anthropic stream ended before message_stop."}]},
                                     "timestamp": "2026-11-22T07:02:30Z"}, False, "transport_interrupted"),
            ("mixed_gateway_timeout", {"type": "assistant", "uuid": "u-mixed", "isApiErrorMessage": True,
                                       "error": "unknown", "message": {"content": [{"type": "text", "text":
                                           "API Error: agy/example: provider — Model agy/example timed out (HTTP 504); "
                                           "openrouter/example: model — Insufficient credits (HTTP 402); "
                                           "opencode-go/example: provider — Model opencode-go/example timed out (HTTP 504)"}]}},
             False, "gateway_fallback_timeout"),
            ("empty_stream", {"type": "assistant", "uuid": "u-empty", "isApiErrorMessage": True,
                              "error": "unknown",
                              "message": {"content": [{"type": "text", "text": EMPTY_STREAM_ERROR}]},
                              "timestamp": "2026-11-22T07:03:00Z"}, False, "empty_stream"),
            ("mid_cut", {"type": "assistant", "uuid": "u-cut", "isApiErrorMessage": True,
                         "error": "api_error", "truncatedAfterOutput": True,
                         "timestamp": "2026-11-22T07:04:00Z"}, False, "stream_cut_after_output"),
            ("compact_failed", {"type": "assistant", "uuid": "u-cmp", "isApiErrorMessage": True,
                                "error": "invalid_request_error",
                                "message": {"content": [{"type": "text",
                                                         "text": "Prompt is too long · automatic compaction failed: 503"}]},
                                "timestamp": "2026-11-22T07:05:00Z"}, True, "auto_compact_failed"),
        ]
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for name, err_row, expect_compact, expect_kind in cases:
                with self.subTest(name=name):
                    path = root / f"agent-{name}.jsonl"
                    _write_jsonl(path, [
                        {"type": "user", "uuid": "u-0", "message": {"content": "start"}},
                        {"type": "assistant", "uuid": "u-prog", "message": {"content": [{"type": "text", "text": "step 1"}]}},
                        err_row,
                    ])
                    info = classify_fork_transcript(path)
                    self.assertIsNotNone(info)
                    self.assertTrue(info["retryable"], info)
                    self.assertEqual(err_row["uuid"], info["error_uuid"])
                    self.assertEqual("u-prog", info["last_progress_uuid"])
                    self.assertEqual(expect_compact, info["compaction"])
                    self.assertEqual(expect_kind, info["kind"])

    def test_non_transient_recovered_and_normal_turns_not_retryable(self):
        from ciel_runtime_support.work_fork_api_retry import classify_fork_transcript

        cases = [
            ("bad_request_400", [{"type": "assistant", "uuid": "e1", "isApiErrorMessage": True,
                                  "error": "invalid_request_error", "apiErrorStatus": 400}]),
            ("usage_limit_429", [{"type": "assistant", "uuid": "e2", "isApiErrorMessage": True,
                                  "error": "rate_limit", "apiErrorStatus": 429, "apiErrorIsTransient": False}]),
            ("cannot_cure", [{"type": "assistant", "uuid": "e3", "isApiErrorMessage": True,
                              "error": "server_error", "apiErrorStatus": 500, "resendCannotCure": True}]),
            ("credits_only", [{"type": "assistant", "isApiErrorMessage": True, "error": "unknown",
                               "message": {"content": "API Error: gateway/a: model — insufficient credits (HTTP 402); gateway/b: model — not authorized (HTTP 403)"}}]),
            ("timeout_mentioned_in_explanation", [{"type": "assistant", "isApiErrorMessage": True,
                                                   "error": "unknown", "message": {"content":
                                                       "API Error: gateway/a: model — previous request timed out (HTTP 504); gateway/b: model — insufficient credits (HTTP 402)"}}]),
            ("normal_reply", [{"type": "assistant", "uuid": "ok1", "message": {"content": [{"type": "text", "text": "done"}]}}]),
            ("recovered_after_503", [
                {"type": "assistant", "uuid": "e4", "isApiErrorMessage": True, "error": "server_error", "apiErrorStatus": 503},
                {"type": "user", "uuid": "u2", "message": {"content": "retry"}},
                {"type": "assistant", "uuid": "ok2", "message": {"content": [{"type": "text", "text": "continued"}]}},
            ]),
        ]
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for name, rows in cases:
                with self.subTest(name=name):
                    path = root / f"agent-{name}.jsonl"
                    _write_jsonl(path, rows)
                    self.assertIsNone(classify_fork_transcript(path))

    def test_permanent_payment_failure_is_visible_without_retried_or_secret_text(self):
        from ciel_runtime_support.work_fork_api_retry import classify_fork_transcript
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "agent-payment.jsonl"
            rows = [{"type": "assistant", "uuid": "step", "timestamp": "2026-12-02T16:40:00Z",
                     "message": {"content": "normal progress"}},
                    {"type": "assistant", "uuid": "payment", "isApiErrorMessage": True,
                     "apiErrorStatus": 402, "apiErrorIsTransient": False, "timestamp": "2026-12-02T16:46:20Z",
                     "message": {"content": "API Error: 402 upstream payment SECRET-key-value"}}]
            _write_jsonl(path, rows)
            self.assertIsNone(classify_fork_transcript(path))
            info = classify_fork_transcript(path, include_nonretryable=True)
            self.assertEqual(402, info["status_code"])
            self.assertFalse(info["retryable"])
            self.assertFalse(info["automatic_retry"])
            self.assertEqual("upstream_payment_required", info["reason"])
            self.assertTrue(info["last_progress_at"])
            self.assertNotIn("SECRET", json.dumps(info))
            rows.append({"type": "user", "message": {"content": "retry"}})
            _write_jsonl(path, rows)
            self.assertTrue(classify_fork_transcript(path, include_nonretryable=True)["awaiting"])
            rows.append({"type": "assistant", "uuid": "recovered", "message": {"content": "working again"}})
            _write_jsonl(path, rows)
            self.assertIsNone(classify_fork_transcript(path, include_nonretryable=True))

    def test_a_retry_message_after_the_error_is_awaiting_not_recovered(self):
        # KOBE n107 2026-11-23: after each host retry message the tail was a user
        # record, so the error vanished and the host logged "recovered" with no
        # new assistant output; the 20-attempt cap never engaged.
        from ciel_runtime_support.work_fork_api_retry import classify_fork_transcript

        error = {"type": "assistant", "uuid": "err-1", "isApiErrorMessage": True,
                 "error": "invalid_request_error",
                 "message": {"content": [{"type": "text",
                                          "text": "Prompt is too long · automatic compaction failed: API Error: TimeoutError: timed out"}]},
                 "timestamp": "2026-11-23T11:31:20Z"}
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "agent-awaiting.jsonl"
            _write_jsonl(path, [
                {"type": "assistant", "uuid": "prog-1", "message": {"content": [{"type": "text", "text": "step"}]}},
                error,
                {"type": "user", "uuid": "retry-1", "isMeta": True,
                 "message": {"content": "[ciel-runtime 포크 재시도 1/20]"}},
            ])
            info = classify_fork_transcript(path)
        self.assertIsNotNone(info)
        self.assertEqual((False, True), (info["retryable"], info["awaiting"]))
        self.assertEqual(("err-1", "prog-1", "auto_compact_failed", True),
                         (info["error_uuid"], info["last_progress_uuid"], info["kind"], info["compaction"]))

    def test_project_parallel_includes_fork_api_errors_only_in_host_view(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            claude_cfg = root / "claude-cfg"
            workspace = root / "repo"
            workspace.mkdir()
            pstore = WorkParallelStore(root / "work-parallel.json")
            pstore.configure({"enabled": True}, capability_ready=True, expected_version=pstore.read()["version"])
            cand = {
                "item_id": "n10", "priority": "P1", "created_at": 100.0, "approved": True,
                "focused": False, "dependencies_done": True, "plan_version": 1,
                "usage": 0, "role": "worker", "mode": "fork",
            }
            _, lease_id = pstore.reserve([cand], scope=IDENTITY, expected_version=pstore.read()["version"])
            pstore.bind(lease_id, "agent-err-1", expected_version=pstore.read()["version"])
            sub = subagents_dir(claude_cfg, workspace, SESSION_ID)
            _write_jsonl(sub / "agent-agent-err-1.jsonl", [
                {"type": "assistant", "uuid": "prog-1", "message": {"content": [{"type": "text", "text": "SECRET_BODY"}]}},
                {"type": "assistant", "uuid": "err-503", "isApiErrorMessage": True,
                 "error": "server_error", "apiErrorStatus": 503, "timestamp": "2026-11-22T07:10:00Z"},
            ])
            fake_scope = {"runtime": "claude", "session_id": SESSION_ID,
                          "cwd": str(workspace), "claude_config_dir": str(claude_cfg)}
            with patch("ciel_runtime_support.work_fork_api_retry._active_claude_scope", return_value=fake_scope):
                host_view = project_parallel(pstore, IDENTITY, host_view=True)
                model_view = project_parallel(pstore, IDENTITY, host_view=False)
            self.assertIn(lease_id, host_view.get("fork_api_errors") or {})
            row = host_view["fork_api_errors"][lease_id]
            self.assertEqual("agent-err-1", row["agent_id"])
            self.assertEqual("err-503", row["error_uuid"])
            self.assertEqual("prog-1", row["last_progress_uuid"])
            self.assertEqual("server_error 503", row["kind"])
            self.assertNotIn("SECRET_BODY", json.dumps(host_view))
            self.assertNotIn("fork_api_errors", model_view)
            from ciel_runtime_support.work_parallel_mcp import public_projection
            public = public_projection(host_view, IDENTITY)
            self.assertEqual("n10", public["fork_api_errors"][lease_id]["item_id"])
            self.assertEqual(503, public["fork_api_errors"][lease_id]["status_code"])
            self.assertIn("inspect_model_route", public["fork_api_errors"][lease_id]["alternatives"])
            self.assertNotIn("error_uuid", public["fork_api_errors"][lease_id])
            self.assertNotIn("SECRET_BODY", json.dumps(public))

            from ciel_runtime_support.work_fork_api_retry import inspect_running_forks

            ended = pstore.read()['leases'][lease_id]
            ended['state'] = 'unreported'
            options = {'claude_config_dir': claude_cfg, 'cwd': workspace}
            self.assertEqual({}, inspect_running_forks({lease_id: ended}, IDENTITY, **options))
            diagnosed = inspect_running_forks({lease_id: ended}, IDENTITY, include_ended=True, **options)
            self.assertEqual(503, diagnosed[lease_id]['status_code'])
            self.assertNotIn('SECRET_BODY', json.dumps(diagnosed))

    def test_awaiting_fork_marks_upstream_in_flight_only_while_router_holds_request(self):
        import io
        from types import SimpleNamespace
        from ciel_runtime_support.work_parallel_mcp import public_projection
        from ciel_runtime_support.work_runtime_observer import WorkRuntimeObserver

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            claude_cfg = root / "claude-cfg"
            workspace = root / "repo"
            workspace.mkdir()
            pstore = WorkParallelStore(root / "work-parallel.json")
            pstore.configure({"enabled": True}, capability_ready=True, expected_version=pstore.read()["version"])
            cand = {
                "item_id": "n11", "priority": "P1", "created_at": 100.0, "approved": True,
                "focused": False, "dependencies_done": True, "plan_version": 1,
                "usage": 0, "role": "worker", "mode": "fork",
            }
            _, lease_id = pstore.reserve([cand], scope=IDENTITY, expected_version=pstore.read()["version"])
            pstore.bind(lease_id, "agent-slow-1", expected_version=pstore.read()["version"])
            sub = subagents_dir(claude_cfg, workspace, SESSION_ID)
            _write_jsonl(sub / "agent-agent-slow-1.jsonl", [
                {"type": "assistant", "uuid": "prog-1", "message": {"content": [{"type": "text", "text": "step"}]}},
                {"type": "assistant", "uuid": "err-503", "isApiErrorMessage": True,
                 "error": "server_error", "apiErrorStatus": 503, "timestamp": "2026-11-22T07:10:00Z"},
                {"type": "user", "uuid": "retry-1", "isMeta": True,
                 "message": {"content": "[ciel-runtime 포크 재시도 1/20]"}},
            ])
            fake_scope = {"runtime": "claude", "session_id": SESSION_ID,
                          "cwd": str(workspace), "claude_config_dir": str(claude_cfg)}
            observer = WorkRuntimeObserver()
            unbound = SimpleNamespace(request_scope=lambda *_a: None)
            handler = SimpleNamespace(
                headers={"x-claude-code-session-id": SESSION_ID, "x-claude-code-agent-id": "agent-slow-1"},
                wfile=io.BytesIO(),
                _ciel_runtime_response_status=200,
            )
            with patch("ciel_runtime_support.work_fork_api_retry._active_claude_scope", return_value=fake_scope):
                before = project_parallel(pstore, IDENTITY, host_view=True)
                self.assertTrue(before["fork_api_errors"][lease_id]["awaiting"])
                self.assertNotIn("upstream_in_flight", before["fork_api_errors"][lease_id])
                self.assertNotIn("upstream_in_flight", public_projection(before, IDENTITY)["fork_api_errors"][lease_id])
                with observer.observe(handler, "/v1/messages", "gw", "m", {}, unbound):
                    during = project_parallel(pstore, IDENTITY, host_view=True)
                    self.assertTrue(during["fork_api_errors"][lease_id].get("upstream_in_flight"))
                    self.assertTrue(public_projection(during, IDENTITY)["fork_api_errors"][lease_id].get("upstream_in_flight"))
                after = project_parallel(pstore, IDENTITY, host_view=True)
                self.assertNotIn("upstream_in_flight", after["fork_api_errors"][lease_id])


if __name__ == "__main__":
    unittest.main()
