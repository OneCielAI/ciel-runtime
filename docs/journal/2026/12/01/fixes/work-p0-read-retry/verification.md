---
type: verification
title: Retry transient Windows PermissionError in WorkParallelP0Store._read
description: Retry lock-free P0 sidecar opens across Windows os.replace sharing violations (Celly 16:51:18Z router_post_uncaught 500).
timestamp: 2026-12-01T16:57:00Z
tags: [work, parallel, p0, windows, permission-error, celly]
---

# Problem Observed (Celly, 2026-12-01T16:51:18Z)

`router.log` recorded an uncaught HTTP 500 on `/ca/mcp`:

- `WorkParallelP0Store.approval_intent` -> `read_snapshot()` -> `_read()` -> `self.path.open("rb")`
- `PermissionError: [Errno 13] Permission denied: 'G:\ciel-bridge-service\AppData\Roaming\ciel-runtime\work-parallel-p0.json'`

`WorkParallelP0Store._change_locked` retries `os.replace(tmp, self.path)` up to 20 times on
Windows `PermissionError`, but lock-free `read_snapshot()` called `self.path.open("rb")` once
with no retry, turning transient Windows replace/open contention into an uncaught 500.

# Code Changes

- `ciel_runtime_support/work_parallel_p0.py`: retry `self.path.open("rb")` in `_read()` up to
  20 times (2ms sleep) on `PermissionError`, matching `_change_locked`'s Windows replace window.
- `tests/test_work_parallel_p0_outcomes.py`: add
  `test_p0_read_snapshot_retries_transient_windows_permission_error`.

# Verification

- RED before fix: raised `PermissionError` on first open failure.
- GREEN after fix:
  - Isolated Windows (4 P0 suites): `67` run, `0` failures, `0` errors.
  - Existing Linux `py311` container (4 P0 suites): `67` run, `0` failures, `0` errors.
  - Existing Linux `py310` container (3 unittest P0 suites; `test_l3_p0_creator` skips without pytest): all passed.
  - `ruff check` and `git diff --check`: clean.
