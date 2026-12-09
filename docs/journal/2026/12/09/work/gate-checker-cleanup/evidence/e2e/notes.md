---
type: evidence
title: Gate checker E2E (passing run 7)
description: Real launcher, real claude.exe with both mods, real router, loopback stub upstream. Every gate checker step of the spec, with a timeline of the gate record.
timestamp: 2026-12-09
tags: [work, gate-check, e2e, qa]
---

# Setup

- Driver: [gate-checker-cli-e2e.py](../../evidence/e2e/gate-checker-cli-e2e.py) (copy of `.local/scratch-1209/gate-checker-cli-e2e.py`).
  - Isolated `CIEL_RUNTIME_CONFIG_DIR` and `CLAUDE_CONFIG_DIR` under TEMP, with `CIEL_RUNTIME_TEST_ISOLATED=1`.
  - Stub upstream on loopback with key `fixture-not-real`. No real credentials.
  - SSE side intake off.
  - Interval set to 1 minute through REST `settings-update`.
- Board: goal n1 (refs `thread-77`) with n2 (pending, `waiting_on` "fixture CI run 7 green") and n3 (blocked). Nothing can be dispatched.
- The stub plays main (status → instructions) and the gate actor (page → report → finish → decision JSON). It records every main request in `main-requests.jsonl`.

# Result (`result.json`: `ok: true`, `round2_same_epoch: true`, `instruction_requests: 1`)

Timeline from `result.json` `gate_timeline` (gate record, read-only, every change) and `events`:

| t (s) | What happened | Spec point |
|---|---|---|
| 15 → 90 | Gate record at version 0 for 75 s after launch and the settings change (`no_turn_end_status`) | no trigger without a main turn end; time alone starts nothing |
| 91.5 / 92.8 | The person turn starts (v1); its end sends the idle observation (v2, `idle_since` set) | trigger is main's turn end |
| 153.9 | `instructions_requested` 0 (v4), 61 s after that turn end | 1 interval of no activity, no fork, items waiting |
| 154.9 → 156.1 | Main receives the request, reads status (`instruction_epoch` 0, `version` 4) and stores its instructions (`stored: true`) | the gate checker asks main for blocker-check instructions |
| 217.5 | Round 1 queued (`last_trigger_at`), 61 s after main's turn ended (156.4) | next idle interval starts the round |
| 217.6 → 217.9 | Actor `ciel-work:gate-checker-fresh`: page (n2, n3, each with `goal.refs` `thread-77`), report for both, finish (`coverage_complete`), decision | all waiting and blocked items investigated read-only |
| 218.2 | Main gets "Ciel side asks main — gate checker report" for round 1 | report to main |
| 221.6 → 282.6 | Main's report turn ended (`idle_since` 221.6). Round 2 started 61 s later with instruction epoch still 0, and no second instruction request | no fork, nothing released → runs again one interval later with the same instructions |
| 283.3 | Round 2 report to main | |
| 283.7 | `work_gate_check_enabled` set to off; the driver holds | |
| ~306 | Web console Side tab: "Run gate checker" with operator instructions ([web-01](../../evidence/e2e/web-01-operator-run-queued.png): "Queued round 930ae809… (2 waiting or blocked item(s))") | an operator run works with automatic rounds off |
| 306.1 → 307.2 | Operator round (`manual: true`): the actor started 0.5 s after the round was queued and reported both items. Main got the report at 307.2 | |
| after | [web-02](../../evidence/e2e/web-02-three-rounds-processed.png): 3 processed gate receipts. [web-03](../../evidence/e2e/web-03-settings-auto-off.png): Settings shows Automatic gate checker Off, SSE side intake Off, interval 1 | |

- Terminal frames: `screen-01` … `screen-05` (ANSI stripped).
- No Work fork ran at any point, and no wait was released. At most one round was active at a time: the `round_id` column holds one id, and it clears at each finish.
- Which mod path started the operator round's actor within 0.5 s was not recorded. The periodic pump's `gateManualRound` status read runs every 60 s and starts the pump for an operator round.
- Guard: `~/.claude/settings.json` was unchanged. `~/.claude.json` changed; the live Claude Code sessions on this machine write it, and the run used its own `CLAUDE_CONFIG_DIR`.

# Earlier attempts

Attempts 1–6 are kept beside this folder (`e2e-attempt-N/notes.md`). They found two product defects, both fixed with tests that fail on the old code:
- gate status omitted `instruction_epoch` 0 (attempt 4);
- ciel-work refused the actor's bridged round calls (attempt 5).

They also showed that a pending item with only a `release_hint` is runnable (attempt 1).
