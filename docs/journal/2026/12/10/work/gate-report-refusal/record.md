---
type: work-record
title: The gate checker sees why a report or finish was refused
description: Betty's and Prody's gate checker actors saw only "work_side_gate_check was refused or failed" and repeated the same wrong calls; the router now names every refused item and the mod passes the reason through
tags: [work, gate-checker, betty, prody, mod]
timestamp: 2026-12-11T06:30:00Z
---

# Goal

User report, 2026-12-11 (Image #45): "게이트 체커가 계속실패하고있어". The screenshot
shows a gate checker actor whose `work_side_gate_check` report calls all end in
"Error: work_side_gate_check was refused or failed"; the actor writes "the
report loop seems flaky. I have 10 reported of 11", then guesses at schema or
character problems.

# Findings (measured)

Read-only reads of the actors' own transcripts on the .12 host (Betty u42,
Prody u41), last 24 h, through `.local/scratch-1210/gate-fail-probe4.py`; each
call replayed offline against the manifest the actor had paged
(`gate-fail-classify.py`).

- Betty session 26697479: three gate actors (rounds 747cde85, 9ae9543d,
  b77d8313), 157 calls, 111 refused. Prody session 89fe54f7: 14 actors, 32
  refusals.
- Every refusal the actor saw was the same text. The router's reason never
  reached it: `ciel-work-gate/hooks/register.js` `parsed()` replaced any
  `isError` result with "<tool> was refused or failed".
- What the router actually refused (replay of `GateCycle.report/finish`):

| Refusal | Count | Actor behaviour |
| --- | --- | --- |
| finish with items still unreported | 60 | called finish again and again |
| item not in the round's manifest | 25 | kept resending ids from other goals (n2199, n2231, …) |
| item already stored with different content | 15 | rewrote stored findings |
| finish after its own successful finish (Prody) | 13 | round already finished; text said "no longer active" |
| entries sent as a JSON string | 6 | — |
| duplicate item in one report | 4 | — |
| other operation name / `action` instead of `operation` | 14 | mod deny "not available to a side actor" |

- None of these is a transport or schema fault; each call was refused by a
  validation rule whose text the actor never saw.

# Change

- `work_gate_cycle.GateCycle.report`: checks every entry and refuses with one
  message that names each bad item and why (not in the manifest, listed twice,
  missing finding/evidence, already stored with different content, not an
  object), says nothing was stored, and tells the actor to resend only
  unreported manifest items once. A non-array `entries` names the shape it got.
- `GateCycle.finish`: an incomplete finish names the unreported items (first 20
  and a count). A repeated finish of the round it already finished answers
  like the first one (`already_finished: true`) and changes nothing.
- A page/report/finish on a round that is not active says whether it is
  already finished ("nothing more to report; end with the decision JSON") or
  was cancelled by main or fork activity.
- `ciel-work-gate` mod: a refused bridge call returns the router's first line
  ("work_side_gate_check refused: …") instead of the generic text; the router's
  recovery advice for main is left out. A gate actor's call with no or another
  operation is told the four operations it has.

# QA

See [log](log.md) and `evidence/`.
