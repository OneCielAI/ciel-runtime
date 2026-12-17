---
type: Repair journal
title: Delayed fork lifecycle recovery
description: Restore actual native fork dispatch after the Work host reinitializes during its configured start delay.
timestamp: 2026-12-17
tags: [test1, work, start-delay, recovery]
---

# Goal

User ordered restoring Work fork execution in E:/test1, followed by local deployment then theta publication. Do not replace dispatch with serial main implementation or silently increase priority concurrency.

# Observations

Session claude:54110a9d-efb0-480e-b96f-8a4c58a984ba, workspace 3872555c92df. n57 was reserved at 08:41:32Z with 300-second P3 start delay; Work session-start notice reappeared at 08:43:11Z, before scheduled 08:46:32Z start. At 08:51Z native agent_id/status remained null. Main used ledger_takeover and implemented n57.

n59 was reserved at 08:51:30Z, scheduled about 08:56:30Z. Main attempted takeover at 08:56:04Z, before its five-minute delay was due. Do not describe n59's pre-deadline wait as proof of the n57 lifecycle bug. Explicit work_parallel_run returned already_assigned with agent_id=null; that was not evidence of an actual worker start.

Source resetParallelHostState clears parallelPending at session.start; delayed timer callbacks captured the old starts lifecycle and return without native spawn when it changes. Existing hydrate reconciles already listed native agents but does not immediately restore an unlaunched delayed reservation. Exact repair/regression is in progress.

The failed policy request mixed priority_limits with unsupported total_limit in changes. Capacity was not proven causal; no concurrency setting was altered by this investigation. The screenshot's empty end_turn is an independent model-output event, not proof of why native spawn was missed.

# QA and deployment

Implemented private engine-state persistence of exact reservation/request capabilities and absolute due times. Reload restoration keeps the original deadline; CAS transfers the module owner and claims one callback before launch. Native scope/owner/preflight checks remain. Session end/clear invalidates in-flight callbacks. No priority/start-delay setting changed.

Actual Windows launcher baseline 45a39bb: reserve n3, touch only disposable plugin source before the 20-second fixture delay, wait 110 seconds; no native fork request, lease still reserved/slot=true. Baseline evidence: scratch delay-native-baseline2/result.json. This is an actual engine reproduction, not just a unit harness.

Same real launcher with fixed source: reserve then reload; the exact same lease became submitted with a real native host id, slot=false and a verified worktree. Fixture upstream observed the fork request and actual completion tool round trip. Result checks all true at scratch delay-native-fixed/result.json (TEMP/fork-resume-e2e-tien3d8o). Real home hash equality was false during both runs while other live sessions were writing; no causal claim is made. Child configuration was explicitly TEMP-isolated and used fixture-only upstream credentials.

Focused reset/reload/reload-race/paused/released/item-done/preemption/clear/end and state-write failure compensation regressions: Windows 13 passed; Linux 13 passed plus 16 subtests. Actual plugin engine suite 136/136 passed. Failed private-state persistence now releases the never-started exact reservation before returning the error, rather than leaving its slot until stale cleanup. Final actual launcher rerun and deployment pending. No live session restart or test1 implementation file write performed by this runtime repair.

# Reserve-reply race follow-up

A final actual launcher rerun initially failed even after scheduled-state persistence: its source touch occurred 168 ms after reservation commit, before workspace preparation finished and before the reserve reply could be retained. This is not described as a passing run. A later debug rerun passed, confirming timing sensitivity rather than disproving the failed observation.

Extended the private CAS journal with a capability-free pre-reserve intent. A reloaded same-process host takes over that intent, checks fresh exact native names and own unbound lease, then releases/requeues a lost reply instead of silently keeping the slot; a late old response cannot launch after owner transfer. Missing snapshots retain the intent. Unknown/other-live owners are not released. Scheduled assignments still preserve original deadlines and tokens.

Focused Windows 14 tests passed, including pending-reply reload/cancel/late-commit/native-present/foreign-owner modes. Linux delayed-start suite: 10 passed, 16 subtests. Actual final launcher reservation-during-reload run passed all checks: same lease e8d7bdd1884646649d8c474243fae807 became submitted with host af58e157f1f8519f6 and slot=false, fixture upstream observed actual fork/report. Evidence scratch delay-native-reserve-gap/result.json, TEMP/fork-resume-e2e-brs21gj_. Home guards were unchanged in this final run.

# Local release

Final commit e3a2d553f7a09fe1613cff0eb5e6572d0a40b8a7 installed first to registered home/global npm/Celly/Grant as 0.2.51-hotfix.e3a2d55 with backups/overlays preserved and no forced session restart. Installed 16-check smoke passed all four targets; actual installed modules loaded and executed fixture Write (TEMP/hotfix-real-mod-gh4b6apo). Then pushed to theta; publication run 50021533093 is being watched. Process restart losing all engine state remains distinct from an in-process module reload; no claim of recovering every historical takeover is made.
