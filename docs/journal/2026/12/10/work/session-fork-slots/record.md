---
type: work-record
title: P1–P5 fork slot limits counted per session
description: Another folder's forks no longer hold this session's fork slots
tags: [work, parallel, slots, kimbob]
timestamp: 2026-12-10T12:30:00Z
---

# Goal

`H:\ciel-kimbob` dispatched P5 item n56 and no fork started, although kimbob
ran no fork. Each session must have its own P1–P5 slots.

# Evidence

- kimbob router (port 9466) status: `this_session_by_priority` all 0,
  `other_sessions_by_priority` P1 2, P3 1, P4 1, P5 1; P5 diagnosis `full`.
- The fork ledger is one file per machine (`CONFIG_DIR/work-parallel.db`,
  8eee6e8 2026-11-03) and `active_by_priority` counted every session's slots.
- The device ledger held 1028 leases of 4 conversations; every held slot
  belonged to `G:\ciel-walkie` (P5 n3324, and a P3 lease whose owner process
  is gone).

# Change

- `active_by_priority(..., scope=)` counts one conversation's slots; reserve,
  rework, recovery, restart revival, slot holds, the wait lane and the
  stranded admission all pass the admitted lease's scope.
- The priority diagnosis, the status views and the web capacity section count
  this session's slots; other sessions' slots are listed apart.

# QA

- New test `test_each_session_has_its_own_priority_slots`: fails on the base
  (`active slot capacity reached for P5 (1/1)`), passes with the change.
- Windows: 90 Work parallel/wait/p0/side/web/ctl test files, 1571 tests, one
  failure that pinned the old device-wide count; that test now pins the new
  contract and passes (74/74 with the web UI test).
- Linux publish groups: see [log](log.md).

# Not done here

The ledger file is still shared by every folder on the machine; the
per-workspace ledger follows as its own change.
