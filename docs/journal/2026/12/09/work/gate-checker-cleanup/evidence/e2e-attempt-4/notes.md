---
type: evidence
title: Gate checker E2E attempt 4
description: The real CLI reached main's instruction store, which exposed a product defect. Gate status omitted instruction_epoch 0, so main's store was refused.
timestamp: 2026-12-09
tags: [work, gate-check, e2e, defect]
---

# What happened

- `e2e-4.log`: the person turn ended at t=92.4. The instruction request reached main at t=153.0, 61 s later with a 1-minute interval. Main read `work_side_gate_check(operation=status)`.
- `main-requests.jsonl`, t=153.1: the status result had `version` but no `instruction_epoch`. `GateCycle.status` listed `instruction_epoch` only when the key was stored, and it is not stored until the epoch first advances. The instruction text tells main to take `version` and `instruction_epoch` from status. The store `operation=instructions, epoch=<missing>` was refused at t=153.2 with "gate instructions require integer epoch and expected_version; read status first", so no round could start (timeout at t=303.7).
- Fix: `GateCycle.status` always returns `version` and `instruction_epoch` (default 0). `test_work_gate_unified_mcp` now reads both from status the way main does. On the old code it fails with `KeyError: 'instruction_epoch'` ([status-epoch-before-fix.txt](../../evidence/status-epoch-before-fix.txt)).
