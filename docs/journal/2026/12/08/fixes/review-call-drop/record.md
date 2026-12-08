---
type: fix-journal
title: Review calls dropped by the router
description: work_parallel_item_review calls without decision_id were dropped before the host; the turn ended silently and the model repeated them.
timestamp: 2026-12-08
tags: [work, review, router, tool-calls, thinking, sglang]
---

# Goal

H:/ciel-kimbob (router 9466, sglang RadixArk/Qwen4-35B-A3B-NVFP4) must be able
to record main's review decisions. A dropped tool call must be visible to the
model, and hidden thinking must return only to the reply it came with.

# Evidence (observed)

- kimbob transcript from 17:26Z: every reply was text like `n17 검수 승인합니다.`
  with `stop_reason end_turn`; the Stop hook blocked 9 times per turn, repeatedly.
- Router `tool-calls.jsonl`: 59 `dropped_tool_call_missing_required` events for
  `mcp__ciel-runtime-router__work_parallel_item_review`, `missing_required:
  ["decision_id"]`. The emitted input had lease_id, decision, evidence,
  expected_finalization_version and expected_review_pin.
- Router log: each drop was followed by `downgraded malformed Anthropic-compatible
  tool_use stop without emitted tool` (tool_use rewritten to end_turn).
- Schema (`work_parallel_schemas.py`) required decision_id. The review text
  (`mod_review_call`) names lease_id, decision, evidence,
  expected_finalization_version, expected_review_pin. The mod
  (`register.js` mainParallelReview) and REST both fill decision_id as
  `review:<lease>:<decision>`, but a streamed call is dropped before it reaches
  the mod.
- The 13 successful calls at 17:09Z also had no decision_id (transcript inputs).
  That response was logged at 11:09:19 local by `normalize_response` ("removed
  Anthropic thinking response blocks"), the non-stream JSON path, which has no
  missing-required drop; the mod then filled decision_id. Why that one request
  was non-streamed is not established.
- Passive capture of one sglang request (19:58:57Z, 40 messages): the
  thinking attached to main's first reply was the compaction summary's
  reasoning; the same 1,009-character thinking ("Let me do it now for all 4")
  was attached to all 18 later replies. Repository code: thinking records were
  one list per provider, the newest N attached to the newest N assistant
  messages of any request.

# Change

- `work_parallel_item_review`: decision_id is optional in the schema; the
  router derives `review:<lease_id>:<decision>` (`review_decision_id`, also used
  by REST).
- Stream relay: when every call of a reply was dropped for missing required
  fields, the turn gets the managed notice `router_dropped_tool_call_notice`
  naming each tool and its missing fields. Stop reason stays end_turn.
- Thinking passback: each record is keyed by the visible content the client
  received (text without whitespace, tool_use ids) and returns only to the
  history message with the same content; a reply with no visible content is not
  stored.

# Verification

- New tests: `tests/test_dropped_tool_call_notice.py` (7) and
  `test_decision_id_is_optional_and_derived`. On the base commit e3b3aee, 7 of 8
  fail; all pass after the change.
- Targeted: thinking passthrough, emitted-call completeness and finalization
  tests, 169 passed.
- Full groups, isolated temp config:
  - Windows ([windows-groups.txt](evidence/windows-groups.txt)): unit 5939 OK,
    router 1751 OK, channel 649 OK, runtime 460 OK.
  - Linux, reused container `ciel-runtime-test-py311`
    ([linux-groups.txt](evidence/linux-groups.txt)): router, channel, runtime OK;
    unit 2 failures in `test_runtime_paths`, the same two that fail on the base code
    with that container's temporary HOME.
- Installed-code smoke script (`installed-1208-smoke.py`, TEMP config, no CLI or
  router start) passed against the worktree source before release.

# QA

- Goal met in code and tests.
- Release: commit `9f16a5a105d9bedaf21ed36b5e57827c2f0f89b0`, CI run 48172467539
  (all jobs success, [publish-ci.json](evidence/release/publish-ci.json)), npm
  `0.2.51-theta.20261208-222503.9f16a5a` with gitHead equal to the commit and its
  sha512 integrity checked before install
  ([published-theta.json](evidence/release/published-theta.json)).
- Installed to the registered `CIEL_RUNTIME_HOME`, npm global, Celly
  (`G:/ciel-bridge-service`) and Prody (.12 u41): 666 files hash-checked, 18
  changed each, no restart ([installed-local.json](evidence/release/installed-local.json),
  [installed-prody.json](evidence/release/installed-prody.json)). This includes
  e3b3aee (first-byte timeout, native evidence scope).
- Installed-code smoke passed on all four
  ([installed-local-smoke.json](evidence/release/installed-local-smoke.json),
  [installed-prody-smoke.json](evidence/release/installed-prody-smoke.json)). The
  first Prody smoke attempt failed on an SSH transfer (exit 255); the rerun passed.
- Running routers (kimbob included) keep the old code until their sessions
  restart; no restart is done here.
