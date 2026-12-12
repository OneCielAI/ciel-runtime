---
type: task
title: Gate checker reliability (selected 1, 2, 3)
description: Gate findings reach main whatever the round's end; exact lookup provenance; router-evaluated typed waits; Prody failed-fork patch; Poseidon dispatch race.
tags: [work, gate-checker, grant, prody, poseidon]
timestamp: 2026-12-11T23:30:00Z
---

# Goal

The user (2026-12-11): Grant's gate checkers often failed to reach main and did
not look up current external facts. Of four proposals the user selected:

1. Findings reach main even when a round is cancelled or ends without the
   actor's final JSON — [delivery](delivery.md).
2. Exact external targets and per-finding source / checked_at / observed —
   [typed checks and provenance](typed-wait-checks.md).
3. The router evaluates explicit internal dependencies (item done, capacity,
   urgent hold) — [typed checks](typed-wait-checks.md).

Not selected and not implemented: (4) applying a checker's "met" verdict
automatically.

Added in the same release: Prody's own failed-fork fix (compared against its
preimage, adopted with a regression test), and the Poseidon P3 "capacity"
report — [diagnosis](poseidon-dispatch-race.md).

# QA

| Check | Result |
|---|---|
| Real launcher (2eb809a), gate-only, actor ends without finish | fixed: main gets `status: incomplete` + partial rule; HEAD: no notice in 240 s ([fixed](evidence/gate-delivery-e2e/fixed-result.json), [head](evidence/gate-delivery-e2e/head-result.json)) |
| Same run, finished round | main gets `status: finished` + recheck rule |
| Same run, typed waits | item_done met with proposal; external target verbatim, met null; legacy null; no wait released |
| Real launcher, explicit dispatch vs host reservation | fixed: `already_assigned` with the lease; HEAD: `capacity reached for P3 (1/1)` ([evidence](evidence/dispatch-race/)) |
| Grant sequence (round queued 43 s / 16 s after finish) | HEAD: resolve refused, receipt stays received; fixed: processed, notice offered ([probe](evidence/grant-sequence-probe.py)) |
| ciel-work plugin suite | 132/132 on 2eb809a, repeated ×4; one earlier run showed 1 fail whose output was not captured (cause unknown) |
| ciel-work-gate plugin suite | 9/9; both validate |
| Windows changed-area Python suites incl. architecture contracts | 1196 passed, 75 skipped, 0 failed |
| Linux Python 3.11 groups on 2eb809a | router 1757 OK, channel 649 OK, runtime 460 OK, unit 5989 with 1 error (see [log](log.md)) |

# Open

- Kept gate rounds have no retention bound (an unrequested 20-round cap was
  removed); whether to bound them is the user's decision.
- Provenance fields are claims; they cannot prove a lookup happened.
- Poseidon's 504/transport errors: upstream cause not established.
