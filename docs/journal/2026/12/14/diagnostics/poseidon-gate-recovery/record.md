---
type: Investigation Record
title: Poseidon duplicate checker and restart recovery
timestamp: 2026-12-14
description: Two gate checkers for one round on Poseidon (fixed), and the reported Work restart recovery regression (evidence and an unfixed lease-recovery gap).
tags: [work, gate-checker, restart, poseidon, celly]
---

# Goal

1. Find why Poseidon showed two gate checkers for one round (`ciel-work:gate-checker-fresh` and `gate-checker [10f7c6367a57]`), and fix it.
2. Check the user's report that Work items running before a ciel-runtime restart are not recovered again. Running sessions and boards are not restarted or changed.

# 1. Duplicate gate checker (fixed)

## Evidence (Poseidon, read-only)

- Both rows are real agents for one receipt `10f7c6367a57…`: subagent metas `a4fca66e4c2ef6c96` (created 19:27:09 local, UTC-6) and `a0328b468a1596b05` (19:27:36), both `agentType ciel-work:gate-checker-fresh`, description `Side gate-check 10f7c6367a57`. Their first prompts carry different claim generations: `ca95fce9…` and `6524abcd…`.
- First checker timeline (`a4fca66e4c2ef6c96.jsonl`): 01:27:16Z end_turn with prose ("현재 수신된 요청이 아직 없습니다"), no decision JSON → 01:27:17Z the host's correction arrives ("your answer was refused… side answer carries no decision JSON") → the checker works on and answers with decision JSON at 01:28:24Z.
- Second checker: spawned 01:27:34Z for the same round, interrupted 01:28:07Z.
- Router receipt (REST `/ca/work/api/v1/side`): `failure_category native_actor_ended`, `attempt_count 1`, processed.

## Cause (code, reproduced)

`pollSide` (side-intake.js) treats a gate actor whose `$.agent.list()` row is `completed` as ended (`sideActorEnded`, added in 158d6d4) and records `native_actor_ended`. A delivered correction leaves the checker `completed` until the queued message starts its next turn (`AgentStatus` doc: "a message may yet resume one, under the same id"). The pump ran in that gap, the router released the claim after 5 s, and the next claim (new generation) spawned a second checker while the first was still answering.

Harness scenario `gate-checker-correction-is-not-an-end` (tests/work_mod_harness.mjs) reproduces it on the unfixed file: `failedWhileResuming ['native_actor_ended']`, second checker spawned.

## Fix

- `correctSide`/`correctLater` stamp `actor.correctingSince` when the correction is delivered.
- `gateActorEnded`: within 5 minutes of a delivered correction a `completed` row is not an end; `failed`, `killed` and an agent gone from the list still are. After the wait the old reconciliation applies unchanged.

## QA

- New test `test_gate_checker_awaiting_its_correction_is_not_ended`: `resumed` mode → no failure recorded, one checker, its corrected answer committed (`resolved 1`); `never` mode → no failure inside the wait, `native_actor_ended` after it, round claimed again once (2 checkers in total). Fails on the unfixed file, passes with the fix.
- `test_work_mod_write_gate.py` 188 passed (32 skipped); `test_side_ack_gate` 18, `test_side_wait_check` 9; `claude plugin test` ciel-work 133/133.

# 2. Restart recovery report (not reproduced; one gap found)

## Confirmed

- Poseidon's launcher runs from the global npm path (`AppData/Roaming/npm/node_modules/@one-ciel-ai/ciel-runtime`, fb9f903, started 17:07:20 local). The workspace `.npm-global` copy that earlier releases installed is not what runs; the next release installs both paths.
- Poseidon had no running lease at its 17:07 restart: the last fork before it (n388 rework) finished 17:00:15. n390's fork at 19:47 is a new dispatch after its parent n389 changed at 19:45:44 (fork_starts: dispatched 19:46:19, started 19:47:24). `reserved_at` in the parallel REST is the item's creation time (`work_parallel_projection.py:144` → lease `created_at` from the node), not when a lease was taken.
- Celly, host reboot 13:23 (bugcheck, see the router-IO record): forks running then
  - n783 `a5f545d4` reported completion at 13:23:59 (state submitted) — no recovery needed.
  - n794 `a2a63bbf` reported completion 13:20:43 — no recovery needed.
  - n786 `a20d6316` had parked (question, waiting_input) at 13:12:59; after the reboot it received main's messages at 14:21 and continued, and at the 15:46 session restart it got "Work recovery: continue approved Work item n786 under lease 195cf119…" and continued.
  - n599 `a06fac27` also got the 15:46 "Work recovery" message and continued.
