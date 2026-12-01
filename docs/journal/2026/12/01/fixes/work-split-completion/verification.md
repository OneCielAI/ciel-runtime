---
type: verification
title: Split completion receipt settlement and worker retry recovery
description: Settle split completion receipts whose ledger write failed (e.g. byte limit) once native exit is observed, and allow worker retries to complete the ledger half without receipt rejection.
timestamp: 2026-12-01T15:52:00Z
tags: [work, parallel, completion, slot-leak, celly]
---

# Problem Observed (Celly `n181` / `n192` / `n182`, 2026-12-01)

Three Celly worker leases (`1305fa28d866` P1 `n181`, `ee5b51361f9d` P3 `n192`,
`b2203f9d996c` P1 `n182`) remained `running` with `slot=True` and triggered
`slot held, fork absent since 15:12` after their forks ended.

Observed root causes:

1. Earlier at `07:49Z`–`08:17Z`, each worker called `work_parallel_report(event="completion")`.
   `_worker_event` wrote the immutable `completion` receipt into
   `work-parallel-coordination.json` first, then `store.report_completion` failed
   with `byte limit` on `work-parallel.json` (before `9b9dfd4` was loaded).
2. When the workers retried `work_parallel_report(event="completion")` later,
   `coord.persist_receipt` refused with `completed run exit receipt is final`
   before reaching `store.report_completion`, stranding the lease permanently.
3. On `native_observe`, `_settle_split_handoffs` only settled split `handoff`
   receipts; there was no equivalent `_settle_split_completions` for split
   `completion` receipts, so 2 P1 slots and 1 P3 slot remained leaked indefinitely
   with no review row published.

# Code Changes

- `ciel_runtime_support/work_parallel_mcp.py`:
  - In `_worker_event`, if a `running` lease already has an immutable `completion`
    exit receipt in coordination, preserve that receipt and proceed to finish
    `store.report_completion` instead of failing with `completed run exit receipt is final`.
  - Add `_settle_split_completions(store, identity)` called alongside
    `_settle_split_handoffs` during `native_observe`: once native exit is observed
    after the completion receipt (either idle-class native record or terminal
    `native_status` in coordination), commit `store.report_completion` (releasing
    the slot and moving the lease to `submitted`), close P0 intents, and publish
    the pending main review row.

# Verification

- RED before fix (isolated Windows): 3 new tests in `tests/test_work_parallel_native.py`
  failed (`running+slot=True` remained on both idle and absent/terminal observe,
  and worker retry raised `WorkParallelError: completed run exit receipt is final`).
- GREEN after fix (isolated Windows, 7 affected suites): `408` run, `0` failures,
  `0` errors, `32` skipped.
- `ruff check` and `git diff --check`: clean.
- Linux `py310` (`ciel-runtime-test-py310`) and `py311` (`ciel-runtime-test-py311`)
  existing containers (same 7 suites): both passed `408` run, `0` failures,
  `0` errors, `37` skipped.
