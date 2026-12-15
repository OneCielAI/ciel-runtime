---
type: implementation-journal
title: Work dispatch completion race and legacy submitted recovery
description: Fix remaining Andy lease recovery defects, reduce preflight computation cost, and correct upload size diagnostics.
timestamp: 2026-12-15T11:30:00-06:00
tags: [work, recovery, dispatch, compaction, diagnostics]
status: in-progress
---

# Goal

User requested fixing all remaining diagnosed defects and pushing the release. Scope:
- Do not start delayed Work forks after the assigned item completed or disappeared.
- Main taking an unbound reservation must not leave a re-reservation gap before completion.
- Legacy submitted artifact leases without review or stranded sidecars need an official retirement path; preserve workspaces and never mark unfinished board work completed merely to empty the ledger.
- Reduce repeated full-request estimation cost in prompt_compaction without changing the token estimator or provider policy.
- Log actual serialized upload bytes, not a different JSON encoding's length.

The DeepSeek server-side TLS closure remains a distinct unresolved upstream failure. These changes are not claimed to fix it. Grant malformed gate reports and the user-corrected P1 model setting are separate from these confirmed code defects.

# Baseline

- Worktree fix/router-io-20261214 at 04fdf78, theta 7623312.
- Andy report lease b247074b / n3622 already manually repaired, remains done. b43c6ad handles terminal stranded sidecars but leaves 20 older submitted leases with no sidecars (11 leases on removed items, 9 on existing unfinished items).
- Live n3524: main completion succeeds with board version17007 at03:11:55Z, lease e2710261 reserved against17006 at03:11:53Z and launched03:13:11Z. Its later main_takeover evidence confirms item already done.
- Delayed start code checks lease state and policy, not latest board state.
- Baseline compaction synthetic1497 messages:55.7s,870 full-body estimates.

# Implementation

Compaction and upload size (commit 4b453b7):
- `prompt_compaction._budget_suffix_start` binary-searches the longest fitting suffix. Removing items never increases the JSON estimate, so the cut is the same as the linear scan's. Used by both the Anthropic and Responses paths.
- Same synthetic body (1,497 messages, 1.70M estimated tokens, budget 1,032,192, Python 3.14.2): **55.7 s / 870 estimates → 1.7 s / 14 estimates**, 865 retained messages both times.
- The three `upstream_retry` entrypoints log `len()` of the exact bytes they send.
- On the HEAD code, the new tests fail: the suffix tests error (no helper) and the bytes test fails on all three entrypoints. With the fix: 27/27 pass.

Delayed launch (register.js + router):
- `parallelLaunchReserved` calls the new `launch_preflight` event right before spawn when the router advertises it (`PARALLEL_CAPABILITIES`). If preflight says the item is not runnable, no fork starts.
- The router checks the current board: item removed, `dispatch_refusal` (done/blocked/wait/approval) for a worker, `_resume_approval_error` for a resume. On a refusal it releases the reservation through the existing `_release_failed_reservation` path.
- A router without the capability keeps the old behaviour.
- Harness: on the old register.js the new item-done scenario spawns a fork (fails); with the fix it does not. Mod suite (`claude plugin test`): 137/137.

