---
type: change
title: Typed wait checks and exact lookup provenance
description: Optional versioned release_hint.check; the router evaluates internal checks and shows results and release proposals; findings record source, checked_at and observed.
tags: [work, gate-checker, waits, provenance]
timestamp: 2026-12-11T23:30:00Z
---

# Contract

`release_hint = {condition, lookup, prompt?, check?}`. `check` is optional,
version 1, one of:

| kind | fields | router result |
|---|---|---|
| `external` | `source`, `target` (exact URL, message/run ID, file path) | always `met: null`; source/target shown verbatim |
| `item_done` | `item_id` | `true` when that node's status is `done` |
| `capacity_available` | `priority` P1–P5 | evaluated only with the exact ledger, scope, P1–P5 total and P0 exclusions; otherwise null |
| `urgent_released` | `root_id` | uses the scheduler's actual urgent hold |
| `all` | `checks` (one level) | null if any part is null |

Hints without `check` keep working; their prose is never machine-read. A
malformed explicit check is refused before any write (board or question
receipt). Routers advertise `wait_check`; the fork guidance
(`mod_fork_wait_check`) is appended only then, so an older router is never
sent a key it refuses.

# Where it shows

`work_side_gate_check` instruction-page and page items carry `wait_check`
`{board_version, check, met, evidence, release_proposal?}`; status carries
counts; report-page entries carry their item's `wait_check`. A
`release_proposal` is only a proposal: main rechecks the current board and
clears through `work_node_update(clear_wait=true, expected_version)`. Option 4
(automatic release from a checker's verdict) was not selected and is not
implemented.

# Provenance

Each gate finding needs `source`, `checked_at` (ISO-8601 with timezone) and
`observed` (raw value or the exact lookup error). A lookup older than the round
start is stored with `stale: true`, not refused. These fields record the
actor's claim; they do not prove a query happened.

# Side actor view

`side-intake.js compactReleaseHint` dropped any hint with an unknown key, so a
typed check would have hidden the whole hint from the SSE actor. It now keeps
`check`; `test_side_intake_mod` fails on the old file (KeyError) and passes on
the new.
