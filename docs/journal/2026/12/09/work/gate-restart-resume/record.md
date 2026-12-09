---
type: verification-note
title: Gate checker keeps its cycle across a host restart
description: A restarted host counted its epochs from zero, so the router read them as activity and a fork run, dropped main's instructions and nothing re-armed the check; the first poll now says host_start and a session start continues a cycle main already gave instructions for.
timestamp: 2026-12-09T23:00:00Z
tags: [work, gate-checker, restart, ciel-work-mod, ganti]
---

# Goal

User order (2026-12-09): fix and deploy only the causes known from [Ganti gate checker runs once](../../diagnostics/ganti-gate-once/record.md).

- Cause 1 (compact without re-arm) is already fixed in theta `5e23924`; it only needs installing.
- Cause 2 (a restart ends the repeating cycle) is fixed here.
- Cause 3 (the 19:38Z–20:15Z stop) is unknown and excluded.

Done when: a real-CLI restart shows the cycle stopping before the fix and continuing after it, with no new instruction request; the mod suite and the Linux CI groups pass; and it is released and installed with a smoke.

# Cause

- `register.js` keeps `gateInputEpoch` and `gateForkEpoch` in the module. After a restart or reload they count from zero; a session start makes them `'1'` and `'0'`.
- `work_gate_policy.observe` compares them with the stored epochs of the previous process:
  - a different activity epoch is read as activity, so the idle window restarts;
  - a different fork epoch is read as a fork run, so the instruction epoch advances and main's instructions are dropped. This happens whenever Work forks ran in the previous process, which Ganti's did.
- A session start only calls `gateActivity()`; nothing arms a check. The cycle stays stopped until a person's turn ends, and that turn end asks main again.

# Change

Router:
- `work_gate_cycle.GateCycle.poll(host_start=, resume=)`.
  - `host_start`: takes the new process's epochs as they are, starts the idle window again, and ends a round the previous process was running (its actor ended with it).
  - `resume`: answers `resume_without_instructions` instead of asking main. A session start is not the trigger; main's turn end is.
- `work_mcp_tools`: the poll passes both booleans, and the schema lists them.
- `work_parallel_projection.PARALLEL_CAPABILITIES` adds `gate_resume`.

Mod (`register.js`):
- `gatePoll` replaces `gateObservation`. The first poll of a conversation by this module instance carries `host_start`, and only to a router that advertises `gate_resume`.
- After the session-start host phase, both the normal path and the retry path call `armGate($, {resume:true})`.
- The resume check first reads `work_side_gate_check` `status`. It goes on only when main's instructions are stored for the current instruction epoch. Otherwise it stops: no native list, no reconcile, no observation.
- A resume check leaves native reconcile to `scheduleNativeObservation`.

Tests:
- `tests/test_work_gate_cycle.py`, 5 new:
  - the defect without `host_start`;
  - `host_start` keeps the instructions and repeats after the interval;
  - `host_start` ends the previous round;
  - a fork after `host_start` still drops the instructions;
  - resume never asks.
- `tests/test_work_gate_unified_mcp.py`, 2 new through the MCP dispatch.
- `ciel-work/tests/work.test.ts`, 4 new:
  - resume continues;
  - with no stored instructions, a session start reads status only;
  - a router answer without instructions stops the check;
  - an older router gets neither argument.

# Verification

Real CLI E2E: [gate-restart-cli-e2e.py](evidence/gate-restart-cli-e2e.py).
- Setup: isolated config, loopback stub upstream, 1-minute interval.
- Sequence: person turn → instruction request → instructions stored → round 1 → `/exit` → router exits → relaunch with `--continue`.
- `--prior-forks` writes the stored fork epoch `'2'` while no router runs, as a previous process that ran Work forks leaves it.

