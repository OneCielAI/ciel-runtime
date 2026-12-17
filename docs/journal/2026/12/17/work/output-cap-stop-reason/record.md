---
type: Repair journal
title: Preserve output-limit stop reason
description: Investigate hidden-only SGLang responses whose max_tokens ending is rewritten as end_turn or synthetic tool use.
timestamp: 2026-12-17
tags: [sglang, streaming, stop-reason, truncation]
---

# Goal

User screenshot 92 reports abrupt turns near large input and hypothesizes output-budget exhaustion. Verify actual stop-reason handling and preserve max_tokens without inventing a 500K input limit or changing production settings.

# Confirmed source finding

The native Anthropic streaming hidden-only recovery path could issue patched_message_delta(end_turn) without respecting upstream max_tokens. Empty/keepalive TaskList synthesis could likewise rewrite an output-limit finish as tool_use. The JSON normalizer preserves stop_reason. Mapping defect is confirmed in source; the original upstream inference cause still requires exact request/usage/stop evidence and is not inferred from input size alone.

The separate report file named in the screenshot was not found at its stated H:/llm/sglang path; screenshot is the report source, not a locally read document. Analysis/fixture implementation underway.

# QA and deployment

Implemented stop-reason preservation in native Anthropic SSE recovery, OpenAI SSE final mapping and JSON synthetic-tool policy. Output exhaustion no longer becomes successful end_turn or fabricated TaskList/EnterPlanMode. OpenAI length takes precedence even when actual tool fragments were emitted. No context/output budget or timeout setting changed.

Windows focused protocol/stream suites: 100 passed, 1 skipped, 31 subtests. Initial Linux equivalent: 99 passed, 1 skipped, 31 subtests (before final extra tool-fragment regression). Actual localhost RouterHandler HTTP socket fixture exercised native JSON, native SSE, OpenAI JSON, OpenAI SSE: all max_tokens=32 forwarded, stop_reason=max_tokens and output_tokens=32 preserved, no empty_end_turn notice, no fabricated TaskList. Raw wire evidence in private .local/tmp/sglang-stop-socket-evidence.json. Official Anthropic Python SDK 2.22.0 consumed all four actual HTTP routes successfully with stop_reason=max_tokens and output_tokens=32. Baseline 45a39bb streaming implementation on the same HTTP fixture reproduced native SSE end_turn plus misleading No work was performed text, while patched wire preserves max_tokens. Evidence .local/tmp/sglang-stop-sdk-evidence.json and sglang-stop-baseline-evidence.txt. Committed c69ef0a and installed locally to four paths as 0.2.51-hotfix.c69ef0a; actual installed RouterHandler fixture again passed all four routes. Theta push will include final delayed-launch race correction.
