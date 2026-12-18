"""A tool call dropped for missing required arguments must not end the turn silently.

kimbob 2026-12-08 (router 9466, sglang Qwen4): the model called
work_parallel_item_review without decision_id 59 times. The router dropped
each call before emit and rewrote stop_reason tool_use to end_turn, so the
client saw only "검수 승인합니다" and the Stop hook sent the model back to repeat
the same call. Since 2026-12-18 the call is forwarded with the absent fields
still absent, so the client's own validation answers and the turn continues.

Also: suppressed thinking is handed back only to the reply it came with. The
router stored every reply's thinking in one per-provider list and attached the
newest N to the latest N assistant messages of any request, so main received
its forks' and its compaction's reasoning (captured request 19:58:57Z: the
compaction summary's thinking attached to main's first reply).

No live router or session is used.
"""

import io
import json
import unittest

import ciel_runtime

REVIEW = "mcp__ciel-runtime-router__work_parallel_item_review"
SCHEMA = {
    "type": "object",
    "properties": {"lease_id": {"type": "string"}, "decision": {"type": "string"},
                   "decision_id": {"type": "string"}, "evidence": {"type": "string"}},
    "required": ["lease_id", "decision", "decision_id", "evidence"],
}


def sse(event_name, payload):
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


class FakeHandler:
    def __init__(self):
        self.wfile = io.BytesIO()


def relay(chunks, source_body):
    handler = FakeHandler()
    ciel_runtime._rebatch_anthropic_sse_text(
        handler, io.BytesIO(b"".join(chunks)), "model", source_body=source_body,
        preserve_thinking=False, normalize_tool_use=True, provider="sglang")
    payloads = []
    for block in handler.wfile.getvalue().decode("utf-8").split("\n\n"):
        data = [line[5:].strip() for line in block.splitlines() if line.startswith("data:")]
        if data:
            payloads.append(json.loads("\n".join(data)))
    return payloads


def text_of(payloads):
    return "".join(p["delta"]["text"] for p in payloads
                   if p.get("type") == "content_block_delta" and p["delta"].get("type") == "text_delta")


def stop_reason(payloads):
    return next(p["delta"]["stop_reason"] for p in payloads if p.get("type") == "message_delta")


def review_stream(arguments, thinking="private"):
    return [
        sse("message_start", {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant",
                                                                     "content": [], "model": "model"}}),
        sse("content_block_start", {"type": "content_block_start", "index": 0,
                                    "content_block": {"type": "thinking", "thinking": ""}}),
        sse("content_block_delta", {"type": "content_block_delta", "index": 0,
                                    "delta": {"type": "thinking_delta", "thinking": thinking}}),
        sse("content_block_stop", {"type": "content_block_stop", "index": 0}),
        sse("content_block_start", {"type": "content_block_start", "index": 1,
                                    "content_block": {"type": "text", "text": ""}}),
        sse("content_block_delta", {"type": "content_block_delta", "index": 1,
                                    "delta": {"type": "text_delta", "text": "n17 검수 승인합니다."}}),
        sse("content_block_stop", {"type": "content_block_stop", "index": 1}),
        sse("content_block_start", {"type": "content_block_start", "index": 2,
                                    "content_block": {"type": "tool_use", "id": "call_1", "name": REVIEW, "input": {}}}),
        sse("content_block_delta", {"type": "content_block_delta", "index": 2,
                                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(arguments)}}),
        sse("content_block_stop", {"type": "content_block_stop", "index": 2}),
        sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                              "usage": {"output_tokens": 9}}),
        sse("message_stop", {"type": "message_stop"}),
    ]


BODY = {"tools": [{"name": REVIEW, "input_schema": SCHEMA}],
        "messages": [{"role": "user", "content": "review n17"}]}


