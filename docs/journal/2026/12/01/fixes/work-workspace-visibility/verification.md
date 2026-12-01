---
type: verification
title: Work lease workspace visibility and fork worktree confinement guidance
description: Expose read-only lease workspace summary in work_parallel_status, show allowed worktree path in fork-gate denials, and document worktree confinement rules.
timestamp: 2026-12-01T14:25:00Z
tags: [work, parallel, workspace, fork-gate, betty]
---

# Problem Observed (Betty `n1929`, 2026-12-01)

Betty's main session escalated an Action Required card stating that lease
`d8ef419a66ee403f816de38ffa950b03` (`n1929`, fork `a1570a7887adc5209`) was blocked
on `tmp/167298-impl` and had `workspace=null` in `work_parallel_status` v2063.

Observed root causes:

1. `work_parallel.json` v2063 and `work-parallel-coordination.json` already had an
   attached, ready worktree at
   `C:\ProgramData\aap-win\sandboxes\u42\home\betty-ai\sgswms-99004\.claude\worktrees\work-parallel-e68b47ddd3bc588d890818b7`,
   which existed on disk.
2. `ciel-work-gate` (`hooks/register.js:291-292`) properly refused `Write` to
   `tmp/167298-impl/Services/RowAttachPolicy.cs` (`06:57:25Z`, `outside-worktree`),
   but the denial text omitted the allowed worktree path.
3. `work_parallel_mcp.project(..., host_view=False)` omitted `workspace` from
   `leases[id]` (even though `coordination.runs[].workspace` already carried
   `{path, branch, head}`), causing main's lookup of `leases[id].get("workspace")`
   to print `None` (`workspace=null`).
4. Managed Work instructions (`mod_instructions`, `mod_fork_rules`) did not state
   that fork file writes are confined to `leases[id].workspace.path` or that nested
   branch worktrees belong under `.claude/worktrees/<name>` inside the assigned
   worktree while keeping the outer `work-parallel/...` branch HEAD intact.

# Code Changes

- `ciel_runtime_support/work_parallel_mcp.py`: add `_public_workspace_summary(lease)`
  and include read-only `workspace: {path, branch, head, status}` on open
  `leases[id]` rows when an absolute worktree path is bound. Keep internal git/host
  fields (`git_dir`, `common_dir`, `repo`, `idle_proof`) and the host-only
  confinement key `workspace_path` out of model and browser projections.
- `ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js`: include the
  lease's exact allowed `workspace_path` in `outside-worktree` and
  `worktree-mismatch` denial messages.
- `ciel_runtime_support/work_texts.py` &
  `ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js`: document
  worktree confinement, `leases[id].workspace.path`, outer `work-parallel/...` HEAD
  preservation, and nested `.claude/worktrees/<name>` placement for both main and
  worker forks.

# Verification

- RED before fix (isolated Windows): 3 new/updated tests failed
  (`test_model_view_exposes_public_workspace_summary_without_host_key`,
  `test_bound_file_writes_are_confined_to_the_lease_worktree` /
  `test_worktree_projection_cases`,
  `test_work_instructions_and_fork_rules_document_worktree_confinement`).
- GREEN after fix (isolated Windows, 11 affected suites): `507` tests run, `0`
  failures, `0` errors, `32` skipped.
- Native plugin checks: `claude plugin validate` passed for `ciel-work` and
  `ciel-work-gate`; `claude plugin test ciel-work` passed `102/102` (0 fail).
- `ruff check` on touched Python files and `git diff --check`: clean.
- Linux `py310` (`ciel-runtime-test-py310`) and `py311` (`ciel-runtime-test-py311`)
  Docker regression (same 11 suites): both passed `507` run, `0` failures, `0`
  errors, `38` skipped.