ledger_takeover:
- Instead of deleting the reservation (which let the pump re-reserve the item before main's `status=done` committed), it moves the lease to the existing slot-free `main_takeover` fence. The fence blocks re-dispatch, holds no slot, and does not block completion.

Legacy submitted leases:
- `_retire_unjournaled_submitted_lease` closes a submitted lease with an artifact, no review and no stranded row, only when its board item is done or removed. It is recorded as "Closed unreviewed", never approved. The board is not changed and the workspace stays as recorded.
- Leases whose items are still unfinished on the board are not touched automatically.

# QA and release

Verified so far:
- Python finalization + MCP tests: 211 tests /154 subtests pass. Related18 suites:257 tests /41 subtests pass (agent report; logs to collect).
- Real isolated launcher E2E (stub upstream/fake key/config under TEMP) passed: n2 reserved, main marks it done during30s delay, run retired31.7s after reservation, no n2 fork request reaches stub. Control n3 stays pending and its native fork starts after30s, reaching stub. Transcript/screens and result JSON saved under evidence/launch-preflight-e2e.
- Guard detail: live ~/.claude/settings.json unchanged (mtime Dec10); live ~/.claude.json changed during the run, so guard_unchanged is false. It contains no E2E scratch/project reference. Other sessions were running; cause of that file change is not established. Do not claim all guards unchanged.

Surface exposure (commit 1b6572e):
- REST `parallel-item-review` accepts `decision=close`, which requires evidence. `/parallel` lists `parallel_unreviewed` (lease_id, item_id, priority, state only), which is also in the OpenAPI schema and the 5 s poll fingerprint.
- An unreadable ledger leaves that list empty instead of failing the whole view. A Mock-ledger fixture hit this on Linux u1 (18 errors); fixed and rerun, u1 1801 OK.
- ctl `review-close LEASE EVIDENCE`, the menu cleanup row choice "Close unreviewed …" (pinned to the ledger version), and the web "Unreviewed submitted results" section.
- Operation-reconcile answers close as applied, not_applied or not_observable.
- Browser check (fixture server with the real rendered UI, Playwright): Parallel tab shows "Unreviewed submitted results (1)". Close → reason → confirm dialog → POST `parallel-item-review` `{decision:"close", evidence, lease_id}` → section gone. Screenshots: evidence/web-close-unreviewed-confirm.png, -after.png.

Betty fork-diagnosis (commit 77b423d):
- Measured: main said a fork was running. When asked for proof, it called fork_diagnose at 20:34:35Z and got native_status "running" last observed at 20:14:08Z. The fork reported at 20:39:03Z and ended at 20:39:24Z. The "awaiting review" note reached main at 20:41:34Z.
- Fix: a pending/running observation older than FRESH_SECONDS (30 s) is reported as `unknown_stale`, with `native_status_observed` and `native_seen_age_seconds`. Ended states are reported as observed. The tool description says not to report a fork as running from a stale observation.
- The new test fails on 1b6572e and passes with the fix.
- Open: the 2 m 10 s between the fork's end and main's notice is unexplained. Betty's router log does not record the delivery step.

Tests:
- Linux parity (py311 reused container): router 1766 OK, runtime 483 OK, channel 649 OK, u1 1801 OK (after the fix), u2 1925 OK, u3 2188 OK, rb 121 OK.
- Mod suite: 137/137.
- 4 `test_prelaunch_work_settings_pin` tests error with my file runner (stdin pseudofile) at HEAD 4b453b7 too, so this change did not introduce them. They pass with pytest -s.

Poseidon late-waiting cleanup (f0a45e9):
- Direct SSH readings: receipt446a3543 actors a3b4ff373c54d71a2 and a568b21da552c4aa9 both ended at11:15–11:17Z, meta finished=true, with no transcript rows afterward. UI still shows waiting. No owned background tool was found. Exact engine transition at retirement was not captured, so the original trigger remains unproven.
- Confirmed host lifecycle gap: retirement discarded all cleanup tracking on the first completed observation. A later waiting row therefore had no cleanup path until reload.
- Both cleanup paths now retain a bounded settled-id watch (200). The existing side pump checks at most once/minute; only retired owned side actors listed waiting are stopped, maximum3 late attempts. Current event/correction actors, main, Work forks and completed rows are excluded.
- Fail-first harness reproduces completed→waiting: old code sends no stop; new code stops it; refusals stop at3 attempts and emit debug evidence. Mod suite137/137 and side/gate Python299 tests pass (including skips recorded in suite output).
- Live engine effect is not yet verified. Installation alone must not be called removal of the existing zombie.

Release:
- Pushed f0a45e95452ac6d9e27b1304fd8c8ecd9672b1d7 to theta and fix/router-io-20261214.
- Publish run49659453649: all10 jobs success (including Python3.10 minimum).
- Local py310 first run had59 failures including deleted cwd; rerun has only2 missing-node setup errors, same as7623312 baseline. GitHub Python3.10 job passed.
- Exact published version `0.2.51-theta.20261215-222545.f0a45e9`, gitHead `f0a45e95452ac6d9e27b1304fd8c8ecd9672b1d7` verified.
- Deployment finished: HOME, npm, Celly, Grant, Prody, Betty, Poseidon workspace and Poseidon global: all8 installed; each installed smoke passed61/61. `evidence/release-f0a45e9/summary.json` has all_smokes_ok=true. Local-only modifications were retained by the three-way installer where applicable.
- Existing sessions have not been restarted. Installed smoke validates the installed package, not the live engine's cleanup of existing zombie checkers. Removal of Poseidon's existing waiting row remains unverified; the underlying engine transition was not captured. No live Work board or ledger records were manually repaired by this deployment.
