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

## Unfixed gap (code reading + extracted reproduction; not observed live)

A running lease whose owner launcher is gone is handled only by `parallelRecoverWorkers` (`register.js` ~6251-6278). It marks the attempt before the send and never retries within the same start ticket; a failed delivery (`isDelivered:false`, or the resume spawn denied when the hook's status read fails) leaves the lease running, holding its slot, until the next session start. Absent-fork settlement excludes `gone` owners. Failed recovery sends leave no durable record. Whether any reported case went through this path is not established.

## Next evidence for a reported case

The item id(s) the user saw not recover, the session, and the restart time; then that fork's transcript (look for "Work recovery: continue approved Work item") and the lease row in the workspace ledger.
