---
type: inventory
title: Gate checker cleanup inventory
description: Every code path that is removed or changed so only the one gate checker remains, found by grep on fix/gate-checker-cleanup (base b7ab230).
timestamp: 2026-12-09
tags: [work, gate-check, cleanup, inventory]
---

# What runs today (base b7ab230)

| Path | Where | What it does | Fate |
|---|---|---|---|
| A. unified idle checker | `register.js` `armIdleReminder`/`idleReminderTick` (15 s poll after a turn end) → `work_side_gate_check{unified:true, operation:poll}` → `work_gate_cycle.GateCycle` | the spec's checker; never ran on Andy | keep, re-trigger |
| B. 60 s gate tick | `register.js` `scheduleGateCheck` (session start + every turn end) → `work_side_gate_check{maintenance_only:true}` | `loadTexts`, `remindPendingReviews`, thread reads, approval re-check, delegation forks, `gateHostRound` | delete; move `loadTexts`/`remindPendingReviews`/`workflowNotice` to event points |
| B1. host round | `register.js` `gateHostRound`, router `host_report`/`host_due`, `work_gate_check.host_report` | pump + status read + record + log; no notice | delete |
| B2. approval re-check | router `approvals_due` batch, `workflow_event(check, checks)`, `register.js` `workflowApprovalReads`/`workflowApprovalResults`, `side-intake.js` `sideApprovalRead` export | re-reads approvals the SSE already delivers | delete (SSE path `readApprovalRequests`, `note_check`, `check_state`, `approval_request_read` stay) |
| B3. delegation | `work_workflow_tools` `delegate`/`delegation_bound`/`auto_delegations`/`delegated_event`/`delegations_due`/`delegation_prompt`, `work_workflow_delegate` tool, `work_parallel_mcp._workflow_review_fork`/review-fork reviewer, `register.js` `workflowRound`/`workflowDelegate`/`workflowAgentComplete`/`workflowAgents`/`workflowPending`, settings `work_workflow_delegate_pending`/`_minutes`, REST/ctl `workflow_delegate`, web delegate buttons, prompts `proposal_fork`/`review_fork`, record field `delegation` | delete |
| C. legacy rounds | router legacy branch (tick_rows/tick_event/thread reads/parked/stalled/silent), `work_gate_check` (all but config helpers), `work_silent_forks.py`, `work_gate_threads` `threads_for`/`advance`/`clean_reads` + thread cursors, `round_gates`, manual legacy `request_report` (`gate_check_run`), side `gate_pins`/`_gate_pin_matches`/`stall_notices`/`_record_stalls`, legacy report branch in `side_intake_mcp.run`, prompts `gate_actor`/`gate_verification_contract`/`gate_recheck`/`gate_review`/`turn_end`, `side-intake.js` retired-receipt refusal | delete |
| D. turn investigator | `work_turn_investigation.py`, `work_side_investigation` legacy branch, `turn_investigation` lane/route/prefix/fresh type in side pipeline and both mods, storage migration step, prompts `investigation_*`, `mod_overrides` extra key, decision field `investigation_report` | delete |

# Kept on purpose

- `work_gate_threads` `record_event`/`bind`/`source_bindings`: the SSE side claim uses node↔thread bindings (`thread_bindings`, `side-intake.js` wait targets and workload scoping). Only the thread cursor half served legacy rounds.
- `fork_answers`: a generic side decision field checked against the generic parked projection (`work_wait_release.parked_projection`), not a gate-round structure. Legacy rounds were one source of parked-fork facts; this order does not name the field, so it stays. `stall_notices` goes: its rows came only from the legacy `stalled_forks`/`silent_forks` listings and its told-once mark exists only to stop those listings.
- `work_workflow_main_delegates`: see [goal](goal.md).
- The 60 s periodic pump (`startPeriodicPump`, user 2026-11-18): not a gate check.

# Merge

- `work_side_investigation` is removed; `work_side_gate_check` carries every operation of the one checker: host `poll`, main `status`/`instruction-page`/`instructions`/`report-page`, actor `status`/`page`/`report`/`finish`, and the external `run` (with prompt, regardless of the flag).
- Router advertises capability `gate_checker`; the mod calls the checker only when the router advertises it.

# Found while updating the tests

- Retired idle reminder (ff1463d, 2026-12-03): `work_idle_reminder_minutes` is not a settings row; it is a write alias that moves its value to `work_gate_check_minutes`, and an old config value is still read. Its menu metadata was dead and described the retired "model reminder": the ranges, presets and help text in `work_settings_menu.py`, the label in `recent_menu_text.py`, and `IDLE_REMINDER_DEFAULT`/`IDLE_REMINDER_RANGE`. All of it is removed. The alias read and write stay, covered by `test_work_gate_settings_alias.py`.
- Pending items with only a `release_hint`: the removed rounds' `gates()` listed them (c35b735), `work_gate_policy.waiting_items` does not. I first added them to `waiting_items`. The first E2E run then showed Work dispatch starting forks for such an item (n3, "Held until review"), so it is runnable, not waiting. The addition was reverted, and the inventory stays waiting (`waiting_on`) and blocked items, as the spec says. `test_work_release_hints.py` now asserts both.
- Goal context: each gate row in the removed rounds carried its goal's id, title, priority and refs (the source thread). A round manifest item under a goal now carries `goal: {id, title, priority, refs}`.
