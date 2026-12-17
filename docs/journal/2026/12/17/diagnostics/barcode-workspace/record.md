---
type: Repair journal
title: Barcode workspace recovery
description: Verify the committed Rust repository and release the exact dead-owner reservation without changing project sources.
timestamp: 2026-12-17
tags: [barcode, worktree, git, recovery]
---

# Goal

User requested prioritizing repair of H:/oneciel/ciel-barcode before resuming runtime tasks. Do not initialize a Git repository around bundled installers or vendor files, invent project progress, or disrupt another running session.

# Evidence

- Router 9467-e033df3994a6 log: workspace_prepare_failed for n3 at local 00:14:33, 00:14:36 and 00:14:39. Exact Git failure: ambiguous argument HEAD, unknown revision.
- Parent H:/oneciel/ciel-barcode is not a Git repository. Actual source repository is its ciel-barcode-rust child.
- Existing first commit a445c5f7ed57729fc6422f91b35df87954118d82 was created at 00:14:44 local, after the three failures. This repair did not create that commit. The source repository has tracked Cargo.toml, Cargo.lock and src files; tracked changes are clean.
- An existing Work worktree at .claude/worktrees/work-parallel-0fbbe7780db7bffc663fb8d3 is ready, points to that HEAD, and has the Rust sources. Its prior lease was reconciled when the old launcher exited.
- A different leftover n3 reservation d6dc2159890b448dae93303488defd04 was reserved/slotted without a host or workspace. The supported orphan-preview classified owner PID 50664 as dead. Router logs show normal CLI exit and router stop at 00:18:27–00:18:32; current health has no listener.

# Repair

1. Created a consistent SQLite backup of the workspace ledger using SQLite backup API; private backup remains local scratch.
2. Executed the installed runtime's supported `work orphan-release` for only the exact dead-owner reservation, with the owning conversation and confirmation. Result removed, ledger version 13291 -> 13292. Board item remains unfinished. No source file, approval, concurrency setting or historical failure record was rewritten.
3. Verified the same conversation has zero active slot records after release.
4. Ran actual `git worktree add --detach <TEMP>/worktree HEAD` against the source repository, verified HEAD and Cargo.toml/src/main.rs, then removed only that verification worktree with `git worktree remove`. All commands exited 0. The existing project Work worktree was preserved.
5. `git fsck --connectivity-only` and tracked diff checks passed.

# QA result

The initial HEAD prerequisite is present and actual worktree preparation now succeeds. Dead reservation is released. No native fork was started by this repair; no project build or feature completion is claimed. A past failure row may still display as history, not a fresh Git failure.

Private local evidence: C:/Users/djlov/ciel-runtime/.local/tmp/barcode-repair-20261217/release.json, worktree-verification.json, work-parallel-before.db. Do not publish or commit the raw ledger backup.
