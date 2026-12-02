---
type: feature
title: A reserve host may name a repository; the host prepares the worktree itself
timestamp: "2026-12-02T17:10:00Z"
description: "Investigating Betty's repeated workspace=null reservations. The mod reads $.session.repo() at reserve time; a successful host reserve without the repository field produces an unconfined lease that every fresh fork then parks on."
---

# Evidence

- Betty n1970 first lease 1845da2e and replacement 66bcab071635 landing at 16:54:02Z both have workspace=null in the ledger; the shell `git rev-parse` shows sgswms-99004 but the engine's `$.session.repo()` did not deliver a repository to the reserve call (the same failure class as the KOBE 2026-11-19 note in register.js:3766).
- `work_parallel_mcp.py` prepares a worktree only when the reserve host carries `workspace_repo` (`:2101-2106`); the mod reads it on every reserve path (`register.js:3699, 3766, 4076`).
- The unconfined handoff validator defect is separately fixed by 00b0368; that fix enables retirement but does not make a replacement repository-bound.

# Fix

`register.js:workspaceRepoRoot($)` — the engine's `session.repo()` first; when it answers null, Git's own
`rev-parse --show-toplevel` in the session's cwd/root (bounded 15 s, cached per directory, every failure caught).
All three reserve paths (P0 spawn, direct spawn, worker event reserve) now use it, so a session whose project root
is not a repository but whose shell sits inside one reserves a confined worktree instead of an unconfined lease.

# Not yet established

- Why `$.session.repo()` returned no root after the shell directory changed (engine root vs. process cwd semantics documented in the engine type file: `$.session.repo()` uses the session's project root; a shell `cd` does not move it).
- Whether the main host's `hostProcess` pass-through preserves `workspace_repo` end-to-end after a CLI restart; no failing call capture exists yet.
