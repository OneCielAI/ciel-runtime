import copy
import json
import unittest
from math import ceil, log2
from unittest.mock import Mock, patch

from ciel_runtime_support import prompt_compaction as compaction

from ciel_runtime_support.context_summary_policy import ContextSummaryPolicy
from ciel_runtime_support.media_payload import opaque_media
from ciel_runtime_support.prompt_compaction import (
    PromptCompactionRuntime, PromptCompactionServices, PromptCompactionText,
    compact_anthropic_body_for_budget,
)
from ciel_runtime_support.token_estimate import estimate_tokens


class ImagePayloadTests(unittest.TestCase):
    def setUp(self):
        self.image = "A" * 12000
        self.message = {
            "role": "user",
            "content": [
                {"type": "text", "text": "keep this text"},
                {
                    "type": "tool_result",
                    "tool_use_id": "call-1",
                    "content": [{
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/png",
                            "data": self.image,
                        },
                    }],
                },
            ],
        }

    def test_projection_is_opaque_and_does_not_mutate_wire_message(self):
        before = copy.deepcopy(self.message)
        projected, observation = opaque_media(self.message)

        self.assertEqual(before, self.message)
        self.assertEqual((1, len(self.image)),
                         (observation.images, observation.encoded_bytes))
        self.assertNotIn(self.image, json.dumps(projected))
        self.assertIn("omitted image bytes", json.dumps(projected))
        self.assertIn(self.image, json.dumps(self.message))

    def test_estimator_keeps_ordinary_base64_looking_text(self):
        ordinary = {"role": "user", "content": self.image}
        self.assertEqual(estimate_tokens(ordinary),
                         estimate_tokens(copy.deepcopy(ordinary)))
        projected, observation = opaque_media(ordinary)
        self.assertIs(projected, ordinary)
        self.assertEqual((0, 0), (observation.images, observation.encoded_bytes))

    def test_tool_arguments_and_schema_examples_are_not_image_content(self):
        image = self.message["content"][1]["content"][0]
        ordinary = {"role": "assistant", "content": [
            {"type": "tool_use", "name": "save", "input": {"content": [image]}}
        ], "tools": [{"input_schema": {"example": image}}]}
        projected, observation = opaque_media(ordinary)
        self.assertIs(projected, ordinary)
        self.assertEqual(0, observation.images)

    def test_responses_and_ollama_payloads_are_opaque(self):
        for value in (
            {"input": [{"role": "user", "content": [{"type": "input_image",
                "image_url": "data:image/png;base64," + self.image}]}]},
            {"messages": [{"role": "user", "content": "see image", "images": [self.image]}]},
        ):
            before = copy.deepcopy(value)
            projected, observation = opaque_media(value)
            self.assertEqual(1, observation.images)
            self.assertEqual(len(self.image), observation.encoded_bytes)
            self.assertNotIn(self.image, json.dumps(projected))
            self.assertEqual(before, value)

    def test_content_data_without_an_image_type_stays_unchanged(self):
        value = {"role": "user", "content": [{"data": self.image}]}
        projected, observation = opaque_media(value)
        self.assertIs(value, projected)
        self.assertEqual(0, observation.images)

    def test_textual_map_projection_preserves_order_and_hides_image_bytes(self):
        policy = ContextSummaryPolicy(
            estimate_tokens, lambda value: int(value or 0), lambda value: "",
            lambda value: "", lambda value: "",
        )
        serialized = policy.compact_message(self.message, 7)

        self.assertLess(serialized.index("keep this text"),
                        serialized.index("omitted image bytes"))
        self.assertNotIn(self.image, serialized)
        self.assertIn("image/png", serialized)
        self.assertIn("encoded_bytes=12000", serialized)

    def test_native_checkpoint_that_only_exceeds_window_by_image_is_forwarded(self):
        body = {"messages": [self.message], "system": "rules"}
        def estimate(value):
            return max(1, len(json.dumps(value, ensure_ascii=False)) // 4)
        auxiliary = Mock(side_effect=AssertionError("must forward native checkpoint"))
        text = PromptCompactionText(*(Mock() for _ in range(6)))
        runtime = PromptCompactionRuntime(estimate, auxiliary, Mock(), Mock())
        services = PromptCompactionServices(text, runtime)
        text_only, _ = opaque_media(body)
        window = estimate(text_only)
        self.assertGreater(estimate(body), window)

        result = compact_anthropic_body_for_budget(
            body, window, provider="cielairouter", model="model",
            pcfg={"context_window": window,
                  "_context_compact_native_over_window": True},
            full_compact_request=True, services=services,
        )

        self.assertIs(result, body)
        auxiliary.assert_not_called()


def linear_suffix_start(body, key, items, budget, estimate):
    """The original backwards scan, kept as an output-equivalence oracle."""
    start = len(items)
    for index in range(len(items) - 1, -1, -1):
        candidate = dict(body)
        candidate[key] = items[index:]
        if estimate(candidate) > budget:
            break
        start = index
    return start


class BudgetSuffixTests(unittest.TestCase):
    def services(self, estimate=estimate_tokens):
        return PromptCompactionServices(
            PromptCompactionText(
                content_to_text=lambda value: json.dumps(value, ensure_ascii=False),
                compact_text=lambda value: value[:200],
                build_summary=lambda omitted, budget: f"[summary {len(omitted)}]",
                append_system_texts=lambda system, texts: [*(system or []), *texts],
                truncate=lambda value, limit: value[:limit],
                chunk_count=lambda omitted, budget: int(bool(omitted)),
            ),
            PromptCompactionRuntime(estimate, Mock(return_value=None), Mock(), Mock()),
        )

    def test_real_estimator_suffix_boundary_matches_linear_at_every_budget(self):
        # ASCII rounding, escaped characters, CJK, emoji, tool payloads and
        # base64-like data all use the unchanged real estimator.
        items = [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "한글😀\\\"\n"},
            {"role": "user", "content": [{"type": "tool_result", "content": "A" * 40}]},
        ]
        for key in ("messages", "input"):
            for values in ([], items[:1], items):
                body = {key: values, "system": "고정😀", "tools": [{"name": "t"}]}
                before = copy.deepcopy(body)
                costs = [estimate_tokens({**body, key: values[i:]}) for i in range(len(values) + 1)]
                self.assertEqual(costs, sorted(costs, reverse=True))
                for budget in range(-1, max(costs) + 2):
                    with self.subTest(key=key, count=len(values), budget=budget):
                        self.assertEqual(
                            linear_suffix_start(body, key, values, budget, estimate_tokens),
                            compaction._budget_suffix_start(body, key, values, budget, estimate_tokens),
                        )
                self.assertEqual(before, body)

    def test_complete_compaction_output_and_observations_match_old_scan(self):
        histories = [[], [{"role": "user", "content": "x" * 50000}]]
        histories.append([
            {"role": "user" if i % 2 == 0 else "assistant", "content": "한😀" * 300 + "x" * (i * 7)}
            for i in range(60)
        ])
        histories.append([
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "read", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "x" * 50000}]},
        ])
        for key, function in (("messages", compaction.compact_anthropic_body_for_budget),
                              ("input", compaction.compact_responses_input_for_budget)):
            for history in histories:
                for envelope in ("", "s" * 50000):
                    body = {key: copy.deepcopy(history), "system": [envelope],
                            "instructions": envelope, "tools": [{"name": "read"}]}
                    if key == "input" and len(history) > 2:
                        body[key] = [
                            item for i in range(20) for item in (
                                {"type": "message", "role": "user", "content": "한😀" * 400},
                                {"type": "function_call", "call_id": str(i), "name": "read", "arguments": "{}"},
                                {"type": "function_call_output", "call_id": str(i), "output": "x" * 500},
                            )
                        ]
                    before = copy.deepcopy(body)
                    for checkpoint in ((0, 8) if key == "input" else (0,)):
                        kwargs = {"stable_prefix_checkpoint_items": checkpoint} if key == "input" else {}
                        old, new = self.services(), self.services()
                        with patch.object(compaction, "_budget_suffix_start", linear_suffix_start):
                            expected = function(body, 12000, provider="stub", model="m", services=old, **kwargs)
                        actual = function(body, 12000, provider="stub", model="m", services=new, **kwargs)
                        self.assertEqual(expected, actual)
                        self.assertEqual(old.runtime.log.call_args_list, new.runtime.log.call_args_list)
                        self.assertEqual(old.runtime.write_activity.call_args_list, new.runtime.write_activity.call_args_list)
                        self.assertEqual(before, body)

    def test_1497_item_compaction_has_logarithmically_bounded_estimate_calls(self):
        # Count calls rather than asserting a machine-dependent wall-clock time.
        filler = ("lorem ipsum dolor sit amet " * 160)[:4300]
        messages = [{"role": "user" if i % 2 == 0 else "assistant",
                     "content": [{"type": "text", "text": f"{i} {filler}"}]} for i in range(1497)]
        tools = [{"name": f"tool_{i}", "description": "d" * 600,
                  "input_schema": {"type": "object", "properties": {}}} for i in range(295)]
        body = {"model": "m", "max_tokens": 8192, "system": [{"type": "text", "text": "s" * 40000}],
                "tools": tools, "messages": messages}
        for key, function in (("messages", compaction.compact_anthropic_body_for_budget),
                              ("input", compaction.compact_responses_input_for_budget)):
            payload = dict(body)
            if key == "input":
                payload["input"] = payload.pop("messages")
            counted = Mock(side_effect=estimate_tokens)
            result = function(payload, 1032192, services=self.services(counted))
            self.assertLessEqual(counted.call_count, ceil(log2(len(messages) + 1)) + 5)
            self.assertLessEqual(estimate_tokens(result), 1032192)
            if key == "messages":
                self.assertEqual(865, len(result[key]))
            self.assertLess(len(result[key]), len(messages))


if __name__ == "__main__":
    unittest.main()
