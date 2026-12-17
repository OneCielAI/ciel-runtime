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

# Follow-up: screenshot 85 and correction

The earlier answer that barcode execution was ready exceeded the verification: it had verified Git worktree creation and a dead reservation release, not the user's actual native dispatch. The initial commit was created by another session; this repair did not fix or create that commit. No runtime product patch had been installed.

Read-only follow-up on 2026-12-17 around 00:48–00:50 local:

- The screenshot's ×3 matches exactly the persisted workspace failure row, whose last occurrence is 00:14:39. The router log has exactly the three HEAD failures at 00:14:33/36/39 and no newer workspace failure in the inspected log.
- `parallelPaneFailure` selects a workspace failure from the last hour. `observatory.client.js` paints that history red without displaying its timestamp or historical status. The row alone does not prove a current failure; the presentation is misleading.
- At the first follow-up read, lease 9f9b64acc8af40ab954e2cdbe9bd939a was reserved, owned by the current live launcher, unbound and holding P3. It was not released by this investigation.
- At 00:48:13 the same lease became bound to native agent a320eba1a6f1d2fc9; coordination reports active, native_status=running. Its actual subagent transcript contains Read/Write/PowerShell operations against the Rust source, not merely a notice claiming launch.
- The worker's real `cargo build` output ended with `Finished dev profile` at 00:49:11; its `cargo test` output at 00:49:20 reports 2 passed, 0 failed. This is evidence of worker execution, not complete product QA.
- This particular lease has workspace=null and the worker runs from the parent launch directory, writing the child source repository. Do not describe it as having an isolated Work worktree or silently alter the worker's in-flight directory.
- The installed router still identifies as 53efee5. The pending Work patch and beta-default change are not installed. This follow-up performed no project source edits, reservation takeover, native spawn or session restart.
