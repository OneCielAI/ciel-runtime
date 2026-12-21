---
type: Diagnostic journal
title: n603 scope drift after fork compaction
description: Trace the observed transition from submitted UserManual worker to sibling-task coordinator before considering any new restrictions.
timestamp: 2026-12-20
tags: [work, fork, compaction, role, evidence]
---

# Goal

Investigate why the n603 Work fork spawned three audit agents. User explicitly requested causes before restrictions. No agent-spawn restriction applied.

# Source

Local transcript: `C:/Users/djlov/.claude/projects/E--test1/ea91d74c-1a63-4cb2-add9-8086b993b4f4/subagents/agent-ad5f1831f81eebf4e.jsonl`. Read-only inspection; unrelated application files were not changed. The router tool-call log independently confirms the three audit calls and rejected review-recovery call. Full transcript is not copied here because it includes worker capability values and unrelated project context.

# Observed sequence (UTC)

| Time | Transcript line | Observation |
| --- | --- | --- |
| 21:46:38 | 3 | Native fork boilerplate says worker, not parent continuation; execute one directive, do not spawn subagents, report once and stop. Assignment is n603 UserManual only. Its path includes the broader parent goal. The appended Work directive also says Agent/Explore follows native permissions and necessary subtasks may be performed, creating conflicting guidance. |
| 23:29:04–05 | 375, 377 | Worker submits completion. Router returns state submitted, slot_released true. |
| 23:32:17 | 379 | Native automatic compaction boundary: preTokens 358488, postTokens 13621, duration 191778ms. |
| 23:32:17 | 389 | Summary includes the parent's entire migration goal and other unfinished sites. It omits worker-only/one-directive/no-subagent/stop-after-report instructions. It incorrectly says n603 completion has not been sent, while the preserved receipt above confirms submitted. It also lists TransferService, TSMobile and WarehouseMap as pending work. |
| 23:32:28 | 408–414 | Work status reads fail with unavailable conversation identity. |
| 23:32:34 | 420 | Worker acknowledges UserManual report accepted, then announces continuing the other three sites. This is explicit scope drift from its n603 assignment. |
| 23:32:46 | 431–433 | Three Agent calls request audits of TransferService, TSMobile and WarehouseMap. |
| 23:33:13 | 444–445 | Worker calls main-only recover_submitted_review; role check refuses it. |

# Conclusion and limits

The trace establishes an automatic-compaction boundary immediately before the observed worker-to-coordinator scope drift. Its continuation summary loses the original role/stop directives, contains sibling work as its own pending tasks, and contradicts the preserved completion receipt. The next recorded behavior follows that broader scope. Native Agent availability explains why those calls executed, but calling that alone the root cause was incomplete: the fork initially did receive an explicit no-subagent instruction.

Not yet established: the internal reason the summarizer omitted role and produced stale pending state; why native Work status identity forwarding failed; exact transport request content after compaction beyond transcript snapshots. No claim of deterministic model causation or universal prevention is made. No new blocking policy is justified or applied by this investigation.
