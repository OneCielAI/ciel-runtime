---
type: work-record
title: A fork model's gateway quota notice falls back to the configured model
description: The router recognizes CielAiRouter's "Individual quota reached" answer for a fork model, retries the request on the session's configured model and keeps doing so until the stated reset
tags: [router, cielairouter, quota, fork, walkie, andy]
timestamp: 2026-12-10T22:00:00Z
---

# Goal

Andy's session (G:\ciel-walkie) reported 2026-12-10 that its P4/P5 Work forks
did nothing. The user chose "자동 대체 코드": the router treats the gateway's
quota notice as a usage limit and uses the session's configured model until the
reset.

# Evidence before the change

- Walkie's P4/P5 fork model `_Walkie_P4-5` is a CielAiRouter gateway alias
  (`work_parallel_models.cielairouter`); main runs `_Walkie_P1-SAMA`.
- Three fork transcripts (agents a1308eca…, a013f7e3…, ab8cce40…) had model
  `gemini-4-hydrogen-high`, stop reason `end_turn`, 0 tokens and one text block:
  `⚠ Individual quota reached. Please upgrade your subscription to increase your
  limits. Resets in 76hXmYs.` The gateway answered HTTP 200 with an ordinary
  message, so Claude Code took the notice as the fork's answer.
- Walkie's router log shows the forks' requests as
  `model=ciel-runtime-cielairouter-_walkie_p4-5`, resolved to `_Walkie_P4-5`.

# Change

- New `ciel_runtime_support/fork_model_quota.py`.
  - `screen()` reads a streamed answer only until it can tell: the first
    non-text block, other text, an error event, or 16 KiB ends the screen; the
    bytes read are put back in front, so an ordinary answer is relayed byte for
    byte.
  - An answer that is exactly the notice (whole text, `Resets in …h…m…s`)
    records the model as out of quota until the reset (in this router process),
    logs `fork_model_quota_notice … action=fallback`, and the same request is
    opened on the configured model.
  - While the record holds, later requests for that model go to the configured
    model at once (`fork_model_quota_fallback … reason=recorded`).
  - Requests for the configured model itself are not screened: there is no
    other model, and main's own turns keep their first bytes unheld.
- `claude_router.open_final_request` routes the upstream open through
  `screened_open`, with the target from `resolve_requested_model(provider,
  config, None)` (the configured model's upstream id) and, for the fallback
  open, a new transient-retry scope of the same client request
  (`request_scope(final_config, provider)`).
- Request options for CielAiRouter do not depend on the model (only the
  `anthropic` provider strips per-model sampling keys), so the same body is
  valid for the configured model.

# Defect found by the E2E and fixed

The first router E2E run of the change answered the fork's first request with
HTTP 500: `transient retry operation is already committed or stopped`
([log](evidence/first-run-defect-router.log)). Reading the notice committed the
first open's retry operation, and the fallback open ran inside it. The unit
tests had used a fake opener and missed it. Fix: the fallback open runs in
`fallback_scope()`; a unit test now drives the real `transient_retry` both ways
(without the scope it raises "already committed", with it the configured
model's answer is relayed).

# QA

- Unit `tests/test_fork_model_quota.py` (8): exact notice parsing; fork model
  notice → fallback, recorded substitution, reuse after the reset; ordinary
  text, tool-use-first and quoted-notice answers relayed byte for byte; the
  configured model opened unscreened; other providers and unstreamed requests
  untouched; the real transient-retry scope; the Claude router hands the
  configured model's answer to the client and leaves main requests alone.
- Router E2E with a real `ciel_runtime.py serve` (isolated config, loopback stub
  gateway, fixture key) ([driver](evidence/quota-fallback-router-e2e.py)):
  - this change ([result](evidence/router-e2e-fix.json)): turn 1 (fork model)
    200 with the configured model's text, gateway saw `_Walkie_P4-5` then
    `_Walkie_P1-SAMA`; turn 2 200, gateway saw only `_Walkie_P1-SAMA`; turn 3
    (configured model) 200.
  - HEAD 98c8b4b ([result](evidence/router-e2e-head.json)): turns 1 and 2
    returned the quota notice text to the client.

# Limits

- The record lives in the router process; a router restart forgets it and the
  next fork request screens again (one extra upstream request).
- Only the HTTP 200 notice form is handled. Prody's gateway answered a
  different form on 2026-12-10, HTTP 400 `This API key reached its weekly usage
  quota (30%). Resets in 2d 3h 24m. Choose another allowed model after reset.`,
  for both `_Walkie_P1` (Prody's main model) and `_Walkie_P3`; falling back to
  the configured model would not help there. Not changed without a decision.