class DroppedToolCallNoticeTests(unittest.TestCase):
    def setUp(self):
        ciel_runtime.clear_suppressed_thinking_passback_cache()

    def test_incomplete_call_is_forwarded_so_the_turn_continues(self):
        # User 2026-12-18 (Test1 01:26:43): a dropped call ended main's turn and
        # the Stop hook fired. The call now reaches the client with the absent
        # field still absent; the client's or MCP server's validation answers
        # with an error result and the model retries in the same turn.
        payloads = relay(review_stream({"decision": "approve", "evidence": "ok"}), BODY)
        self.assertEqual("tool_use", stop_reason(payloads))
        self.assertIn("n17 검수 승인합니다.", text_of(payloads))
        self.assertNotIn("[ciel-runtime] Not run:", text_of(payloads))
        starts = [p for p in payloads if p.get("type") == "content_block_start"
                  and p["content_block"].get("type") == "tool_use"]
        self.assertEqual([REVIEW], [p["content_block"]["name"] for p in starts])
        sent = json.loads("".join(p["delta"]["partial_json"] for p in payloads
                                  if p.get("type") == "content_block_delta"
                                  and p["delta"].get("type") == "input_json_delta") or "{}")
        self.assertNotIn("lease_id", sent)
        self.assertNotIn("decision_id", sent)
        self.assertEqual("approve", sent["decision"])

    def test_complete_call_is_relayed_without_a_notice(self):
        payloads = relay(review_stream({"lease_id": "L", "decision": "approve", "decision_id": "d",
                                        "evidence": "ok"}), BODY)
        self.assertEqual("tool_use", stop_reason(payloads))
        self.assertNotIn("[ciel-runtime]", text_of(payloads))

    def test_notice_wording_is_the_managed_text(self):
        from ciel_runtime_support.work_texts import TEXTS
        from ciel_runtime_support.codex_turn_recovery import dropped_tool_call_notice
        notice = dropped_tool_call_notice([("Tool", ["a", "b"])])
        head = TEXTS["router_dropped_tool_call_notice"].split("{calls}")[0]
        self.assertTrue(notice.startswith(head))
        self.assertIn("- Tool: missing a, b", notice)


class ThinkingPassbackScopeTests(unittest.TestCase):
    def setUp(self):
        ciel_runtime.clear_suppressed_thinking_passback_cache()

    def rehydrate(self, messages):
        return ciel_runtime.rehydrate_suppressed_thinking_passback(
            "sglang", {"native_compat": True}, {"messages": messages})

    def test_thinking_returns_only_to_the_reply_it_came_with(self):
        # The relayed reply's thinking is keyed by what the client received:
        # its text and the forwarded tool call.
        payloads = relay(review_stream({"lease_id": "L", "decision": "approve", "evidence": "ok"}, "main reasoning"),
                         BODY)
        tool_ids = [p["content_block"]["id"] for p in payloads if p.get("type") == "content_block_start"
                    and p["content_block"].get("type") == "tool_use"]
        self.assertEqual(1, len(tool_ids))
        ciel_runtime.remember_suppressed_thinking_passback(
            "sglang", "model", [{"type": "thinking", "thinking": "fork reasoning"}],
            [{"type": "tool_use", "id": "fork_call"}])
        out = self.rehydrate([
            {"role": "user", "content": "review n17"},
            {"role": "assistant", "content": [{"type": "text", "text": text_of(payloads)},
                                              {"type": "tool_use", "id": tool_ids[0], "name": REVIEW, "input": {}}]},
            {"role": "user", "content": "continue"},
            {"role": "assistant", "content": [{"type": "text", "text": "unrelated reply"}]},
        ])
        first = out["messages"][1]["content"]
        self.assertEqual(("thinking", "main reasoning"), (first[0]["type"], first[0]["thinking"]))
        self.assertEqual([{"type": "text", "text": "unrelated reply"}], out["messages"][3]["content"])
        self.assertNotIn("fork reasoning", json.dumps(out, ensure_ascii=False))

    def test_tool_reply_matches_by_tool_use_id(self):
        ciel_runtime.remember_suppressed_thinking_passback(
            "sglang", "model", [{"type": "thinking", "thinking": "why read"}],
            [{"type": "text", "text": ""}, {"type": "tool_use", "id": "call_read"}])
        out = self.rehydrate([
            {"role": "assistant", "content": [{"type": "tool_use", "id": "call_other", "name": "Read", "input": {}}]},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "call_read", "name": "Read", "input": {}}]},
        ])
        self.assertEqual("tool_use", out["messages"][0]["content"][0]["type"])
        self.assertEqual("why read", out["messages"][1]["content"][0]["thinking"])

    def test_identical_replies_each_take_their_own_newest_record(self):
        for label in ("first", "second"):
            ciel_runtime.remember_suppressed_thinking_passback(
                "sglang", "model", [{"type": "thinking", "thinking": label}], [{"type": "text", "text": "same"}])
        out = self.rehydrate([
            {"role": "assistant", "content": [{"type": "text", "text": "same"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "same"}]},
        ])
        self.assertEqual(["first", "second"], [m["content"][0]["thinking"] for m in out["messages"]])

    def test_reply_without_visible_identity_is_not_stored(self):
        ciel_runtime.remember_suppressed_thinking_passback(
            "sglang", "model", [{"type": "thinking", "thinking": "orphan"}], [{"type": "text", "text": "  "}])
        body = {"messages": [{"role": "assistant", "content": [{"type": "text", "text": "x"}]}]}
        self.assertIs(body, ciel_runtime.rehydrate_suppressed_thinking_passback(
            "sglang", {"native_compat": True}, body))


if __name__ == "__main__":
    unittest.main()
