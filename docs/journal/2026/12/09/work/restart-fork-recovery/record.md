---
type: verification-note
title: A fork released while its session was gone resumes on the next launch
description: Another Claude session's orphan sweep ended a running fork's lease while its own session had no router, so the relaunch could not resume it; such a fork is now revived on its own lease by its conversation's next host.
timestamp: 2026-12-09T10:10:00Z
tags: [work-parallel, restart, orphan-sweep, fork-resume]
---

# Goal

User report (2026-12-09): in older versions, Work forks that were running when a session restarted were recovered; in the new version they are not.
Done when: the case is reproduced on the real CLI before the fix, fixed, and the same run shows the fork resumed on its own lease after the fix.

# Evidence

- kimbob (`H:\ciel-kimbob`, conversation `1dd8131f…`), local ledger `work-parallel.db`, read only:
  - Lease `f4c050af…` (n21, P5) was running. Its owner was kimbob's launcher pid 71336, with host `a4eaeaf57aa8f7f8b`.
  - It was ended `orphaned` at 2026-12-08 12:27:58 (-06:00), proof "startup orphan sweep: owner process identity absent".
  - The release came from another session's launch: router `9524-bd5f642b3583` (this machine's other session) logged `work_orphan_released lease=f4c050affadb … owner=dead` in its launch phase.
  - kimbob's own router started again at 12:52:32. Its sweep released nothing, and n21 was later done by a new lease `54c3ae0a…` (host `aaa31ba9…`).
- Why: `work_parallel_orphan_sweep` keeps a dead-owner running lease only while a router serves its conversation (`live_router_scopes`, fixed 2026-12-07). Between a session's exit and its relaunch, its router exits too (`owner_dead_no_clients`). Any other session's sweep in that window releases the lease, at launch or every 60 s from a running router (`sweep_while_running`, since 2026-11-15). `parallelRecoverWorkers` resumes only `running` leases with a slot, so the relaunched host never saw it.
- The 2026-12-07 E2E (`restart-fork-resume-e2e.py`) relaunched at once, with no other session in between, so it never hit this window.
- Real CLI before the fix ([sweep-e2e-base-3](evidence/sweep-e2e-base-3/result.json)), driver [restart-sweep-fork-resume-e2e.py](evidence/restart-sweep-fork-resume-e2e.py): fork running at `/exit` → router gone → another workspace's `sweep_at_launch` released the lease (`orphaned`) → `--continue`.
  - No recovery reached the fork, and the lease stayed `orphaned`. The pump then made 5 more leases for the item (6 in all).
  - Runs `sweep-e2e-base` and `-2` are not valid repros: the extra sweep failed on the driver's router-port variable (`RuntimeError: port … is reserved by workspace …`) and released nothing. Both relaunches resumed normally.

# Change

- `work_parallel.py`
  - `restart_revivable(document, lease)` holds when all of these are true:
    - the lease is `orphaned` with exactly the new sweep proof `SWEEP_RESUMABLE_PROOF`;
    - it is a bound worker/resume with an agent name and no result;
    - no other execution of the item in the conversation is active, done, taken over by main, or ended later.
  - `reserve` treats such a lease as the item's execution, so the pump does not start a second fork for it.
  - `revive_orphaned`: the same lease goes back to `running` with a slot, a new worker capability and the caller's owner. Admission is the parked reacquire's: policy on, priority below its cap.
  - `end_revival`: ends an orphan awaiting revival, or a revived fork the host could not reach, with another proof, so the item dispatches afresh.
- `work_parallel_mcp.py`: host-internal events `revive_orphaned` (returns the new `worker_token`) and `revive_end`. A worker or a model call is refused. When the item is done, cancelled or gone from the board, `revive_orphaned` ends the revival instead (`revived: false`).
- `work_parallel_projection.py`: capability `restart_revival`, and the host status lists `restart_revivable` (up to 16).
- `work_parallel_orphan_sweep.py`: a dead-owner release of a running, bound fork without a result now records `SWEEP_RESUMABLE_PROOF`. Every other release keeps its old proof, and what the sweep releases is unchanged.
  - Leases released before this change carry the old proof and stay ended. On this machine's ledger that is 90 rows (11-15 to 12-07), and their items were long since handled otherwise. With the old proof accepted, all 90 would have been revived at the next launch. With the new proof, 0 qualify.
- `ciel-work/hooks/register.js`: `parallelReviveOrphans` runs after `parallelRecoverWorkers` at session start and in the pump, before new dispatch.
  - For each listed lease it calls `revive_orphaned`, authorizes the deferred resume spawn for that exact name, and sends the fork the managed text `mod_restart_revival` with its lease id and new token.
  - An undelivered send ends the revival (`revive_end`). A full priority leaves the lease listed for the next pump.