- `revival_refused` entries are refused SendMessage revivals from main/other plugins (`register.js` 3364-3371), not restart recovery.

## Gap found and fixed (code + tests; not observed live)

Before: a running lease whose owner launcher is gone (after a reboot) is handled only by `parallelRecoverWorkers`. It marks the attempt before the send and never retries within the same start ticket, so one failed delivery (`isDelivered:false`, or the resume spawn denied when the hook's status read fails) left the lease running, holding its slot and fencing its item, until the next session start. Absent-fork settlement excludes `gone` owners, and failed recovery sends left no record.

Fix (`register.js`):
- The recovery send's outcome is kept per start ticket: sending, delivered, uncertain (the send threw), failed (undelivered, or the deferred resume spawn refused, matched by exact `host_id` in `guardNativeForkResume`), resumed.
- `parallelRetryRestartRecovery`, on the existing pump before orphan revival: for a gone owner's running lease whose recovery failed, on the same lease and the same fork, it sends again. A fork listed pending/running is marked resumed; one listed ended is left to session.start's exit contract. Delivered or uncertain sends are never resent (X2 criterion 6). Same-launcher leases keep one attempt; absence settles them as before.
- A failed recovery is recorded (`restart-recovery`), each distinct reason once.
- No new timer or count limit, no slot release, no Work re-approval, no backend owner change.

Not done: after a successful recovery the lease owner stays `gone`; a resumed fork that later vanishes without reporting has no settle path in that ticket. Changing that needs a backend owner-takeover event with its own fence (not in this release).

Tests: `work.test.ts` 4 new (2 fail on the old file: one send where two are expected), real-backend scenario `gone-recovery-retry` (old 1→1→1 sends; fixed 2→3→3, lease keeps its slot, one lease per item), `claude plugin test` ciel-work 137/137, ciel-work-gate 11/11, `claude plugin validate` passed.

Whether any reported case went through this path is not established; Celly's 15:46 recovery messages were delivered.

## Next evidence for a reported case

The item id(s) the user saw not recover, the session, and the restart time; then that fork's transcript (look for "Work recovery: continue approved Work item") and the lease row in the workspace ledger.

# Release

- Linux parity on 34070cd (`git archive HEAD`): router 1765, runtime 464, channel 649, unit 1/3 1805, 2/3 1922, 3/3 2169, unit-real-backend 121 — all OK. Python 3.10: compileall, import smoke, pty race OK; unit 1/3 Ran 1778 with the two `setUpClass` node-missing errors only (container has no node; the GitHub runner does).
- Push `6be0838..34070cd` to theta; [Publish to npm run 49463242686](https://github.com/OneCielAI/ciel-runtime/actions/runs/49463242686) success (10 jobs); registry theta `0.2.51-theta.20261215-044605.34070cd`.
- `evidence/deploy-1214e.py` installed it to eight paths: npm-global, HOME runtime, Celly, Grant, Prody, Betty, Poseidon workspace `.npm-global`, and Poseidon's actual launcher path `AppData/Roaming/npm` (merged from its installed fb9f903). All eight installed-package smokes **54/54** (`evidence/release-34070cd/`), including `gate_checker_correction_not_an_end` and `gone_owner_recovery_retried`. No session or router restarted.
- Three-way merge kept local-only changes: Poseidon workspace `work_parallel_workspace.py` (as before); HOME runtime `work_parallel.py`, `work_parallel_mcp.py`, `work_parallel_stranded.py` (written 20:02:05 local by another change, not this release; this release does not touch those files).

# QA

- Gate checker duplicate: cause reproduced and fixed; test fails on the old file and passes on the fix; released and installed. A running session picks it up when its ciel-work mod reloads (next launch).
- Restart recovery: the reported regression was not reproduced in the evidence found (Poseidon had no running lease at its restart; Celly's 15:46 recovery messages were delivered). The gone-owner single-attempt gap is fixed and released. Not covered by a real claude.exe load; lease owner stays `gone` after a successful recovery (backend change not made).
