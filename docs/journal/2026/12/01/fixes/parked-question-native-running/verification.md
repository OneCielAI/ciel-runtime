---
type: verification
title: Prevent late running native observation from trapping parked question leases
description: Andy n3245 (0a8bc632) and Celly 20:42:29 exact parked lease recovery refusal root cause and fix.
tags: [work, parallel, question, recovery, coordination]
timestamp: 2026-12-01T20:54:00Z
---

# Observed defect

In the 20:12, 20:16, and 20:49 UTC monitoring ticks, both Andy (`n3245` lease `0a8bc6325a1f4dc2baf46fe208b80b30`, `20:02:59Z`, `20:16:01Z`, `20:43:29Z`) and Celly (`20:42:29Z`) failed recovery with `exact parked lease and current question receipt required`.

Read-only inspection of Andy's ledger and coordination sidecar for `0a8bc6325a1f4dc2baf46fe208b80b30` showed:
- Ledger: `state="waiting_input"`, `slot=False`, `host_id="acbdb684b18e41e55"`.
- Coordination: `state="active"`, `native_status="running"`, `exit={"kind": "question", "digest": "fd3c81e6..."}`.
- Timestamps: question receipt `created_at=1796154061.371`, followed 6.6 seconds later by `native_seen_at=1796154067.959`.

While the worker finished its question turn, `native_observation` observed `status="running"` and called `coord.update_native(lease_id, "running")` without checking whether the ledger lease was parked (`waiting_input`, `slot=False`). `update_native` reopened `run["state"]` from `"waiting"` to `"active"`, causing `_verified_recovery_context` (`work_parallel_mcp.py`) and `recoverParkedWorker` (`register.js`) to reject recovery against that exact parked question receipt.

# Fix

- `ciel_runtime_support/work_parallel_receipts.py`: add `parked=False` parameter to `update_native`. When `parked is True` and `exit.kind == "question"`, keep/restore `run["state"] = "waiting"` instead of reopening to `"active"`. Preserves default `parked=False` behavior for resumed running workers.
- `ciel_runtime_support/work_parallel_mcp.py`: pass `parked=(lease.get("state") == "waiting_input" and not lease.get("slot"))` in `_observe_coordination_row`, and accept `run["state"] in ("waiting", "active")` in `_verified_recovery_context` when the lease is parked (`waiting_input`) with an exact matching `question` exit receipt so already-affected leases recover without manual state edits.
- `ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`: accept `run.state` in `['waiting', 'active']` in `recoverParkedWorker` when `lease.state === 'waiting_input' && lease.slot === false` with matching `question` exit digest.

# Verification

- RED on isolated `feature/priority-models` HEAD (`9bfd005`): `test_late_running_observation_keeps_parked_question_recoverable` failed with `AssertionError: 'waiting' != 'active'`.
- GREEN on Windows, Linux py311, Linux py310, and native `claude plugin test ciel-work` recorded in `log.md`.
