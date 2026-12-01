---
type: verification
title: Work resume and automatic rework dispatch
description: Diagnosis and isolated regression evidence for the Poseidon errors and missing replacement dispatch.
tags: [work, rework, resume, observatory]
timestamp: 2026-12-01
---

## Observations

- Poseidon `n79`: the item was absent from board v282. The question was surfaced and the worker took a slot before the resume transition misreported missing goal approval. The prior SendMessage path did not release that slot on refusal.
- Poseidon `n95`, `n50`, `n75`: these were historical rework rows with bound replacement generations that had already ended. Their continued presence in the dispatch view did not mean that no fork had started.
- Celly `n1616`: the review had committed all stages, but its replacement reservation was absent and the launch journal showed `none`. The old pump skipped the row rather than restoring the reservation.
- Observatory press: the pane open waited for router reads before calling the native open API. Those reads shared no deadline.
- Andy disconnect flood (2026-12-01 07:48:17–07:48:28Z): `router-fault.log` showed zero crashes between 2026-11-30 20:25:16 (PID 65088) and 2026-12-01 01:48:27 local (PID 3020). Our `restart-router` terminated PID 65088 at 07:48:17Z, closing port 9515 for 10 seconds (`ECONNREFUSED` on active fork `n3245` and main). During that gap, `parallelTurnComplete` looped over all ~85 tracked `parallelBound` entries without breaking on MCP disconnect, logging 85 identical `Work reconciliation: Parallel read failed: MCP server "ciel-runtime-router" is not connected` lines, while `parallelReconcileAtTurnEnd` also issued redundant `reconcile` calls on already-parked slotless `waiting_input` leases and did not prune closed entries.

## Verification

- Windows isolated finalization, owner and hook harness: 333 run, 301 pass, 32 existing skips. New scenarios exercised refusal with exact-version slot rollback, suppression of stale question wake, and one immediate replacement bind both on a decision and after restoring a missing reservation.
- Disconnect short-circuit & parked-lease pruning (`test_turn_reconcile_disconnect_breaks_once_and_skips_parked_slotless_leases`): RED reproduced 6/6 duplicate `Work reconciliation` logs and 0 reconnects; GREEN passed on Windows (204 run, 172 pass, 32 skipped), Linux Python 3.10 and 3.11, and native Claude plugin suite (102 pass, 0 fail).
- Existing Linux Python 3.10 and 3.11 containers: each 272 run, 266 pass, 6 existing skips. Regression includes orphan release of an unbound replacement, restoration of the same id and worktree, and binding of that generation. The historical bound row test reproduced the stale projection before the fix.
- Native Claude plugin validation passed with the existing missing icon warning. Plugin tests: 102 pass, 0 fail. The native Inspector button test injected a 12-second details read, and the entire test finished in 3.87 seconds. This is fixture behavior, not a production screenshot.
- Real backend targeted integration: 3 run, 3 pass for owner offline staying inert, owner proof arriving and dispatching, and the bound predecessor's terminal, web, mod, and model views. An earlier draft that sent the launcher pid itself failed the offline test; that host field was removed and the same test passed.
- Ruff, diff, project metadata, and Python compilation passed. Published/install/live results are tracked separately from these isolated tests.
