---
type: change
title: Every ended gate round's report reaches main
description: A gate round cancelled by main or fork activity, or whose actor ended or failed before finish, now keeps its findings and reaches main through its receipt's durable notice, labelled finished, cancelled or incomplete
tags: [work, gate-checker, ganti, side-notice]
timestamp: 2026-12-11T22:00:00Z
---

# Goal

User 2026-12-11 (approved improvement 1): gate checker reports must reach main
even when main or a fork resumes (the round is cancelled) or the actor ends
incomplete. Normal cancellation and errors stay distinct, and a partial report
is never presented as a full one. No new actor, no raw main injection beyond
the established durable notices, no broad new hard limits, manual and
scheduled runs preserved.

# Findings (measured)

- Grant (Ganti) gate receipts, `.local/scratch-1211d/ganti-gate-receipts.json`
  (45 rows): 4 quarantined as `invalid_answer` with
  `work_side_resolve: gate report is cancelled or incomplete; reread gate status
  and finish every manifest item before resolving`; 17 rows left `received`.
- Code before this change (`caa4823`):
  - `GateCycle.poll` cancellation only moved `active_round` to
    `last_cancelled_round`; the round's findings stayed only while it was the
    current round, and the next round replaced it (`state['round'] = ...`), so
    `report_page` refused the old id.
  - `side_intake_mcp.work_side_resolve` refused the actor's final decision for
    any cancelled or unfinished round, so its report never reached main.
  - A cancelled round's never-claimed receipt stayed `received` (no actor runs
    for a cancelled round, and nothing settled it).

# Change

- `work_gate_cycle.py`
  - A round ends with a `status`: `finished`, `cancelled` (normal; `reason`
    `main_resumed`, `fork_resumed`, `fork_state_unknown`,
    `instruction_epoch_changed`, `automatic_disabled`, `host_restarted`,
    `inbox_admission_failed`) or `incomplete` (`actor_ended_before_finish`, or
    `actor_failed` with `error` {category, reason, attempts}).
  - Ended rounds are kept under `rounds` when the next round starts;
    `report_page` reads any kept round and returns `status`, `reported`,
    `total`, `coverage_complete`, `finished`, `cancelled`, `reason`, `error`,
    `trigger`. `coverage_complete` counts entries only; only `finished` is a
    full report.
  - `report_pending` marks a round whose report is owed to main until its
    receipt holds the notice (`pending_reports`, `report_staged`).
    `terminate` ends a running round as incomplete. `finish` keeps its
    full-coverage refusal. `report()` is unchanged (main's work).
  - A failed inbox admission owes main nothing (no actor ran).
  - Records written before round status read as before: finished stays
    finished, anything else reads cancelled; they are not re-delivered.
- `work_gate_report_delivery.py` (new): `stage` settles the round's receipt as
  processed with the report as its `side_notice` (the existing durable route the
  host appends to main once), when no actor will: a cancelled round at once, a
  finished or incomplete one when its claim is no longer live. `reconcile`
  stages every owed report; `actor_failed` ends a running round as incomplete
  on a terminal (quarantined) failure; a retryable failure keeps the round for
  the existing retry. The notice: `gate_idle_report_lead`,
  `gate_idle_report`, then `gate_idle_recheck` for a finished round or
  `gate_idle_partial` otherwise, the status JSON, then the actor's own reply.
- `side_intake_mcp.py`: resolve ends an unfinished round as incomplete and
  commits the report with its exact status (no more refusal); claims reconcile
  first and start an actor only for a running round; gate notices are offered
  whatever the round state; a terminal failure stages the partial report.
- `work_mcp_tools.py`: the gate poll reconciles right after it cancels a round
  (`reports_staged` in its answer). `queue_round` stages once admitted, for a
  round a concurrent observation already cancelled.

# Open

- Kept rounds have no retention bound (the 20-round bound I first wrote was an
  unrequested limit and was removed). Grant ran 45 rounds in about 2.5 days;
  every gate call reads and writes the whole record. Retention is a user
  decision.
- No JS change; delivery uses the host's existing `main_notices` path. Real
  launcher E2E: see [record](record.md) QA.

# QA

See [log](log.md).
