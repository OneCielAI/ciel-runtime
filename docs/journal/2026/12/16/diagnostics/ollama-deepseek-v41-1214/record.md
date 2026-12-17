---
type: diagnostic-journal
title: Ollama Cloud deepseek-v4.1-flash:1214-cloud support review
description: Read-only review of how the current build lists, selects and configures the 1214 snapshot.
timestamp: 2026-12-16
tags: [ollama-cloud, deepseek, review]
---

# Goal

User asked whether `deepseek-v4.1-flash:1214-cloud` (https://ollama.com/library/deepseek-v4.1-flash) is supported now. Review only; no code change.

# Official sources (no key)

- Library page: tag `1214-cloud`, 1M context, Text+Image, vision/tools/thinking.
- `GET https://ollama.com/api/tags`: lists `deepseek-v4.1-flash:1214` (no `-cloud` suffix), capabilities completion/thinking/tools/vision.
- `POST https://ollama.com/api/show {"model":"deepseek-v4.1-flash:1214"}`: architecture `deepseek_v41`, `deepseek_v41.context_length` 1,048,576, and `thinking: {"values": [false, "low", "high", "max"], "default": "high"}`. The 1017 and untagged entries publish the same thinking values.

# Real CLI in isolation (TEMP config, no key, inherited env removed)

- `cli models ollama-cloud` lists `deepseek-v4.1-flash:1214`.
- `cli model deepseek-v4.1-flash:1214-cloud` exits 0; current model saved as `deepseek-v4.1-flash:1214` (wire id equals the official catalog name); context detected from `/api/show` 1,048,576; `num_ctx_max` 1,048,576; capabilities saved; Codex input modalities text+image.

# Gaps found

- Thinking levels: `/api/show`'s `thinking` field is not read (`providers/ollama_runtime.py` extracts context, capabilities and architecture only). Architecture `deepseek_v41` and the `deepseek-v4.1-` name match no profile in `ollama_thinking.py` (the DeepSeek rule matches `deepseek4` / `deepseek-v4-`). Result: `effort_level` empty, `ollama_think_levels` empty, Codex `supported_reasoning_levels` empty, no `claude_code_supported_capabilities`; `OllamaThinkingPolicy` returns `think: true` for low, medium, high, xhigh and max alike (false only when disabled). What Ollama does with `think: true` for this model was not verified.
- The module docstring stating `/api/show` does not publish accepted think levels no longer matches the live response.
- Offline default list contains `deepseek-v4.1-flash:1017-cloud` but not 1214; it appears only through live discovery.

# Not verified

No authenticated or paid generation request was sent.