| Run | After relaunch, no person turn | After a person turn |
| --- | --- | --- |
| [base](evidence/gate-restart-base/result.json) (`35fd273`) | no round in 245 s; gate record unchanged | round with the same instructions (epoch 0) |
| [base, prior forks](evidence/gate-restart-base-forks/result.json) | no round in 245 s | main asked again: second instruction request, instruction epoch 1 |
| [fixed](evidence/gate-restart-fixed/result.json) | round 2 72.1 s after relaunch, epoch 0, one instruction request in total | — |
| [fixed, prior forks](evidence/gate-restart-fixed-forks/result.json) | round 2 72.1 s after relaunch, epoch 0, one instruction request in total | — |

Other runs:
- [fixed-run1](evidence/gate-restart-fixed-run1/result.json) is not a result. I edited a comment in `register.js` during that run. The fixture CLI loaded the mod from the work tree and logged "ciel-work: reloaded" at 21:23:58Z, and the pending check of the old module instance ended. Later runs used a snapshot tree.
- The first version of the change failed 4 real-router tests in `tests/test_work_mod_real_backend.py`. The same 4 passed on the base tree.
  - Failures: status reads 5 > 4, `agent.list` at session start 4 > 3, and two review-flow orderings.
  - Cause: the resume check listed native agents and reconciled at every session start.
  - The status-first change fixed it: 4/4 pass.

Suites:
- `claude plugin test ciel_runtime_support/claude_mods/ciel-work`: 132 pass, 0 fail; `claude plugin validate` passed.
  - One earlier run had 1 failure in the observatory pane-clock test. Three reruns on the same tree all passed.
- Python gate tests (cycle, policy, MCP): 35/0.
- Windows mod-loading list (33 test files, on the final mod): 935 run, 0 failures, 39 skipped. Before the status-first change the same list had the 4 real-router failures named above.
- Linux (`python:3.11` container, with this change and the [receipt workspace mismatch](../receipt-workspace-mismatch/record.md) change):
  - the publish workflow's `npm test` groups: compileall OK; unit 5883 OK (205 skipped); router 1751 OK; channel 649 OK; runtime 460 OK;
  - the mod-loading list plus the review suites: 970 passed, 86 skipped.
- Installed smoke: [installed-1209d-smoke.py](evidence/installed-1209d-smoke.py). It passes on the fixed tree and fails on base (`poll()` has no `host_start`).

# QA

| Done-when item | Result |
| --- | --- |
| Cause shown | Done: epoch comparison in `observe`, no arm at session start; reproduced on the real CLI (base and base with prior forks) |
| Fix continues the cycle without a person turn or a new instruction request | Done: round 2 72.1 s after relaunch, epoch 0, in both fixed runs |
| Mod suite and Linux CI groups | Done: mod suite 132/0; Windows mod-loading 935/0; Linux unit, router, channel and runtime OK; Linux mod-loading 970 passed |
| Released and installed | Done: theta `6785b35` (`0.2.51-theta.20261209-232057.6785b35`), publish run 48426688861 success; local home, npm global, Celly and Prody installed (8 of 664 files changed), smoke passed on all 4; no restart |
| Ganti | Not installable from here: install path access-denied, no SSH trust |

# Release

- Commits `c11e038` (this change) and `6785b35` ([receipt workspace mismatch](../receipt-workspace-mismatch/record.md)) pushed to theta.
- Publish run 48426688861 succeeded: [publish-ci.json](evidence/release/publish-ci.json), [published-theta.json](evidence/release/published-theta.json).
- [deploy-1209d.py](evidence/release/deploy-1209d.py) checked the npm integrity and installed it, without restarting anything, into the local home, npm global and Celly: [installed-local.json](evidence/release/installed-local.json), [smoke](evidence/release/installed-local-smoke.json).
- Its Prody step stopped on an SSH exit 255. [deploy-1209d-prody.py](evidence/release/deploy-1209d-prody.py) retried it: [installed-prody.json](evidence/release/installed-prody.json), [smoke](evidence/release/installed-prody-smoke.json).
- Each install checked 664 files and changed 8. The smoke passed on all 4.
- The receipt fix's file matches the committed blob on all 4: [installed-receipt-fix.txt](evidence/release/installed-receipt-fix.txt).
- Running routers and sessions keep the old code until they restart. Restarting them is the user's decision.
- Ganti is not installed: the install path is access-denied and there is no SSH trust.
