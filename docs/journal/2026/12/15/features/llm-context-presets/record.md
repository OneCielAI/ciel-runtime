---
type: implementation-journal
title: Intermediate LLM context presets
description: Add selectable 640K and 768K context targets between 512K and 1M.
timestamp: 2026-12-15
tags: [llm-options, context, presets, verification]
---

# Goal

User requested context choices near 600K and 800K aligned to multiples of eight. After the user clarified that the displayed sizes themselves should be conventional aligned values rather than 600/800, use the existing binary K convention: 640K = 655,360 tokens (10 × 65,536), 768K = 786,432 tokens (12 × 65,536). Both are multiples of 16 and 8; the earlier 600K/800K draft was not published. Expose both on every LLM-options surface without changing existing selections or provider capacity guards.

# Implementation

- `llm_presentation_data.py`: new `long-context-640k` and `long-context-768k` presets between 512K and 1M, with 640K/768K slider labels, English/Korean/Japanese/Chinese text, the same 600,000 ms preset timeout as 512K/1M, and membership in the context-heavy set.
- `llm_presets.py`: aliases `640k`/`768k`, `long-…` and `context-…`. Provider tables follow the 512K row exactly except for the size: Ollama `num_ctx=auto`, min 262,144, max 655,360/786,432; standard and NVIDIA-hosted `context_window` 655,360/786,432 with a 16,384 reserve; Anthropic timeout only (Claude Code manages context there).
- `provider_context.py`: inference and recommendation map a configured window or model capacity ≥ 655,360 to 640K and ≥ 786,432 to 768K, below 1M. Required server context is 655,360/786,432.
- Router `llm_options` tool description and `/llm` slash-command help list the new ids. The TUI menu, the `/llm` slider, REST `/ca/config/llm` and the web dashboard all read the shared catalog, so no surface-specific code changed.
- Existing capacity caps still apply: a 65K or 200K model is capped exactly as it already was for 512K and 1M, which a new test pins.
- The separate "Context setup" selector (compact/balanced/project/full) was not changed.

# QA

- Windows: the new suite plus the existing preset, live-option, vLLM/Ollama, timeout, OpenCode and architecture suites — 467/467.
- Real router in isolation (TEMP config, placeholder key, refused loopback upstream, inherited env removed): REST `/ca/config/llm` listed 512K → 640K → 768K → 1M. In the web dashboard (Playwright), selecting and applying 640K saved `context_window` 655,360 and reserve 16,384; applying 768K saved 786,432 and reserve 16,384 for a 1,050,000-token model. The router answered `window 768K; reserve 16K`. The test router was stopped after its command line was confirmed. [640K screenshot](evidence/web-preset-640k-applied.png), [768K screenshot with list](evidence/web-preset-768k-applied.png), [REST before](evidence/config-llm-before.json), [REST after](evidence/config-llm-after-768k.json), [driver](evidence/llm-presets-router.py).
- Max output stays 8,192 after either preset, the same as the existing 512K/1M presets do on this provider.

- Linux Python 3.11 Publish matrix on the 640K/768K code: router 1779, runtime 483, channel 649, unit 2014/1733/2177, real-backend 121 — all exit 0. An earlier run of the unpublished 600K/800K draft was stopped and discarded.

# Release and installed verification

- Commit and published gitHead `53efee5c300c4836c30595ea5daacf4a9466451c`, pushed to theta.
- [Publish 49727438890](https://github.com/OneCielAI/ciel-runtime/actions/runs/49727438890): all ten jobs succeeded, including Python-minimum, every test group, quality and publish.
- Published version `0.2.51-theta.20261216-055126.53efee5`; registry gitHead checked against the exact commit before install.
- Installed to eight paths: local runtime HOME, local npm global, Celly, Grant, Prody, Betty, Poseidon workspace and Poseidon global. Each changed seven package files; local-only overlays retained by three-way merge on the five overlay-bearing targets.
- All eight installed smoke runs passed 69/69, including preset order 512K → 640K → 768K → 1M, the 640k/768k aliases, inference, required context and an applied 768K preset writing 786,432 with a 16,384 reserve. [Summary](evidence/release-53efee5/summary.json), [CI](evidence/release-53efee5/publish-ci.json), [package](evidence/release-53efee5/published-theta.json).
- No running session or router was restarted; already-running processes show the new choices after they reload.
