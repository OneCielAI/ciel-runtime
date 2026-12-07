---
type: implementation-journal
title: Unified idle gate checker implementation
description: Work in progress replacing investigator and duplicate idle checks with one idle-only gate checker.
timestamp: 2026-12-06T05:00:00Z
tags: [work, gate-check, implementation]
---

# User contract

One gate checker, not separate investigator / turn-end side. Main must have finished its turn; no forks may be pending, starting, running or resuming. Default inactivity interval 10 minutes, editable in environment/menu, web backend and mod settings. Unchanged idle state repeats on that interval. All waits/blocks are inspected, never rotating subsets. Wait/block lasting at least 30 minutes is an additional trigger reason and never overrides the no-active-fork requirement. First cycle asks main for instructions; unchanged cycles reuse; any released wait/block or activated fork resets instructions. Checker reports only; no actionable work leads to main being asked to invoke runtime compact_session after rechecking state.

# Implemented so far (not wired to live triggers)

- `work_gate_policy.py`: pure idle/fork/epoch policy, exhaustive waiting-items inventory, first-observed condition age rather than fabricated historical age.
- `work_gate_cycle.py`: existing GateCheckRecord document persistence, locked/versioned instruction management, single-flight cycle, paged complete manifest, exact item report coverage before finish, cancellation on activity/fork/disable.
- `tests/test_work_gate_policy.py` and `tests/test_work_gate_cycle.py`: 12 tests passed; ruff passed. Includes 501-item paged full coverage, 600-item inventory, 10/30-minute boundaries, instruction reuse/reset, pending/resuming/unknown fork safety and incomplete-report refusal.

# Additional local implementation

- Instruction inventory is paged without returning the full board in the trigger notification. Newly added targets invalidate the pending instruction scope so main must explicitly supplement it.
- Router `work_side_gate_check(unified=true)` now routes poll/status/page/report/report-page/finish through GateCycle; `work_side_investigation(unified=true)` exposes instruction-page and versioned instructions. Legacy callers are not switched yet.
- Findings remain page-readable after finish; exact coverage is still required before finish.
- `work_wait_clock.py` stamps condition transitions at the common semantic WorkPlanStore transaction boundary, including direct mutation callers. Normalization retains the timestamp; note/progress edits preserve it. Existing waits with unknown entry time retain first-observed fallback rather than borrowing updated_at.
- Canonical interval reads the legacy idle alias only when no canonical minutes value exists. Writes through either key remove the alias. Default is 10; 0 means off. Shared settings projection removes the duplicate idle control. English/Korean menu wording describes the approved idle contract; scheduler migration remains pending.
- Latest executed combined service/router/board regression: 142 tests passed, 69 subtests passed. Separate settings menu/CLI/REST regression: 20 tests passed, 49 subtests passed. Ruff passed. These are local automated tests, not app execution evidence.

# Still required

Integrate host activity observations and scheduler; queue/claim/report the unified actor; remove legacy actor/type/lane triggers; complete shared UI and managed prompt migration; full regression and isolated real-engine E2E, settings screenshots, release/install. Local mod now selects unified poll after actual main completion; legacy scheduled gate ticks select maintenance_only for approval/workflow recovery. Investigator automatic preparation and native spawn are retired; owned historical types remain recognizable for cleanup. The duplicate idle prompt path is removed. Separate fork-gate plugin bridges the owned side actor's page/report/finish calls because own-plugin hooks are skipped. Unified gate report resolves only after exact stored coverage and finish; main receives managed report-page/compact guidance. Cancellation/disable blocks renew; retire handles disabled renewal immediately. Manual legacy checks remain compatible. Python targeted regression reached 206 tests and 118 subtests passed before the latest small follow-ups; Work native suite passed 117 tests after unified instruction-once coverage, fork-gate suite 3 tests passed. Plugin validate passed both (existing missing-icon warnings only). No real-launcher E2E, screenshot, Linux verification, commit, push or deployment yet.
