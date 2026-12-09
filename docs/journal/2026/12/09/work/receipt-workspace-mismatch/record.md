---
type: verification-note
title: Receipt naming another worktree becomes a stranded rework row
description: A completion receipt whose workspace claim differs from the lease worktree raised in review publication, so no review and no stranded row existed and every main decision path refused; it now publishes a stranded workspace_unavailable row (approve refused, rework allowed).
timestamp: 2026-12-09T23:30:00Z
tags: [work, parallel, review, stranded, celly]
---

# Goal

Celly reported this on 2026-12-09 (screenshot forwarded by the user). Item n464's fork result could not be recorded on the board. Every path refused with `stale completion workspace snapshot; result retained`:

- `work_parallel_item_review` approve;
- `recover_submitted_review`;
- `ciel-runtimectl work review-approve`.

`main_takeover` refused with `completed run exit receipt is final`. `parallel_reviews` was empty.

Done when the cause is shown in code, main gets a decision path that does not approve an unverifiable result, and the fix is tested before and after, released and installed.

# Cause (code)

- A fork's completion report can carry `detail.workspace`. For a lease with a worktree, `report` stores that claim as the final receipt without comparing it (`work_parallel_mcp.py`, completion branch).
- `_review_facts` compares the claim with the observed idle worktree (`receipt_workspace_matches`). On a mismatch it raises `WorkParallelError("stale completion workspace snapshot; result retained")`.
- `_publish_pending_review` catches only `WorkspaceError`, so the error left it with nothing written. The idle reconcile reported it as `review_publication_error`. The approve path republishes and fails the same way.
- Celly's fork worked in a nested worktree (`.claude/worktrees/<name>`) inside its lease worktree and reported that path. Celly read this from the fork's journal and git; the receipt itself was not read.

# Change

- `ReceiptWorkspaceMismatch(WorkParallelError)` is raised by `_review_facts`. The message is unchanged, and it carries a reason naming both worktrees (path, branch, head).
- `_publish_pending_review` catches it and publishes the existing stranded-v1 `workspace_unavailable` row with that reason. Publishing again keeps the one row.
  - Main's approve stays refused: `workspace unavailable: the completion report names another worktree (...) than the lease worktree (...); approve refused; rework creates a fresh workspace`.
  - Rework recovers in a fresh workspace. The old worktree, and the nested one inside it, stay retained (the stranded recovery never removes them).
- Test: `tests/test_work_parallel_finalization.py::test_a_receipt_naming_another_worktree_gives_main_a_rework_row`.

# Verification

- The new test runs the router's MCP handler with a real git repository and worktrees.
  - On base `35fd273` it fails: `review_publication_error: stale completion workspace snapshot; result retained`, and `review.pending` is `[]`, the same state Celly reported.
  - On the fix it passes: a stranded row appears, approve is refused with the reason, rework is `rework_ready` with a fresh workspace, and the old worktree still exists.
- Router review suites on Windows: 315 pass, 0 fail. These are `test_work_parallel_finalization`, `test_work_parallel_rework_worktree`, `test_work_parallel_mcp`, `test_work_http_parallel_review`, `test_work_guard_diagnostics` and `test_work_state_unavailable`.
- Linux CI groups: see [gate restart resume](../gate-restart-resume/record.md#verification), which ran with both changes.
- Not verified on a real CLI fork: the fixture would need a fork that reports a nested worktree. The router code path the CLI calls is the one tested.

# Not in scope

- Celly's note that the P0 intent ledger is full (256/256, nothing evictable, `P0 intent bound`). The eviction rule is in `work_parallel_p0.evictable_intents`; why Celly's rows are not evictable needs Celly's P0 and ledger state, which was not read. The cause is not known, so this was not changed.
- Celly's own proposal to patch the installed runtime file: the released fix replaces it. A local patch would be overwritten by the next install.

# QA

| Done-when item | Result |
| --- | --- |
| Cause shown in code | Done: mismatch raised in `_review_facts`, not caught by `_publish_pending_review` |
| Decision path without approving | Done: stranded row, approve refused, rework recovers fresh |
| Before/after | Done: base fails with Celly's state; fix passes |
| Released and installed | Done: theta `6785b35`, publish run 48426688861; installed with a matching file hash on local home, npm global, Celly and Prody; see [the release](../gate-restart-resume/record.md#release) |
| Celly's lease n464 | Needs Celly's router to load the new code (a restart, the user's decision), then main's rework on n464 |
