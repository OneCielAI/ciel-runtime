---
type: bugfix
title: Review workspace path and abbreviated commit matching
description: Normalize worktree paths and verify unique git commit resolution in _review_facts instead of raw string equality.
tags: [work-parallel, review, windows, git, celly]
timestamp: 2026-12-05T05:10:00Z
---

# Problem

Celly reported two `submitted` leases (`n191` and `n286`) stuck on `recover_submitted_review` with `stale completion workspace snapshot; result retained` because `work_parallel_mcp._review_facts` compared `receipt_workspace` against `review_observe()` using raw string equality on `path` and `head`:
- `n191`: forward slashes vs backslashes on the same Windows path.
- `n286`: 9-char abbreviated SHA in the receipt vs 40-char full SHA from `review_observe()`.

# Change

- `ciel_runtime_support/work_parallel_workspace.py`: added `commit_matches(repo, candidate, observed_head)`. Exact full SHA matches directly; an abbreviated hex SHA (at least 7 hex chars, shorter than `observed_head`, matching its prefix) must resolve via `git rev-parse --verify --quiet <candidate>^{commit}` in the owned repository to the exact `observed_head`. Ambiguous prefixes, shorter prefixes (<7 chars), non-hex strings, and other commits remain refused.
- `ciel_runtime_support/work_parallel_mcp.py`: `_review_facts` compares `path` via `os.path.normcase(os.path.normpath(...))` (requiring string paths) and compares `head` via `commit_matches(observed_path, ...)`. `branch`, `dirty`, `idle_proof`, `artifact`, and `completion_receipt` checks are unchanged.

# Verification

- `tests/test_work_parallel_finalization.py::MainReviewTests::test_review_accepts_normalized_path_and_unique_short_commit`:
  - RED (before fix, stashed): failed with `WorkParallelError: stale completion workspace snapshot; result retained`.
  - GREEN (after fix): passed on Windows, including 5 negative subtests (different path, different commit, 6-char short SHA, wrong branch, wrong dirty). Linux (`ciel-runtime-test-py311`) run is pending.
- Related suites: 12 passed, 9 subtests; ruff check passed.
- Live Celly receipt recovery and installed-process activation have not been verified yet.
