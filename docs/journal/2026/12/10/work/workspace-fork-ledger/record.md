---
type: work-record
title: Each folder keeps its own Work fork ledger
description: The device-wide fork ledger is split per workspace once, at router start
tags: [work, parallel, ledger, workspace, kimbob]
timestamp: 2026-12-10T12:10:00Z
---

# Goal

The user ordered (2026-12-10): every workspace keeps its fork database in its
own space, separate per workspace and per session, so sessions of different
folders cannot interfere.

# Before

- One fork ledger per machine: `CONFIG_DIR/work-parallel.db` and its
  `work-parallel-*` sidecars (8eee6e8, 2026-11-03). Every folder's router read
  and wrote it, and its policy (P1–P5 limits, pause) applied to all folders.
- Measured on this machine (read-only, [scope map](evidence/device-ledger-scope-map.py)):
  1028 leases of 4 conversations, every one traceable to exactly one workspace
  through its Work board (`workspaces/<digest>/work-sessions/<sha256>` or the
  workspace `work-state.db`); 0 unmapped, 0 in more than one workspace.

# Change

- `work_ledger_location.ledger_path()`: this workspace's
  `workspaces/<digest>/work-parallel.json` (its `.db`) once split, else the
  device ledger. Every ledger site uses it: `work_parallel_mcp.ledger`, the REST
  store, ledger runtime (migrate, expire, CLI migrate), discovery, the router
  fork-turn watch, mode health, storage migration, worktree retention.
- `split_from_device()` runs at router start, before the SQLite migration and
  before any service. Under the device ledger lock and a held SQLite write lock
  it copies the device database (SQLite backup) and the `work-parallel-*` /
  `work-p0-*` sidecars, deletes from the copy every lease and archived lease
  whose conversation's board is not in this workspace, checks integrity, and
  writes `work-parallel-split.json` last. Without that marker every process
  keeps the device ledger, so an interrupted split or a hook process that runs
  before the router restarts never writes to a half-made copy; an interrupted
  split is redone from scratch.
- The device ledger is not changed. Fork worktree manifests and history assets
  stay device-wide (keyed by repository and lease); `device_dir()` maps a split
  ledger back to them, so in-flight worktrees keep resolving.
- Web: the capacity section reads "Session capacity · own limits"; pause and
  resume say "in this folder".

# Per session

Within one workspace the ledger is shared by that folder's conversations, and
every slot limit is counted per conversation (196903a); boards were already per
conversation. A separate database file per conversation was not made.

# QA

- Unit: [test_work_ledger_location.py](../../../../../../tests/test_work_ledger_location.py),
  10 tests (split keeps only this workspace, device unchanged, another folder's
  new lease never appears, JSON source, board only in `work-state.db`,
  interrupted split redone, sidecars copied and device files not, worktree
  directory stays device-wide, shared directory never split, new workspace).
- Real router ([driver](evidence/ledger-split-router-e2e.py),
  [result](evidence/router-e2e-result.json)): sandboxed profile, device ledger
  with folder A P3 and folder B P5+P3. `work status` in A before: 3 active
  slots. `ciel_runtime.py serve` in A logged
  `work_ledger_split … kept=1 dropped=2`; A's ledger holds `a1` only, the device
  ledger still `a1 b1 b2`; `work status` in A after: 1 active slot (P3);
  folder B, not yet split: 3.
- Windows and Linux test runs: see [log](log.md).
