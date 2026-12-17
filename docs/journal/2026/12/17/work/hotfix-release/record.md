---
type: Release journal
title: Work freedom local hotfix
description: Install the tested Work patch before resuming accumulated issues and test1 rework recovery.
timestamp: 2026-12-17
tags: [hotfix, deployment, work, recovery]
---

# Goal

User ordered immediate hotfix deployment first; then finish existing pending work and new E:/test1 reports. Do not restart live sessions or erase local overlays. New requirement: agents must be able to reconcile stale lease/review bookkeeping after verifying actual completion, rather than leave items permanently unfinished.

# Deployment evidence

Commit 64a79b808b1def2983924675e420e10e48db0a9d pushed to theta. Actual local version is 0.2.51-hotfix.64a79b8, installed from that exact committed snapshot before waiting for public npm publication.

Four local targets updated: registered home, global npm, Celly sandbox npm, Grant sandbox npm. All per-file writes have backups; three-way merging preserved the home work_parallel_stranded.py overlay. Each installed target passed 16 checks including actual disposable ledger parked question/completion transitions, launch beta=0, >60% compaction prompts and native-action veto removal. No live session restart was performed.

Private backup locations remain under system TEMP with prefix ciel-before-hotfix-. No credential-bearing ledger is copied into this journal.

# Outstanding publication verification

Publish run 49996959779 is not successful: quality and unit shard 2/3 failed. Exact failures are being investigated; do not claim npm publication complete. Full Linux parity of the committed snapshot is running separately in the reused container.

# New test1 report scope

Screenshot 86/87: item n30 (Template) remains pending with a decided rework and unlaunched replacement; screenshot shows 16/17 done, zero running forks, Review 1. Read-only identification found workspace 3872555c92df, plan version 44 and n35 already done. These are observed state facts, not proof that n30's implementation is complete. Verify source/output evidence before changing completion. No test1 feature source was modified during hotfix installation.

# QA status

Local four-path installation and installed checks passed. Actual installed CLI env command (native/routed/direct fixture paths) returned beta=0. Real Claude 2.1.351 launched through the installed native runtime with observed child beta=0. A separate isolated real Claude run loaded both installed plugins and executed Write against a loopback fixture upstream; actual marker HOTFIX_REAL_WRITE_OK and returned tool_result verified. Evidence: TEMP/hotfix-real-mod-kw1h9s8r and scratch hotfix-actual-launch/result.json. No real model credentials used. Public npm release remains in progress/failed gates; new rework/self-reconciliation fix is not included in 64a79b8.

# Actual test1 recovery

Executed the existing project coverage checker: all 16 groups returned OK/ALL_OK; this checker establishes basename coverage and a pseudocode marker heuristic, not semantic correctness of every documented action. Directly read the formerly missing ItemInfoModal section, including route, purpose, Close and load pseudocode.

Backed up work-state.db and work-parallel.db via SQLite backup API to private TEMP/test1-work-recovery-qfatu8ft. The installed WorkCtl supported in-process controller accepted exact-session node-update with expected board version 44 and operation id hotfix-n30-evidence-complete-20261217. Result version 45: n30, n18 and n1 done. Ran existing close_resolved_reviews: n30 predecessor review became finalized/close, all stages true, blocked null; both n30 leases are done with slot=false. No project source/output was edited. This confirms the new completion path can repair the board without the old module's native-call veto.

# Remaining bug diagnosis

The test1 half-stage rework had accepted=true and deciding with blocked=null after its replacement disappeared. Investigation of the code and TEMP regression found that owner/admission refusal was not journaled once accepted=true, and the host pump selected deciding rows only when blocked was non-null. Source correction and regression verification are in progress, separately from the installed first hotfix.
