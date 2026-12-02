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

# Live evidence after the unconfined-handoff fix (00b0368)

- Betty n1970 original lease 1845da2e: zero-write handoff receipt 51970d24… at 16:52:41Z, ledger unreported/slot false,
  P0 intent terminal. The retirement path now works.
- Its replacement 66bcab07 was still reserved with workspace=null and parked at 16:54:02Z, confirming that the
  retirement fix does not by itself make a replacement repository-bound.
- Prody n1537 original lease 7a7596c9: ledger state `done`, cleanup proof "no workspace: the fork ran without a git
  worktree", at v2161 after the 00b0368 install and the recorded report. Prody's blocking wait is resolved there.

# Release and installation (2026-12-02 ~17:25Z)

- `65fac65` published as npm beta `0.2.51-beta.20261202-172207.65fac65` (Actions 46933002309 success);
  tarball SHA-512 `nDfz3NEErWNNqnLCt0GHV56Frfr1yZpwqesno1ET7elg4auwR+riYGqX8KuK723hCt1Y4hPF9gw6RUP9Igo99A==`;
  the five changed files matched Git bytes.
- Hash-checked install on all seven roots; official router restarts: Andy 94176→73520, KOBE 12344→10848,
  Prody 1732→12992, Betty 5400→14152, Poseidon 23436→31088. Celly files installed (register.js `60c26c38c5cd`).
- The mod fix only loads when the CLI process restarts; Betty and Prody CLIs were restarted through the router's
  official restart endpoint at 17:30Z and their transcripts resumed at 17:28-17:31Z.
- Celly's router exited at 17:21:55Z (`launch_phase_end ... result=error error_type=SystemExit`,
  `launch_lease_release ... not_owned`) and nothing listens on 9385 now; that account's launcher is gone, so Celly cannot
  be restarted from this session.

# Live verification after c14d544/7fe5132

- Betty n1970: original lease 66bcab retired (handoff 3ea4bf49…, unreported, slot false). New lease c8122cd13ae84eec94eb52ef94391887
  carries workspace `…\sgswms-99004\.claude\worktrees\work-parallel-981dd2f7…` (branch work-parallel/981dd2f7…, HEAD 2140ca58…),
  its fork was first seen at 18:12:10Z, ran until 18:23:22Z and asked a normal work question (`4ff46ca7…`). The workspace loop is gone.
- Prody n1558: lease f1e77803 was still reserved without a workspace after the cwd fallback, so the resolver now trusts a path of
  the shape `<repo>/.claude/worktrees/<name>` (the router's prepare() re-verifies the repository) instead of requiring a git probe
  inside the engine process. Published as 7fe5132 and installed; Prody verification pending.

# Not yet established

- Why `$.session.repo()` returned no root after the shell directory changed (engine root vs. process cwd semantics documented in the engine type file: `$.session.repo()` uses the session's project root; a shell `cd` does not move it).
- Whether the main host's `hostProcess` pass-through preserves `workspace_repo` end-to-end after a CLI restart; no failing call capture exists yet.
