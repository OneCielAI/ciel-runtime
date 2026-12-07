---
type: implementation-journal
title: SGLang provider
description: New `sglang` provider for SGLang servers, native Anthropic Messages first with OpenAI Chat fallback.
timestamp: 2026-12-06T10:10:00
tags: [provider, sglang, local-inference]
---

# Request

User, 2026-12-06: add SGLang as a ciel-runtime provider.

# Facts the design rests on

- SGLang docs ([Anthropic-Compatible API](https://docs.sglang.io/docs/basic_usage/anthropic_api.md)):
  - `/v1/messages` is registered on every server without a flag.
  - The default port is 30000.
  - `--api-key` is checked as `Authorization: Bearer` only.
  - Tool calls come back as `tool_use` blocks only with a `--tool-call-parser`.
  - Thinking is mapped through `--reasoning-parser`.
- Local image `lmsysorg/sglang:qwen4` (sglang 0.5.24.dev1), read from its source without loading a model:
  - Routes include `GET /v1/models`, `POST /v1/messages`, `/v1/messages/count_tokens` and `/v1/chat/completions`.
  - `available_models` returns one card: `{id, root, max_model_len = context_len}`.
  - `/v1/messages` maps `tool_choice` `auto`, `any` and `tool`.
  - It refuses `redacted_thinking` history.

# Change

- `providers/sglang.py` adds `SglangProviderAdapter`, an OpenAI-compatible base like vLLM:
  - Native Anthropic Messages is the default (`native_compat=true`), with OpenAI Chat fallback.
  - Bearer-only auth with a `not-used` placeholder when no key is set; no `x-api-key`.
  - Catalog model selection is required (a single served model is auto-selected).
  - Remote-first context capacity reads the card's `max_model_len`.
  - Mid-conversation system messages are hoisted to top-level `system`.
  - The unreachable hint names `sglang serve` and port 30000.
  - Thinking is not marked preserved, so router-side thinking blocks are stripped as for vLLM. SGLang would reject `redacted_thinking` history.
- `tool_choice` stays forwarded, unlike vLLM: SGLang's Messages layer maps it.
- Registration:
  - Descriptor `sglang`, label "SGLang", aliases `sgl` and `sglang-local`.
  - Default base URL `http://127.0.0.1:30000`.
  - The provider is added to the vLLM-family lists:
    - OpenAI-compatible router providers;
    - native endpoint auto-detect;
    - provider options and sampling options;
    - `/v1` stripping for the native base;
    - LLM preset server-limit checks and messages;
    - output budget runtime capacity;
    - tool guard non-native set;
    - option-CLI help text.
- Compatibility:
  - `runtime_model_info_strategy="openai"`.
  - A tool-parser failure diagnosis names `--tool-call-parser` / `--reasoning-parser`.
  - The compatibility test prints `Mode: <provider>-native` for any native provider without a dedicated label.
- Provider notes in four languages (`ui_text.PROVIDER_NOTES`), `docs/Providers.md` (table, aliases, section) and README.

# Verification

- `tests/test_sglang_provider.py`: 9 tests covering
  - registration and aliases;
  - native/chat protocol selection;
  - bearer-only headers;
  - `/v1` stripping;
  - system hoisting;
  - single-model auto-select;
  - context from the model card;
  - diagnosis;
  - tool-guard set.
- `tests/test_provider_contract_matrix.py` was extended with the SGLang rows.
- 11 related provider and contract files: 385 passed, then 9/9 after fixing the new test's `ProviderConfig` call.
- Full router group (`scripts/run_test_group.py router`, 133 files, isolated profile): `Ran 1706 tests … OK (skipped=1)`.
- Wire E2E [evidence/wire-e2e.json.txt](evidence/wire-e2e.json.txt) used an isolated TEMP profile, no real credentials, and a stub that answers with SGLang's card and Messages shapes.
  - `base-url` auto-detected the Messages route, enabled native and auto-selected the served model.
  - The context limit read was 32768.
  - Requests carried `Bearer not-used` and no `x-api-key`.
  - The provider menu row was listed.
  - `ciel-runtime test 60 smoke` and `full` both ended `Compatibility: OK` (text, tool_use, tool_result).

# Not verified

- No real SGLang model answered. The local `sglang-qwen4-*` containers belong to another session's work. At check time all six had exited (the last with a JIT-cache `PermissionError`), so there was no live server to test against.
- The real-server check (`ciel-runtime base-url sglang http://127.0.0.1:30000` then `ciel-runtime test 180 full`) remains for when a server is up.
