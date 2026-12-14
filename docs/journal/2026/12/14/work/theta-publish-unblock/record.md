---
type: implementation-journal
title: Unblock theta publish after b43c6ad
description: The two unit failures that kept theta at e7bc643, their causes and fixes.
timestamp: 2026-12-14
tags: [work, ci, gate-checker, stranded]
---
# Goal
theta b43c6ad and 9674d4c failed the Publish unit shards 2/3 and 3/3, so the theta dist-tag stayed at e7bc643. Fix both failures and publish the theta tip.

# Causes (reproduced locally on 9674d4c)
- `test_work_wait_checks` `KeyError: 'n3'`: b43c6ad moved router-evaluated waits (`item_done`, `capacity_available`) out of the checker actor's page into `auto_items` (report-page `auto_wait_checks`, status `auto_checked`). The test still looked them up in the actor page. This change was intended; the test was out of date.
- `test_work_parallel_journal_capacity` `AttributeError: 'SimpleNamespace' object has no attribute 'read'`: b43c6ad's `_retire_orphaned_stranded_lease` runs first on every review publication and read the ledger before the stranded sidecar. The test passes a store with only `path`, which every other step accepts (the sidecars are path-based).

# Changes
- `_retire_orphaned_stranded_lease` reads the stranded sidecar first and the ledger only for a terminal stranded row. Results are unchanged; publication no longer reads the ledger for every lease. New regression: no ledger read without a terminal stranded row.
- `test_work_wait_checks` now asserts the new contract. The actor page holds only the external, compound and legacy waits. `auto_checked` is 2 in the round and in status. The router's met/evidence and the release proposal come from `auto_wait_checks`. `status.wait_checks` still counts all five. Main's clear path is unchanged.

# QA
- Windows: the two failing tests plus the suites b43c6ad touched (wait checks, journal capacity, finalization, gate cycle, gate policy): 205 passed, 165 subtests. ruff passes.
- Publish run 49324712929 (57e736f): every job passed; theta = 0.2.51-theta.20261214-155757.57e736f, gitHead 57e736f.
- Installed to seven targets, no session or router restarted (evidence/release/summary.json). The installed smoke (44 checks, including the sidecar-first check and the auto-checked waits check) passed on all seven.
  - Local npm, CIEL_RUNTIME_HOME, Celly: three-way merge against e7bc643, 3 writes each. Their work_parallel_mcp.py was byte-equal to commit 9674d4c, an ancestor of 57e736f. The merge tool now verifies that ancestry (`--contains`) and takes the release file for such a file. npm keeps its 30 AGY overlay files.
  - Poseidon: merge, 6 writes; its uncommitted n360 work_parallel_workspace.py patch is kept. Grant, Prody, Betty: integrity-verified copy, 6 files changed each.
  - The first install attempt stopped at plan time on that file (local 9674d4c content vs e7bc643 base). Nothing was written.
- Linux 3.11, run as CI runs them (`run_test_group.py unit --shard N/3 --exclude test_work_mod_real_backend.py`, isolated): shard 2/3 1856 tests OK (34 skipped), shard 3/3 2055 tests OK (77 skipped). The finalization suite including the new regression: 132 passed, 5 skipped.
