---
type: implementation-journal
title: Completed Work item worktree retention
description: N-day retention cleanup of worktrees owned by completed Work leases, with a setting on every Work settings surface.
timestamp: 2026-12-07T00:45:00Z
tags: [work, worktree, retention, settings]
---

# Request

User 2026-12-06: completed items should also be cleaned up, as a retention policy ("완료후 N 일"), adjustable in the settings.

# Before

- Only a per-lease `work_parallel_event cleanup` existed (main session only), with verified ownership, clean tree, HEAD, and remote push or the person's approval of the exact path (`worktree_cleanup.py`).
- Main's approve/close finalization retains the worktree by default (`retained verified workspace … at <head>`) and moves the lease straight to `done`; the cleanup transition is only `accepted → cleanup_pending → done`, so finished items had no cleanup path and no setting.

# Change

- `work_worktree_retention.py`: setting `work_worktree_retention_days` (default 7, 0 = off, 1–365) and `sweep_completed_worktrees(state_dir, config_dir, dry_run, now, limit)`.
  - Candidates: ledger leases (live and archived) in state `done`, slot released, with an owned workspace binding whose path still exists.
  - Completion time: finalized review time, else the board item's `completed_at`, else the ledger archive time. A lease with none of these is retained (`completion_time_unknown`); creation time is never used as completion time.
  - Retained without deletion: worktree path shared with any active lease, board item reopened, ownership manifest not `ready`, dirty / untracked / ignored files, HEAD changed, or any verification failure.
  - Removal goes through the existing `work_parallel_workspace.remove` → `cleanup_worktree` path (ownership manifest, idle proof, HEAD, clean tree, no force). The retention policy itself is the approval for that exact path. The local branch is kept and must hold exactly the worktree HEAD before removal, so the work is restorable with `git worktree add <path> <branch>` (tested).
  - No per-worktree Git bundle: the bundle the manual cleanup writes holds the branch's whole history. Measured on Andy's Walkie repository (2026-12-06): `count-objects` 138.45 MiB packed + 46.71 MiB loose, 1,646 worktrees on disk of which 1,402 are Work worktrees, 0 existing bundles. A bundle per removal would approach the repository size each time.
  - Load bounds: at most 16 Git-backed checks per sweep (oldest leases first; the rest are counted as `deferred`); a retained worktree is not rechecked for 24 hours (`work-worktree-retention.json` in the device config dir, rewritten with only current rows).
- Automatic run: the router's existing hourly retention pass (`WorkRetentionService`) runs the sweep with the live config.
- Manual run: the shared storage maintenance (`maintenance-preview` / `maintenance-apply`) now includes a `worktrees` section, so MCP `work_storage`, REST storage commands, `ciel-runtimectl` storage and the menu storage rows all preview and apply it. Preview runs the same dirty check as apply.
- Settings: the key is in the shared settings path (`work_live_settings`), so the prelaunch menu, `/work-mode settings` (mod pane), the web Settings tab, REST `settings-update`, MCP `work_live_settings` and ctl all show and change it; four-language label and description; menu presets 0/1/3/7/14/30/90 with any 0–365 through Other.

# Verification (local)

- `tests/test_work_worktree_retention.py` (7 tests, real git repositories in TEMP): setting validation and projection; 7-day boundary (one second before kept, at 7 days previewed then removed); branch kept at HEAD, no bundle written, worktree restored from the branch; branch mismatch and detached worktree retained; dirty, reopened, unknown-time and off cases retained; preview equals apply for a dirty tree; 24-hour recheck cache; per-sweep limit with `deferred` and drain on the next sweep; storage application preview/apply.
- Related groups: side SQLite repository, Work retention, SQLite store, settings (live, menu, CLI, REST pin), ctl parity — 119 tests, 55 subtests passed; ruff clean.

# Defect found in verification and fixed

- The sweep read the archive with `store.archived_leases(limit=500)`, but that method requires a conversation `scope`. On a SQLite ledger (Andy and Celly both use one: `work-parallel.db`, no live JSON) every sweep raised `TypeError` and the router's hourly pass logged only `work_retention_failed`. Measured with `.resume-scratch/retention-sqlite-probe.py`.
- Fix: `WorkParallelStore.archived_leases_in_state("done")` (backed by `SqliteStateBackend.archived_leases_in_state`) reads the device archive across conversations, oldest first, never joined into admission. An unreadable archive is now reported in `errors` (`archive_read`) instead of being silently skipped.
- Regression: `WorktreeRetentionSqliteLedgerTests` reruns every retention test with the ledger migrated to SQLite, plus a live-and-archived sweep (15 tests passed).
- The maintenance-apply confirmation (web), the `work_storage` tool description (MCP) and the menu row said nothing about worktree removal; all three now say that clean completed worktrees are removed and dirty or active ones are kept.

# Measured on live ledgers (read-only copies, no git run)

`.resume-scratch/retention-completion-measure.py` applied the sweep's own classification to TEMP copies:

| Install | done leases with an existing worktree | completion time verified (finalized review) | unknown, kept | verified and older than 7 days |
|---|---|---|---|---|
| Andy | 364 | 211 | 153 | 112 |
| Celly | 342 | 246 | 96 | 124 |

Leases with an unknown completion time are never removed.

# Real router verification (isolated, no real credentials)

Driver `.resume-scratch/retention-router-e2e.py`: TEMP config dir with `CIEL_RUNTIME_TEST_ISOLATED=1`, inherited `CIEL_RUNTIME_*`/provider variables removed, a fixture git repository, one clean and one dirty completed lease (completed two days earlier on the board), device ledger migrated to SQLite, then `ciel_runtime.py serve` on a free port.

- Settings row (web console, Settings tab): "Completed worktree retention (days, default 7, 0 = off)" shown with 7; changed to 3 and applied. REST `GET /ca/work/api/v1/settings` returned `work_worktree_retention_days = 3` and the stored config held 3. Screenshot: [settings-web.png](settings-web.png).
- Manual run (retention started at 0 = off, changed to 1 in the web Settings tab): Storage tab "Preview cleanup" listed the clean worktree as the one candidate (branch, HEAD, completed time, age 2 days) and the dirty one as retained ("dirty worktree retained, including untracked or ignored files"): [storage-preview-web.png](storage-preview-web.png). "Apply cleanup" plus the confirmation removed the clean worktree (`removed › status removed`) and kept the dirty one: [storage-apply-web.png](storage-apply-web.png). Afterwards the clean worktree path no longer existed, the dirty path did, and the branch still pointed at the removed worktree's HEAD.
- Automatic run (retention 1 day in config at start): the router's own retention service removed the clean worktree 2.6 s after start and kept the dirty one; the branch held the same HEAD.

# Not yet done

Release and install.
