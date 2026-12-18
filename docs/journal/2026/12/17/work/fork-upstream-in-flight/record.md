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

# Test1 follow-up: goal sent back to planning (2026-12-18)

The user reported that Test1 still did not dispatch forks after `deb623c` was installed.

## Measured

Session `ea91d74c…`, read only:

- `ciel-runtimectl work capacity`:
  - P3 slot free (0/1), total 0/2
  - `no_candidates`: "free slot but no runnable item (goal in planning 15)"
  - `launches: []`
- Coordination archive in the current scope:
  - the last forks are n176/n177/n178, all `main accepted` or closed by 22:15Z
  - nothing was reserved after that
- Main transcript:
  - 02:45:36Z `work_plan_set` n218 (17 steps), then 02:45:40Z `work_execute` → executing.
  - 02:45:46Z `work_node_update(n220, status=in_progress, note=…)`. The note change returned n218 to planning, and the reply carried the `scope_planning` text plus "Next runnable item: n221".
  - Main then did n220–n222 itself (Playwright, `work_node_update` done/in_progress).
  - Every Stop block said only "next item is n222". It never said the goal was in planning or that `work_execute` was required.
  - From 02:59Z main repeats the same four Bash commands in a loop.

So in this window no fork could be dispatched: the goal was in planning. This is the cause for the present session. It is not the start-delay case from n159/n158.

## Change

- `register.js` Stop continuation: when the next item's goal is the active goal and is in planning, the block now carries the new managed text `mod_stop_goal_planning`. That text names `work_execute(root_id=<goal>)` and says a note change returns the goal to planning.
- `work_workflow_prompts.scope_planning` now names `work_execute(root_id={root})` and says the listed next item is not dispatched while the goal plans.
- No block, approval or setting was added. Auto approval is unchanged. The guidance only names the existing call.

## QA

- New `stop-goal-planning` harness scenario:
  - planning: the block names `work_execute(root_id=n1)` and leaves no unfilled placeholder
  - executing: the call is absent
- `test_work_mcp_tools` asserts the exact call in the scope reply.
- Results:
  - Windows: stop subset 32 OK (13 skipped as retired), test_work_mcp_tools 38, test_work_texts 13
  - Linux: test_work_mod_write_gate 233 OK (32 skipped); test_work_mcp_tools, test_work_texts, test_work_fork_api_retry and test_work_runtime_observer OK
  - Engine: ciel-work 136/0, ciel-work-gate 11/0
- Real Claude Code 2.1.352 load: both modules loaded, 0 `failed to load`. `register.js` sha256 is `78999b06…11eb`.

# Deployment

- **`deb623c`** (fork in-flight retry hold, artifact/scheduled guidance):
  - theta publish run 50212229729 succeeded
  - npm theta is `0.2.51-theta.20261218-030629.deb623c`, gitHead `deb623ca…800f`
- **`b394669`** (planning-goal guidance):
  - installed first, because the user asked for the fastest deploy
  - the version is `0.2.51-hotfix.b394669`, installed to the registered home, global npm, Celly and Grant (elevated) with three-way overlay preservation
  - no session was restarted
- **Installed smoke `installed_smoke_1218.py`:** 10/10 checks pass on all four targets (Grant elevated):
  - version and load path
  - the observer tracks a fork request and clears it
  - retry `upstream_in_flight`
  - mod wait
  - artifact SHA guidance
  - scheduled and planning registry texts
  - `scope_planning` call
  - gate texts identical
- **Real load:** the installed home mods loaded in Claude Code 2.1.352, 0 `failed to load`.
- **Theta:** `b394669` was pushed to theta, publish run 50215655368.
- **Sessions:** running routers and sessions keep the old code until they restart. The Test1 main reads the new Stop text only after its Work module reloads or the session restarts.

# Not claimed

- The SGLang latency itself is outside this change, and no timeout was changed.
- The gateway-side faults seen in the same window belong to CielAiRouterGateway, not this repository: stale ACP session reuse and the `thinking.adaptive.display` 400.
- Whether a guided main will now leave reserved items to their forks can only be observed in a live session after installation.
