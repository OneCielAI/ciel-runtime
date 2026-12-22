"""Chat-wire compaction measures each message once (OpenCode Chat, 2026-12-22).

Fitting the tail serialized the whole growing payload for every candidate
message, so one 3,000-message request spent 365 s before its upstream open.
"""

import copy
import unittest
from unittest.mock import Mock

import ciel_runtime
from ciel_runtime_support.prompt_compaction import (
    PromptCompactionRuntime, PromptCompactionServices, PromptCompactionText,
    compact_chat_messages_for_budget,
)
from ciel_runtime_support.token_estimate import ListPayloadEstimate, estimate_tokens

TOOLS = [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]


def history(count):
    rows = [{"role": "system", "content": "rules 규칙"}, {"role": "user", "content": "start"}]
    for index in range(count):
        call = f"call_{index}"
        rows.append({"role": "assistant", "content": "한글😀\\\"\n" * (index % 5),
                     "tool_calls": [{"id": call, "type": "function",
                                     "function": {"name": "read", "arguments": "{}"}}]})
        rows.append({"role": "tool", "tool_call_id": call, "content": "x" * (index * 13 % 400)})
    return rows


def services(estimate, list_estimate):
    return PromptCompactionServices(
        PromptCompactionText(
            content_to_text=str,
            compact_text=lambda value: value[:200],
            build_summary=lambda omitted, budget: f"[summary {len(omitted)}]",
            append_system_texts=lambda system, texts: system,
            truncate=lambda value, limit: value[:limit],
            chunk_count=lambda omitted, budget: int(bool(omitted)),
        ),
        PromptCompactionRuntime(estimate, Mock(return_value=None), Mock(), Mock(),
                                list_estimate=list_estimate),
    )


class ListPayloadEstimateTests(unittest.TestCase):
    def test_running_total_equals_the_whole_payload_estimate(self):
        items = history(12) + ["", {}, [], {"content": "가" * 7}]
        for envelope in ({}, {"tools": []}, {"tools": TOOLS, "system": "고정"}):
            running = ListPayloadEstimate(envelope, "messages")
            for index, item in enumerate(items):
                expected = estimate_tokens({**envelope, "messages": items[:index + 1]})
                with self.subTest(envelope=sorted(envelope), count=index + 1):
                    self.assertEqual(expected, running.tokens_with(item))
                    self.assertFalse(running.add_within(item, expected - 1))
                    self.assertTrue(running.add_within(item, expected))


class ChatCompactionTests(unittest.TestCase):
    def test_output_equals_measuring_every_candidate_payload(self):
        messages = history(40)
        before = copy.deepcopy(messages)
        for budget in (8192, 9000, 10500, 20000):
            with self.subTest(budget=budget):
                whole = compact_chat_messages_for_budget(
                    messages, TOOLS, budget, services=services(estimate_tokens, None))
                running = compact_chat_messages_for_budget(
                    messages, TOOLS, budget, services=services(estimate_tokens, ListPayloadEstimate))
                self.assertEqual(whole, running)
        self.assertEqual(before, messages)

    def test_payload_estimates_do_not_grow_with_the_history(self):
        estimate = Mock(side_effect=estimate_tokens)
        result = compact_chat_messages_for_budget(
            history(1500), TOOLS, 40000, services=services(estimate, ListPayloadEstimate))
        self.assertLess(len(result), 3002)
        self.assertLessEqual(estimate_tokens({"messages": result, "tools": TOOLS}), 40000)
        self.assertLess(estimate.call_count, 10)

    def test_the_runtime_uses_the_running_estimate(self):
        self.assertIs(ListPayloadEstimate,
                      ciel_runtime.prompt_compaction_services().runtime.list_estimate)


if __name__ == "__main__":
    unittest.main()
