---
type: verification
title: Work parallel ledger terminal retention
description: Diagnosis and isolated regression evidence for the 2 MiB work-parallel.json byte limit reached on Celly.
tags: [work, parallel, ledger, retention]
timestamp: 2026-12-01
---

## Observations

- Celly `work-parallel.json` reached 2,096,787 of 2,097,152 bytes (99.98%, 365 bytes remaining) with 1,094 leases: 30 open/active (69 KB) and 1,064 terminal (`done` 485, `unreported` 318, `orphaned` 261 = 2,026,759 bytes).
- Live failures observed on Celly: fork report `byte limit` refusals (`ae465ff6` 07:49:43Z, `a6e8a5b8` 08:00:17Z, 08:02:48Z) and `work_parallel_event (reserve) failed: byte limit` (08:07:09Z).
- Andy `work-parallel.json` measured 2,068,501 of 2,097,152 bytes (98.63%), approaching the same cap.

## Fix and Verification

- Added fail-closed terminal-lease retention in `ciel_runtime_support/work_parallel.py`, matching `work_parallel_finalization.py` and `work_parallel_receipts.py`: when a write exceeds `MAX_BYTES`, oldest terminal leases (`done`, `unreported`, `orphaned`, `slot=False`) older than 24 hours and unreferenced by sibling sidecars (`finalization`, `stranded`, `coordination`, `p0`, `recovery`) are trimmed down to 75% of `MAX_BYTES`. Unreadable/corrupt sidecars fail closed without trimming.
- RED: `tests/test_work_parallel_retention.py` failed with `WorkParallelError: byte limit` on near-cap writes before the fix.
- GREEN: Linux Python 3.10 and 3.11 containers each passed 269 tests (0 fail, 5 skip); Windows isolated suite and real-copy simulation on Celly's ledger (`2,096,787 -> 1,572,380` bytes, `1094 -> 855` leases, all 30 open leases preserved) passed.
