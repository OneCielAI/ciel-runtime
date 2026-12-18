---
type: Repair journal
title: SGLang no longer refuses Claude Code's tool search results
description: Send tool_reference parts to SGLang's Messages endpoint as tool-name text, and drop defer_loading, instead of forwarding parts it answers with 400.
timestamp: 2026-12-18
tags: [router, sglang, tool-search, tool_reference, test1]
---

# Goal

This was an open defect from the Test1 work. The SGLang router logs showed Claude Code requests refused with HTTP 400 `invalid_request_error: unsupported content part type: 'tool_reference'`.

Done means:

- the router no longer sends that part to SGLang;
- a real Claude Code turn that uses ToolSearch reaches its final answer without a 400;
- tool search stays active.

# Evidence before the fix

- **Live router logs.** `router-instances/9468-3872555c92df/router.log` held 66 such 400s; `9467-e033df3994a6` held 3. They ran from 2026-12-17T23:49 to 2026-12-18T02:40 local. Every `upstream_direct_http_error` in the 9468 log had this message.
- **Shape of the part.** The Test1 transcript (`E--test1/54110a9d…jsonl`) holds a ToolSearch `tool_result` whose content is a list of `{"type":"tool_reference","tool_name":"mcp__ciel-runtime-router__work_status"}` parts.
- **Tool search was on without any ciel-runtime setting.** Neither workspace config sets `enable_tool_search`, yet Claude Code 2.1.352 sent ToolSearch to a custom base URL.
- **E2E before the fix.** `tool_reference_e2e.py` ran against HEAD 3f0fb8e:
  - Setup: real Claude Code, this worktree's router `serve`, and an SGLang-shaped stub that refuses any tool_reference part with the same 400.
  - Claude Code offered ToolSearch plus a `DeferredToolPlaceholder` with `defer_loading`.
  - After `select:NotebookEdit`, it sent the tool_result with tool_reference parts three times. All three got 400.
  - Claude Code then turned tool search off for the turn. It sent all 18 tools and replaced the parts with "[Tool references removed - tool search not enabled]".
  - This matches the live log: 400s followed by requests carrying `tools=415` (264 such requests in the 9468 log).

# Change

- **`ProviderCapabilities.accepts_anthropic_tool_reference`** defaults to true. SGLang sets it to false because the evidence above shows SGLang refuses the part. The value is exposed through `ProviderAdapter.accepts_anthropic_tool_reference` and `ProviderContractProjectionApi`.
- **`protocols/anthropic_content.project_tool_references`** rewrites a request for such an upstream:
  - Each run of tool_reference parts becomes one text part listing the tool names. This also applies inside a tool_result.
  - `defer_loading` is dropped from the tools Claude Code sent, so the loaded tools stay callable on an upstream that cannot load tools by reference.
  - The caller's body is not mutated.
- **`normalize_provider_request`** applies it on the anthropic-messages wire when the provider does not accept the part, and logs `projected tool_reference parts as tool names`.
- **`content_to_text`** (the OpenAI Chat projection) now keeps the tool name. Before, a tool_reference part became an empty string, so the ToolSearch result reached the model empty.
- **Providers that keep the part:** the Anthropic and CielAiRouter gateway paths still forward it. This session runs ToolSearch through the gateway and loads deferred tools successfully.

# Verification

- **E2E after the fix (worktree, same stub):**
  - No request carried a tool_reference part.
  - The ToolSearch tool_result reached the stub as the text `NotebookEdit`, and no tool carried `defer_loading`.
  - Tool search stayed active (14 tools, ToolSearch still offered).
  - The turn ended on `FINAL_AFTER_TOOL_SEARCH` with `num_turns=2`, and every check passed.
- **Unit tests** in `tests/test_sglang_provider.py`:
  - the SGLang projection, including no mutation of the caller's body;
  - Anthropic still forwards the part and keeps `defer_loading`;
  - `content_to_text` keeps the names.
- **Related suites:** sglang_provider, architecture_contracts, runtime_compaction_binding and provider_contract_matrix pass on Windows. `ruff` is clean. The facade is 4960 lines, under its 4980-line cap.

# Deploy

- **Linux full suite** (container `ciel-runtime-test-py311`, 685 files): 0 failures.
- **Release:** pushed to theta as 62d9840 and installed with `0.2.51-hotfix.62d9840` (three-way merge, no restart) on:
  - home
  - npm global
  - Celly (`G:/ciel-bridge-service`)
  - Grant (elevated install, EXIT=0)
- **Installed smoke** (`installed_smoke_62d9840.py`) on all 4 targets:
  - the SGLang request gets the tool names, with no `defer_loading`;
  - Anthropic keeps the tool_reference parts and `defer_loading`;
  - the version and import path match the target.
- **Workspace credential isolation smoke** (`installed_smoke_3f0fb8e.py`) passes on all 4 targets with the new version.
- **Tool search E2E against the installed home:** passes and reaches `FINAL_AFTER_TOOL_SEARCH`.
- **Running routers** keep the old code until they restart. No session was restarted.

# Not claimed

- **vLLM, LM Studio and Ollama Messages endpoints:** no log evidence for any of them, so they keep forwarding the part. If one of them shows the same 400, set the same capability for it.
- **Prompt size:** when Claude Code falls back by itself it sends every tool. In the live log that was 415 tools, about 190k estimated tokens. This fix removes that fallback for SGLang. It does not change which tools Claude Code chooses to send.
