"""The router's history guard must keep the instruction and the recent tool loop."""

import json
import unittest
from unittest.mock import Mock

from ciel_runtime_support.context_summary_policy import (
    CLAUDE_COMPACT_END,
    CLAUDE_COMPACT_SUMMARY_END,
    CLAUDE_COMPACT_TASK,
    CLAUDE_COMPACT_TEXT_PREFIX,
    compact_instruction_kind,
)
from ciel_runtime_support.prompt_compaction import (
    PromptCompactionRuntime,
    PromptCompactionServices,
    PromptCompactionText,
    compact_anthropic_body_for_budget,
)

BUDGET = 32768
INSTRUCTION = "LICENSE-FIRST: handle the license before anything else"


def estimate(value):
    return len(json.dumps(value, ensure_ascii=False)) // 4


def services():
    def text_of(content):
        if isinstance(content, str):
            return content
        return " ".join(str(block.get("text") or block.get("content") or "") for block in content or [])

    return PromptCompactionServices(
        PromptCompactionText(
            content_to_text=text_of,
            compact_text=lambda value: value[:4000],
            build_summary=lambda omitted, budget: f"[summary of {len(omitted)}]",
            append_system_texts=lambda system, texts: "\n".join([str(system or ""), *texts]),
            truncate=lambda value, limit: value[:limit],
            chunk_count=lambda omitted, budget: 0,
        ),
        PromptCompactionRuntime(estimate, Mock(return_value=None), Mock(), Mock()),
    )


def call(index):
    return {"type": "tool_use", "id": f"t{index}", "name": "Read", "input": {"n": index}}


def result(index, size=2000):
    return {"type": "tool_result", "tool_use_id": f"t{index}", "content": f"STEP-{index} " + "x" * size}


def tool_loop(steps, size=2000):
    messages = [{"role": "user", "content": INSTRUCTION}]
    for index in range(steps):
        messages.append({"role": "assistant", "content": [call(index)]})
        messages.append({"role": "user", "content": [result(index, size)]})
    return messages


def guard(messages, budget=BUDGET):
    return compact_anthropic_body_for_budget({"messages": messages}, budget, services=services())


def unanswered(messages):
    """Result ids whose call is not earlier in the same request."""
    seen, missing = set(), []
    for message in messages:
        for block in message["content"] if isinstance(message["content"], list) else []:
            if block["type"] == "tool_use":
                seen.add(block["id"])
            elif block["type"] == "tool_result" and block["tool_use_id"] not in seen:
                missing.append(block["tool_use_id"])
    return missing


class HistoryRetentionTests(unittest.TestCase):
    def test_tool_only_loop_keeps_the_instruction_and_the_recent_exchanges(self):
        messages = tool_loop(200)
        out = guard(messages)
        kept = out["messages"]
        self.assertEqual(messages[0], kept[0])
        self.assertEqual(messages[-1], kept[-1])
        self.assertGreater(len(kept), 50)
        self.assertEqual(messages[-(len(kept) - 1):], kept[1:])
        self.assertEqual([], unanswered(kept))
        self.assertLessEqual(estimate(out), BUDGET)

    def test_every_result_keeps_its_call_when_calls_are_parallel(self):
        messages = [{"role": "user", "content": INSTRUCTION}]
        for index in range(0, 200, 2):
            messages.append({"role": "assistant", "content": [call(index), call(index + 1)]})
            messages.append({"role": "user", "content": [result(index)]})
            messages.append({"role": "user", "content": [result(index + 1)]})
        out = guard(messages)
        self.assertEqual([], unanswered(out["messages"]))
        self.assertEqual("assistant", out["messages"][1]["role"])
        self.assertEqual(2, len(out["messages"][1]["content"]))

    def test_an_exchange_larger_than_the_budget_still_carries_the_instruction(self):
        out = guard(tool_loop(3, size=400_000))
        self.assertEqual(1, len(out["messages"]))
        sent = out["messages"][0]["content"]
        self.assertIn(INSTRUCTION, sent)
        self.assertLessEqual(estimate(out), BUDGET)

    def test_a_newer_instruction_that_fits_is_not_duplicated(self):
        messages = tool_loop(200)
        messages.append({"role": "assistant", "content": [{"type": "text", "text": "done"}]})
        messages.append({"role": "user", "content": "SECOND-REQUEST"})
        kept = guard(messages)["messages"]
        self.assertEqual(messages[-1], kept[-1])
        self.assertEqual(1, sum(message["content"] == "SECOND-REQUEST" for message in kept))
        self.assertEqual([], unanswered(kept))

    def test_runtime_system_context_and_reminders_do_not_displace_the_user_request(self):
        messages = tool_loop(200)
        messages.insert(1, {"role": "user", "content": "[Runtime system context]\n# Environment"})
        messages.insert(2, {"role": "user", "content": [
            {"type": "text", "text": "<system-reminder>Use the Work board.</system-reminder>"}]})
        out = guard(messages)
        self.assertEqual(messages[0], out["messages"][0])
        self.assertGreater(len(out["messages"]), 50)
        self.assertEqual([], unanswered(out["messages"]))
        self.assertLessEqual(estimate(out), BUDGET)

    def test_source_messages_are_not_modified(self):
        messages = tool_loop(200)
        before = json.dumps(messages)
        guard(messages)
        self.assertEqual(before, json.dumps(messages))


class NativeCompactInstructionTests(unittest.TestCase):
    def instruction(self, end):
        return (f"{CLAUDE_COMPACT_TEXT_PREFIX}\n\n{CLAUDE_COMPACT_TASK}, paying close attention.\n"
                f"Your summary should include the following sections:\n\n{end}")

    def test_both_native_endings_are_recognized(self):
        # 2.1.354 asks for a <summary> block only; an unrecognized request was
        # forwarded past the window and the CLI dropped history until it fit.
        for end in (CLAUDE_COMPACT_END, CLAUDE_COMPACT_SUMMARY_END):
            with self.subTest(end=end):
                self.assertEqual("claude", compact_instruction_kind(self.instruction(end)))

    def test_prose_quoting_the_contract_is_not_a_compaction_request(self):
        quoted = "What does this mean?\n" + self.instruction(CLAUDE_COMPACT_SUMMARY_END)
        self.assertIsNone(compact_instruction_kind(quoted))


if __name__ == "__main__":
    unittest.main()
