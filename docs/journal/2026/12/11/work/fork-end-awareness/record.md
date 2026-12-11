---
type: task
title: Fork end awareness, main role hint, review checks, gate checker tools
description: Main is told when a parked fork's session ends; main role and review checks are managed prompts; the gate checker uses main's tools.
timestamp: 2026-12-11
tags: [work, parallel, gate-checker, prompts]
---

# Goal (user 2026-12-11)

1. Ganti: main did not notice that a Work fork had ended. A fork may not declare its end. When it ends on its own, main must still know.
2. Give main a prompt-form hint: its main role is to resolve hold and blocked items and to process Work board items.
3. When a fork ends and asks for review, main also checks that the result was reported to the person or channel, and that any gate block is really true.
4. The gate checker sees and writes what main can (the user's choice: same as main, reads and writes).
5. Ganti n258: a rework that already ran and waits for main read "⚠ Rework" as if it never entered the queue (user approved the display change).

# Findings (measured)

- Ganti `/ca/work/api/v1/parallel`, 2026-12-11:
  - n283 (P0) and n258 (rework) leases were `waiting_input` with the slot given back.
  - Their native agents had been missing from the agent list for 53 minutes (n283) and 17 hours (n258).
  - `parallelSettleEndedForks` handled only `running` leases, so main got no notice.
- n258's rework fork `work-rework-640b51c7…-a1` had started automatically and parked on "Main decides alternative TEST target…". The band label "Rework" came from the review row alone.

# Changes

- Router projection: a parked host lease row carries `parked_wait` (the first recorded wait or block on its chain, from `_parked_chain_wait`).
- ciel-work mod:
  - `parallelNoticeEndedParked` runs after every complete native observation. A parked lease of this process whose fork is `completed`, `failed` or `killed`, or absent for the 30 s grace, gets one host notice to main (`mod_parked_fork_ended`). A wake prompt is sent when main is idle.
  - The notice says that absence alone is not proof of a permanent end, and that a past `running` observation is not current evidence.
  - A notice that is not delivered is retried at the next observation.
  - `parallelReviewLabel` shows "Rework ran; waiting: <wait>" when the replacement lease is parked.
  - Review wake, Stop hold and turn-end reminder carry `mod_review_checks`.
- Managed prompts (`work_texts.py`, regenerated into both mods):
  - `mod_instructions`: review also checks the report and the gate block. Main's main job is resolving hold and blocked items and processing board items. Never call an ended fork "in progress".
  - New: `mod_parked_fork_ended`, `mod_parked_fork_ended_line`, `mod_parked_fork_ended_wake`, `mod_review_checks`.
  - `gate_idle_event` (`work_workflow_prompts.py`): the checker may read everything main can and write files; Work board changes stay in its report.
- ciel-work-gate mod:
  - A `Side gate-check` actor is allowed every non-Work tool main has, Walkie included.
  - Its file writes get main's planning hold. The gate reads the board phase itself, because ciel-work's hooks never run in its own forks.
  - Work board tools stay denied. SSE side actors are unchanged.

# Verification

- Windows regression: 308 tests across write-gate, side-background-prompts, work-texts, parallel-mcp and parallel-total, 0 failures, 32 skipped.
- ciel-work mod 129/129; ciel-work-gate mod 9/9 (two new tests); both `claude plugin validate` passed; ruff clean.
- Harness scenarios:
  - `parked-fork-ended-notice`: absent gives 1 notice, completed gives 1, running gives 0.
  - `rework-review-label-parked` shows "Rework ran; waiting: Main decides alternative TEST target".
- Real-launcher E2E (`evidence/e2e-run3`, isolated config under TEMP, loopback stub, fixture key):
  - t=22.6 s: a real fork reported a question; the lease went to `waiting_input`.
  - The fork ended its turn and left the agent list.
  - t=94.3 s: main's model request carried the notice. The screen shows the wake handled by the idle main.
  - The checks `question_reported` and `main_received_ended_notice` are true.
- `guard_unchanged=false`: the E2E scratch path is absent from both live Claude config files; the change is this live session's own write.
- E2E runs 1 and 2 stopped on driver defects: it read only the last user message, and the question report lacked `evidence`. Both were fixed in the driver; the product code did not change.

- Linux (`ciel-runtime-test-py311`, HEAD plus 13 changed files, LF restored): unit 5953, router 1757, channel 649, runtime 460, all OK.
- The final tree was re-run on Windows after the LF restore: 308 OK; mods 129/9; validate passed; ruff clean.

# QA / release

Code QA passed. The release is recorded in `release.md`.
