---
type: verification-note
title: Running Work fork resumes after /exit and --continue
description: The startup orphan sweep no longer orphans a running lease of the conversation this launch continues; isolated real-CLI proof.
timestamp: 2026-12-07T15:30:00Z
tags: [work-parallel, orphan-sweep, restart, fork-resume]
---

# Report

Andy: after `/exit` and a relaunch of the same conversation, the Work forks
that were running at exit did not resume (n3145, n3364 on 2026-12-07).

# Evidence

- The new router's launch phase logged two releases, both
  `state=running owner=dead` (router log 05:36:19 local):
  `e844848bfa48` (n3145) and `1ff2c4b7dbe5` (n3364).
- Both leases' `owner.session_pid` was the previous process (79432, dead by
  design after `/exit`); the new claude.exe was 73100.
- `work_parallel_orphan_sweep.py` selected `owner_state == "dead"` for
  `orphan_release`, and `orphan_release` ends a running lease as `orphaned`
  with `slot=False`. `parallelRecoverWorkers` only resumes leases that are
  still `running` + `slot`, and the launch sweep runs before the CLI starts
  (`runtime_launch.py`, phase `work_orphan_sweep`), so the new host never saw
  a resumable lease. The same defect was recorded on 2026-11-20
  (`docs/journal/2026/11/20/fixes/native-idle-review/record.md`):
  "startup orphan sweep runs before `parallelRecoverWorkers`".
- First isolated E2E run with only the sweep delay in place still orphaned the
  lease (`terminal.reason=orphaned`). The isolated layout puts the router
  instance at the config root (`runtime_paths`: isolated
  `ROUTER_INSTANCE_DIR == CONFIG_DIR`), so `live_router_scopes`, which only
  scanned `router-instances/<id>`, returned an empty set and the served
  conversation was treated as unserved.

# Changes

- `ciel_runtime_support/work_parallel_orphan_sweep.py`
  - `awaiting_resume` also keeps a `running` + `slot` + bound lease while a
    router still serves its conversation. Parked (`waiting_input`, slot-free)
    behaviour is unchanged, and a dead owner's lease of a conversation no
    router serves still releases.
  - `live_router_scopes` takes `current_instance_dir`; `sweep_at_launch` passes
    this router's own `ROUTER_INSTANCE_DIR`. A launch replaces its router
    before the sweep, so `router.pid` already names the new live router while
    `compaction-scope.json` still names the conversation the previous router
    served — exactly the conversation a plain relaunch or
    `--continue`/`--resume` continues. The same pid-liveness proof applies, and
    the existing failed/unreadable-pid handling is unchanged: a dead pid leaves
    the scope out, an unreadable one keeps its leases.

No new owner record, lease field, timer or recovery state: the sweep keeps
judging on `_orphan_preview`, and `orphan_release` is unchanged.

# Verification

- Unit (group runner, isolated): `test_work_parallel_orphan_sweep.py` 6/6,
  including two new cases — a running lease of a served conversation keeps its
  exact lease while an unserved one releases, and a flat (isolated-layout)
  launching-router instance directory counts as served.
- Related bundle, 12 files / 139 tests (cross-process ownership, attachments,
  parked resume, restart terminal, slot stall, owner offline, recovery,
  runtime paths, compaction binding/identity, work mode launch):
  - Windows: 139 passed.
  - Linux `ciel-runtime-test-py311` (reused container): 139 passed, 3 skipped.
  - Linux `ciel-runtime-test-py310` (reused container): 139 passed, 5 skipped.
- `claude plugin validate ciel-work`: passed (pre-existing `ICON_MISSING`
  warning). `claude plugin test ciel-work`: 120/120.
- `ruff` on the two changed files: clean.
- Isolated real-CLI E2E
  ([evidence/restart-fork-resume-e2e.py](evidence/restart-fork-resume-e2e.py),
  [evidence/isolated-e2e.json](evidence/isolated-e2e.json)): real launcher,
  claude CLI and ciel-work mod; loopback stub upstream, fake key, ledger under
  an isolated config dir; no live session or router was restarted. Phase 1
  planned and approved one leaf and the mod dispatched a native fork whose
  turn the stub held open; `/exit` ended the launcher and the recorded owner
  was observed dead (`process_identity == ''`). Phase 2 relaunched with
  `--continue`: `work_orphan_released` for the lease stayed at 0,
  `Work recovery: continue` reached the fork, and the same lease
  (`ad103732…`), host id and worktree reached `submitted`; no second-generation
  lease was created. User-settings guard hashes were unchanged.

# Installed

- Pushed 57c6e76 to theta; CI run 47854366355 succeeded on every job and npm
  published `0.2.51-theta.20261207-154735.57c6e76`.
- Source-copy install, hash-verified, no restart: Andy registered HOME, npm
  global, Celly and Prody — 673 files checked, 2 changed in each
  (`runtime_constants.py`, `work_parallel_orphan_sweep.py`). Prody's VERSION
  was stamped separately. Each install imported back with the published
  version and the new `live_router_scopes(current_instance_dir=...)`.
- The fix applies at a session's next launch: the launch sweep runs in the
  launcher before the CLI starts.

# Not verified

- A live Andy restart on the installed build. Andy reads back fork resumption
  on the next restart; the build id is sent to Andy for that check.
- A running lease whose fork cannot be revived keeps its slot while its
  conversation's host stays alive; it releases only when that router is gone.
  This is the same trade the parked path already makes, and it is bounded by
  the conversation's own lifetime.
