---
type: implementation-journal
title: OpenCode provider-owned endpoint control
description: Route Console and Go operations through their documented API-family paths.
timestamp: 2026-12-15
tags: [opencode, endpoints, verification]
---

# Goal

Implement provider-owned control of model API-family endpoint paths for OpenCode Console and Go. Preserve configured plan/custom origin, explicit model protocol overrides, model-list endpoint and documented Gemini text translation. No catalog-supplied execution URL is trusted.

# Evidence

Official https://opencode.ai/docs/console/models/ and https://opencode.ai/docs/console/harnesses/ specify plan roots `/inference` and `/inference/go`, with `/openai/v1/responses`, `/openai/v1/chat/completions` and `/anthropic/v1/messages`. All text models may be served via provider translation. Raw catalog captured for the prior refresh has the same API-specific bases. Prior release used short `/v1/...` aliases; its stub E2E does not establish current public alias support.

# Implementation

- OpenCode adapter owns the API-family prefix in `operation_base_url`: plan root + `/anthropic` for Messages, + `/openai` for Chat and Responses, the bare root for models (`/v1/models`). `anthropic_base_url` and the new `probe_openai_base_url` hook return the same family bases, and `resolve_endpoint("chat")` follows the model's selected protocol. Go inherits this under `/inference/go`. Explicit model protocol overrides remain first. Configured custom roots are retained; catalog URLs are never executed.
- Generation, Responses compact and compaction already use the injected provider endpoint, so they reach the family URLs. Three helpers that joined `/v1/...` themselves now reach the same URLs through the provider hooks: native compatibility test (`anthropic_base_url`), endpoint probe (`anthropic_base_url` + `probe_openai_base_url`), and the Chat API-key probe (now asks the provider endpoint). Other providers keep their previous URLs (default hooks return the plain base).
- A first version added optional endpoint ports to helper port types; the Linux matrix rejected it (port field caps and the facade line budget). It was replaced by the hook design above without raising any budget; the facade stays at 4,980 lines.
- Advisor currently does not support OpenCode (empty advisor_transport policy), so its unreachable URL construction was not changed.

# QA

- Windows: OpenCode suites + architecture contracts + facade binding tests 404/404; Ruff and diff whitespace clean.
- Real app CLI→serve E2E: seven models, sixteen stream/non-stream/tool-roundtrip routes succeeded. Captured outbound URLs use `/inference/openai/v1/...`, `/inference/anthropic/v1/messages` and `/inference/go/openai/v1/...`, with no short generation aliases. [Capture](evidence/linux-cli/router-e2e.json), [transport map](evidence/linux-cli/router-transport-map.log).
- Real `ciel_runtime.py test 30 quick` E2E: Console Claude Haiku native, Console Kimi Chat via router, Go Kimi Chat via router — all exit 0 and Compatibility OK. Both endpoint probes and native/API-key checks use documented family paths. [CLI screens](evidence/linux-cli/compat-test-screens.txt), [full capture](evidence/linux-cli/compat-test-e2e.json).
- Both E2Es use a loopback stub/fake key in the reused host-HOME-unmounted Linux container, isolated config/HOME, non-loopback sockets blocked; HOME unchanged. No paid provider generation.
- Public unauthenticated POST `{}`: all six documented Console/Go routes returned HTTP 400 validation errors rather than 404. Old short aliases also returned 400 today. This corrects any impression that they are known broken; the implementation change explicitly follows the documented canonical paths, not a proven outage. [Public route evidence](evidence/public-route-check.txt).

- Linux Python 3.11 Publish matrix on the final design: router 1779, runtime 483, channel 649, unit 1801/1927/2189, real-backend 121 — all exit 0 ([summary](evidence/linux-parity-py311.txt)). The rejected first design's run is kept ([failed run](evidence/linux-parity-py311-first-design-failed.txt)).
- The endpoint-probe label still prints the standard suffix, e.g. `Anthropic Messages (/v1/messages)`, followed by the actual family URL; the URL is the one probed.

# Release and installed verification

- Source/published gitHead `992ee7b4025401f6ad489f96ecc1715864c5c681` pushed to theta.
- [Publish 49706305309](https://github.com/OneCielAI/ciel-runtime/actions/runs/49706305309): all ten jobs succeeded, including Python-minimum, all test groups, quality and publish.
- Published version `0.2.51-theta.20261216-031826.992ee7b`; registry gitHead checked against the exact commit before install.
- Installed to eight paths: local runtime HOME, local npm global, Celly, Grant, Prody, Betty, Poseidon workspace and Poseidon global. Each changed six package files. Existing local-only overlays retained by three-way merge on the five overlay-bearing targets; three remaining targets used the verified installer.
- All eight installed smoke runs passed 67/67, including the exact family URLs for all three protocols in both plans and native/probe family bases. [Summary](evidence/release-992ee7b/summary.json), [CI](evidence/release-992ee7b/publish-ci.json), [package](evidence/release-992ee7b/published-theta.json).
- Implementation, isolated actual-app QA, publication and installed-code verification complete. No live session/process restart; already-running processes are not claimed to have reloaded new routing code.
