---
type: Repair journal
title: Incomplete tool calls no longer end the turn
description: Forward a model's tool call that left out required arguments to the client for validation, instead of dropping it and ending the turn.
timestamp: 2026-12-18
tags: [router, tool-call, stop-hook, sglang, test1]
---

# Goal

User 2026-12-18 (Image #104): "필수 인자 누락으로 턴 끝나는 문제도 수정해."

# Measured

- **Test1 router 9468, 01:26:43 local:** Qwen4 (SGLang) called `work_parallel_item_review` without `lease_id`.
  - The router logged `dropped emitted tool call with missing required fields`.
  - It removed the call, rewrote `stop_reason` tool_use → end_turn, and appended `router_dropped_tool_call_notice`.
  - The turn ended, so the Stop hook ran with the review gate, and main resent at 01:27:01.
  - The same drop happened in this session at 00:41 and 00:44.
- **Real Claude Code 2.1.352, loopback stub, temp profile, fixture key** — what the client does with an incomplete call:
  - Built-in `Write` without `content` gets the tool_result `InputValidationError … The required parameter content is missing` (`is_error: true`). Nothing is written, and the turn continues to the next model request.
  - An MCP tool without its required `lease_id` is passed to the MCP server unchanged (`{"note":"x"}`). The server's validation answers, and the turn continues.

So the client already handles an incomplete call safely, and the router's drop was the only thing ending the turn.

# Change

- New `tool_schema.forward_incomplete_tool_call`. `should_drop_emitted_tool_call` in the facade now delegates to it, so the facade stays under its line cap.
- The call is kept, and the absent required fields stay absent.
  - The repair layer's typed placeholder (`""`, `0`) is removed, so the client never sees a value the model did not choose. An Edit without `new_string` must not become a delete.
  - The router log records `forwarded incomplete tool call for client validation`, and `tool-calls.jsonl` records `incomplete_tool_call_forwarded`.
- The rule covers all four relay paths that use the check: Anthropic stream, Ollama stream, OpenAI-chat fragment and Ollama non-stream.
- Retries are not affected: `tool_side_effect_dedupe` already treats a "missing required" result as a failure, so a corrected retry is not suppressed as a duplicate.

# QA

- **Real E2E** (`incomplete_call_e2e.py`): real Claude Code → this router (`serve`, SGLang provider auto-detected on the stub) → SGLang-shaped stub that emits Write without `content`.

  | | Before (HEAD 233a132) | After |
  |---|---|---|
  | Reply | text plus the "[ciel-runtime] Not run…" notice | the call reaches Claude Code |
  | Turns | 1 | 2 |
  | Tool result | none (the turn ended) | `InputValidationError` |
  | Final answer | none | `FINAL_AFTER_TOOL_RESULT` |
  | File written | no | no |
  | Log record | drop | `incomplete_tool_call_forwarded` |

- **Unit tests:**
  - `test_emitted_tool_call_completeness`: an incomplete Edit is forwarded without `new_string`.
  - `test_dropped_tool_call_notice`: an incomplete review call relays as tool_use, with `lease_id` and `decision_id` absent and no notice. The thinking passback test now uses the history the client actually receives (text + tool_use).
  - Every Windows test file touching the tool relay passes.
  - `test_runtime_compaction_binding` caps the facade at 4980 lines, which is why the logic moved to `tool_schema`.

- **Linux, full unit suite (685 files):** the only failure was `test_tool_name_canonicalization`. Two of its tests asserted the old drop behaviour; they now assert forwarding.
  - The Kimi `exec` call with `{"js": ...}` is still never turned into a shell `cmd`. It is forwarded with `cmd` absent, so the client rejects it.
  - After that change the affected files pass on Linux.
- **Windows gap:** the Windows relay subset missed this file because its grep was too narrow. The full Linux run caught it.

# Not claimed

- A model can still repeat an incomplete call after the error result. That is now a visible retry inside the turn, not a turn end.
- Codex Responses relay paths had no missing-field drop, so they are unchanged.
