---
type: implementation-journal
title: OpenCode December 15 catalog refresh
description: Refresh Console and Go from official documentation and unauthenticated model metadata, including context limits.
timestamp: 2026-12-15
tags: [opencode, models, context, verification]
---

# Goal

Update both OpenCode provider catalogs and model capabilities/limits from current official sources, preserving user-selected models, budgets, output settings, credentials, custom URLs and explicit endpoint overrides. Verify through isolated tests and actual CLI/router interaction before release.

# Sources and observations

- https://opencode.ai/docs/zen/ — Console models and translated text APIs.
- https://opencode.ai/docs/go/ — Go models, client/session requirements and usage.
- https://opencode.ai/inference/v1/models — HTTP 200 without authentication; 129 rows, 85 chat.
- https://opencode.ai/inference/go/v1/models — HTTP 200 without authentication; 38 rows, 32 chat.
- Local task date is December 15; network capture UTC is December 16 00:26Z.
- Raw response SHA256: Console `5fc105b4411318c78502c04b2dbab3fdb8b3e816c6ecb49cdf1d47f52535ff62`; Go `61af9fdff9792284d1f637ad6637b9b2411e8adede79b1d14c86383a47c53e2f`.
- Console adds Qwen3.8 Omni Flash, Muse Ember 1.1 Free, Flint 1.1 Free, GPT-6.3 Astra and DeepSeek V4.1 Flash Fast; Go adds Muse Ember 1.1 Free and DeepSeek V4.1 Flash Fast.
- Console no longer lists GPT-5 Nano, Flint 40B Free, Seaglass Alpha Free or Tinsel Alpha Free. Saved selections will not be deleted.
- Step-5 now advertises low/medium/high/xhigh/max effort, structured output and sampling; MiniMax M4 advertises additional video input modalities. Audio/video metadata does not imply runtime media conversion support.
- Existing retained model context/input/output limits are unchanged in this capture. Newly added limits must come from the API, not model-name inference.
- Documentation table and live API differ: GPT-5 Nano, Kimi K2.5/K2.6 and Tidepool Alpha Free appear in the Console table but not the live catalog; SubQ Savant is shown as Chat in the document but recommends Responses in the API. Availability/routing follow the API; no invented capacities for doc-only entries.

# Implementation

- `providers/opencode_catalog.py`: Console 85 / Go 32 chat cards regenerated from the raw API (limits, modalities, capabilities, per-API capabilities/compatibility incl. new `tools.async`). Frozen 2026-11-15 legacy maps unchanged (AST-equal to HEAD). New separate `*_RETIRED_MODEL_PROTOCOLS` keep routes for chat models dropped after that freeze (Console: seaglass-alpha-free→chat, tinsel-alpha-free→responses; Go: none). GPT-5 Nano and Flint 40B Free were already in the frozen legacy map.
- Adapters: `select_protocol` order is card → current snapshot → retired → legacy → name fallback.
- `config_migrations.py`: additive marker `opencode_chat_catalog_additive_20261215` appends only new chat models; saved current/custom models, URLs, endpoint overrides, keys and context settings are untouched; retired choices are not deleted.
- Fixture `tests/fixtures/opencode-catalog-20261215.json` holds all 167 projected rows; the 2026-12-07 fixture is kept unchanged. Defaults, headers and request identity unchanged.
- `docs/Providers.md` lists the new models with official context/input/output limits and the doc/API differences.

# QA

- Independent check: raw API → projection equals the fixture (Console 129, Go 38) and the chat metadata equals the raw chat subset (85/32).
- Windows: focused OpenCode suite 113/113 ([log](evidence/windows-focused.log)); 31 OpenCode-referencing test files 939/939 (42 skipped).
- Linux Python 3.10 container: focused suite 113/113.
- Linux Python 3.11 container, Publish matrix: router 1773, runtime 483, channel 649, unit 1801/1927/2189, real-backend 121 — all exit 0 ([summary](evidence/linux-parity-py311.txt)).
- Ruff and `git diff --check` clean.
- Real application E2E (Linux container, isolated HOME/config, fake key, outbound HTTPS mapped to a loopback stub serving the new fixture, all non-loopback sockets blocked; [driver](evidence/opencode-1215-e2e.py)): `ciel_runtime.py cli models`, `cli model`, then `serve` with Anthropic Messages client requests for 7 models (5 new + Step-5 + Gemini translated route). All 16 routes returned STUB_OK (stream and non-stream, Gemini tool_use→tool_result two-turn). Saved `max_model_len` equals the official context for each (1,050,000 / 1,000,000 / 262,144 / 1,000,000 / 1,048,576 / 1,000,000 / 1,048,576); input limit saved for GPT-6.3 Astra (922,000) and Step-5; explicit output 32000 kept; wire output never exceeds the card ceiling; Step-5 sends the configured `medium` effort; HOME unchanged. [CLI screens](evidence/linux-cli/cli-screens.txt), [full capture](evidence/linux-cli/model-card-e2e.json), [transport map](evidence/linux-cli/transport-map.log).

# Release and installed QA

- Source commit `6c13c62`; evidence follow-up / published gitHead `574f3084b3442f347b544268a3a8ed50bc4c23ed` pushed to theta.
- [Publish run 49689530605](https://github.com/OneCielAI/ciel-runtime/actions/runs/49689530605): all 10 jobs successful, including Python-minimum, router, runtime, channel, three unit shards, real-backend, quality and publish.
- Published version: `0.2.51-theta.20261216-012321.574f308`. Registry gitHead checked against the exact commit before installation.
- Installed to eight paths: local runtime HOME, local npm global, Celly, Grant, Prody, Betty, Poseidon workspace and Poseidon global. Existing local-only changes retained by three-way merge on the five overlay-bearing paths; the remaining three used the verified installer. Each install changed six package files. No session/process restart.
- All eight installed-code smoke runs passed 65/65 checks, including the new catalog counts, exact limits, retired-model routing and additive migration presence. [Deployment summary](evidence/release-574f308/summary.json), [CI](evidence/release-574f308/publish-ci.json), [published package](evidence/release-574f308/published-theta.json).
- Source/isolated-app QA and installed-code QA complete. Already-running processes were not restarted, so this does not claim that they reloaded the new catalog in memory.

# Boundaries

Catalog availability does not prove account or region access. No real key, paid generation, account setting change or running-session restart.
