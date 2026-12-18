---
type: Repair journal
title: Fork retry waits for in-flight upstream requests
description: Stop stacking Work fork retry messages while the router still holds the fork's upstream request, steer completion artifacts to SHA-256, and tell main what a scheduled fork reservation means.
timestamp: 2026-12-17
tags: [work, retry, kimbob, test1, start-delay, artifact]
---

# Goal

Screenshots #101 (Test1) and #102 (Kimbop). Fix the defects that were measured, then deploy locally and to theta without asking and without restarting running sessions.

- Kimbop: after `server_error` on n259, retries 2/20 to 5/20 were queued into the fork but never consumed.
- Kimbop: forks repeatedly sent a file path or a commit ID as the completion `artifact`. The router refuses anything but a 64-character lowercase SHA-256.
- Test1: n159 and n158 were reserved as P3 with a 300 s start delay. Main implemented and completed both before the delay ended, so both reservations were released unlaunched (`started_at` null).

# Cause (measured)

- The retry chain in `register.js` counts each silent window after a retry as an attempt. Meanwhile the fork's own upstream request is still open: the SGLang backend at Kimbop answered after up to 600 s, with 504s and about 4.57 M pending tokens on 2026-12-17. The host therefore queued new retry messages into a fork that was still waiting for its previous request.
- The completion contract said "SHA-256" only in the router's refusal. The fork rules (`mod_fork_rules`) did not say what goes in `artifact`.
- The scheduled-dispatch reply was a code literal ("Do not call Agent for this item"). It said nothing about main implementing the reserved item itself during the delay.

# Change

- `work_runtime_observer.py`: the router counts `/v1/messages` requests in flight per (`x-claude-code-session-id`, `x-claude-code-agent-id`). `is_fork_request_in_flight(scope, agent_id)` reads that count.
- `work_fork_api_retry.inspect_running_forks`: rows still awaiting a reply get `upstream_in_flight: true` while the router holds that fork's request. `work_parallel_projection` passes the flag through.
- `register.js` `armForkApiRetryTimer`: while `upstream_in_flight` is set, the chain waits without counting a window or sending a retry. Counting resumes when the request ends. Cadence and the 20-attempt limit are unchanged.
- `work_texts.py`:
  - `mod_fork_rules`: the completion `artifact` is the SHA-256 of the produced file bytes. Paths and commit IDs go in `evidence`. `detail.workspace` is omitted when no worktree is bound.
  - New `mod_dispatch_scheduled`, moving the scheduled reply into the managed registry. It tells main the delay is not a fault and that main should not implement or complete the reserved item meanwhile. If main must do the item itself, it first releases the reservation with `ledger_takeover`. This is guidance, not a block.
- `work_parallel_schemas.py`: the completion `detail.workspace` description states omit/null when unbound.
- Both `texts.generated.js` files were regenerated.

# QA

- **Header identity, real Claude Code 2.1.352 against a loopback stub upstream** (fixture key, isolated `CLAUDE_CONFIG_DIR` under TEMP):
  - The subagent request carried `x-claude-code-agent-id: adf1451c8c8fd6530` under the parent's `x-claude-code-session-id`.
  - The subagent transcript was `subagents/agent-adf1451c8c8fd6530.jsonl`, which is the same ID the lease `host_id` uses.
  - Both router dispatch paths (`router_http.py:1685` and `:1858`) wrap the request in `observe_runtime`. `path` is already stripped of `?beta=true`.
- **Real module load, same stub:** `ciel-work@inline loaded` and `ciel-work-gate@inline loaded`, `session.start settled`, 0 `failed to load` lines. Final `register.js` sha256 is `fb5200d8…7948`.
- **Engine plugin tests:** ciel-work 136 pass / 0 fail, ciel-work-gate 11 pass / 0 fail.
- **Windows:**
  - test_work_runtime_observer 5
  - test_work_fork_api_retry 6
  - test_work_texts 13
  - test_work_parallel_mcp 64
  - write-gate start-delay 10
  - write-gate retry/upstream 14 (2 skipped as retired)
- **Linux Python 3.11 container:** the same modules plus test_work_fork_start_delay (5) and test_work_fork_start_trace (8) pass. The write-gate subset ran 24, all passing (2 skipped).
- **Full suites:**
  - test_work_mod_write_gate: Windows 232 OK (32 skipped), Linux 232 OK (32 skipped)
  - test_work_mod_real_backend: Linux on the final bytes 121 OK (4 skipped); Windows 121 OK (3 skipped), but that run started before the last `register.js` text edit
  - ruff and `git diff --check` clean
- **New regressions:**
  - observer tracks an unbound subagent
  - retry inspection flags in-flight only while the router holds the request
  - harness scenario `fork-api-retry-waits-while-upstream-in-flight`
  - the scheduled reply carries the registry text with every placeholder filled

# Not claimed

- The SGLang latency itself is outside this change, and no timeout was changed.
- The gateway-side faults seen in the same window belong to CielAiRouterGateway, not this repository: stale ACP session reuse and the `thinking.adaptive.display` 400.
- Whether a guided main will now leave reserved items to their forks can only be observed in a live session after installation.