- `work_texts.py`: new managed prompt `mod_restart_revival` (regenerated `texts.generated.js` for both mods).

# Verification

- Unit: `tests/test_work_parallel_restart_revival.py`, 9 tests:
  - the sweep makes a lease revivable and it fences the item's new dispatch (not another conversation's);
  - revive keeps lease, host, name and dispatch name, binds a new capability, and only once;
  - revive waits for a free slot of its priority;
  - end revival frees the item, for an orphan and for a revived fork;
  - an operator release is not revivable, and a later execution ends the chance;
  - the event path revives a lease; the old token is refused and the new token reports `submitted`;
  - `revive_end` ends the revival;
  - legacy-proof rows are not revivable, and the sweep keeps a parked worker;
  - an item already done on the board is ended, not revived (no token is returned).
- Mod suite: `claude plugin test` ciel-work 127 pass / 0 fail (2 new revival tests: delivered and undelivered); ciel-work-gate 5 / 0; `claude plugin validate` passed.
- Real CLI after the fix ([sweep-e2e-fixed](evidence/sweep-e2e-fixed/result.json)), same driver, final code:
  - The other session's sweep released the lease with the resumable proof (`swept_while_away: true`, `work_orphan_released lease=533be90a6c6a … owner=dead`).
  - After `--continue`, the fork received the revival message with a new token. The same lease `533be90a…`, host id and worktree reached `submitted`, and only one lease exists.
  - Every product check is true. The driver's guard on `~/.claude.json` changed; that file is rewritten by every live Claude Code session on this machine (last write 03:40). `~/.claude/settings.json` was unchanged (last write 00:19, before the run).
  - An earlier fixed run (same code before the proof was narrowed) also passed every check, including both guard files.

# QA

| Done-when item | Result |
| --- | --- |
| Cause shown from kimbob's ledger and logs | Done: f4c050af released by router 9524's launch sweep at 12:27:58, before kimbob's relaunch at 12:52 |
| Reproduced on the real CLI before the fix | Done: sweep-e2e-base-3, lease orphaned, no recovery, 6 leases |
| Fixed and shown on the real CLI | Done: sweep-e2e-fixed, same lease submitted, 1 lease |
| Unit and mod tests | Done: 7 new unit tests; mod 127/0 |
| Released and installed | Done: theta `5e23924` on local home, npm global, Celly, Prody; not Ganti (access denied) |

# Release

- Pushed `5e23924` to theta (one commit for all three fixes: [report bind wait](../report-bind-wait/record.md), [gate compact re-arm](../gate-compact-rearm/record.md), restart fork recovery).
- Publish run [48279743019](https://github.com/OneCielAI/ciel-runtime/actions/runs/48279743019):
  - Attempt 1: every test job passed and `npm publish` succeeded, but npm did not serve the new tarball for the 15 minutes of the verify step (`ETARGET` 90 times), so the workflow restored `theta` to the previous version. The tarball was fetchable afterwards.
  - Attempt 2 (rerun of the failed job): passed and published.
- npm `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261209-105251.5e23924`, gitHead `5e23924ef244c28d16d3449aa0782b28b2c96a12`, dist-tag `theta`. beta, nightly and latest are unchanged. The sha512 integrity was checked against the tarball before install ([published-theta.json](evidence/release/published-theta.json)). Attempt 1 also left `0.2.51-theta.20261209-103528.5e23924` on npm; no dist-tag points to it.
- Hash-checked copy install, no router or session restart ([installed-local.json](evidence/release/installed-local.json), [installed-prody.json](evidence/release/installed-prody.json)): local registered home, npm global, Celly (`G:`), Prody (u41). 664 files checked, 12 changed on each.
- Installed smoke on all four ([installed-1209b-smoke.py](evidence/release/installed-1209b-smoke.py), TEMP config, no CLI or router started). On each install it confirmed:
  - a swept running fork gets the resumable proof, fences its item and revives on the same lease with a new capability;
  - a report on an unbound reservation waited for a bind from another thread (593–610 ms);
  - the mod carries the compact re-arm and `parallelReviveOrphans`, and both managed texts are present.
- Takes effect at each session's next launch. Live routers and loaded mods keep the previous code until then.
- Not installed: Ganti (`ganti-ai`, AAP agent 20 on this machine). Its install path `E:/aap/u22/...` is access-denied to this user, and this host has no SSH trust entry for itself. Ganti still runs `b36c11e`.
