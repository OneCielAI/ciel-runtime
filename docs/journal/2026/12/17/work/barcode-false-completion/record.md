---
type: Repair journal
title: Barcode false completion evidence
description: Correct explicit unfinished items marked done and improve evidence-based scope coverage guidance without adding execution vetoes.
timestamp: 2026-12-17
tags: [barcode, completion, coverage, work]
---

# Goal

User screenshot 95 reports that Work shows all done despite missing original functionality. Check the exact board evidence before claiming product completion. Do not change barcode feature source or introduce a new Work action gate.

# Confirmed evidence

Barcode scope claude:41fe6023-40b9-4431-8779-8153598ce3a5, workspace e033df3994a6, board version 48: 43 nodes, both goals done.

- n34 (actual design API integration) done at 2026-12-17T14:48:48Z with evidence explicitly saying actual API call not yet integrated in UI and placeholder message remains.
- n35 (button-to-dialog wiring) done at 14:48:55Z with evidence explicitly saying dialogs not yet connected to buttons.
- Goal n1 requests all BarTender functionality including 38 Form/Dialog ports; leaves n24/n25/n26 group only selected named examples. The complete source-to-target coverage is not established by that tree.
- Screenshot mentions 338 C# files. That count and the runtime behavior of every feature have not been independently verified in this runtime repair. Unit/build passes or the model's admission are not complete application QA.

# Plan

Preserve the contradictory completion evidence in audit/progress and reopen only n34/n35 as unfinished through the supported CAS controller. Whole-feature coverage must be inventoried by the barcode project's own authorized agent, preserving existing implementation. Managed guidance should distinguish analysis, skeletons, UI wiring, build/test, actual behavior and whole-goal coverage; unresolved/missing behavior stays unfinished. Native actions remain allowed; no string-based hard validator of truth is introduced.

# QA and deployment

Backed up both workspace SQLite stores using backup API to private TEMP/barcode-false-done-j4pou2gl. Through the supported WorkCtl node-update controller and exact CAS versions 48/49, reopened n34 and n35 as pending while retaining their original contradictory evidence. Verified board v50: n31 in_progress, n34/n35 pending. No barcode project feature source changed. Other completed nodes are not asserted valid merely because these two were corrected.

Managed main/fork/completion guidance now distinguishes analysis, function existence, UI wiring and actual behavior. Whole-port goals require source-to-target verification coverage; all child rows done is not full-scope proof. Incorrect done rows can be reopened with evidence preserved. No hard semantic gate or native tool veto added.

QA: registry/generated-text regressions Windows 13 passed, Linux 13 passed plus 36 subtests. Initial expanded instructions broke existing 4000/4400-character prompt tests (134/136 then 135/136); compressed wording without raising the limits. Final actual plugin suite 136/136 passed; companion suite previously 11/11 passed. Actual Claude loaded both modules and executed fixture Write (TEMP/hotfix-real-mod-5xm1tw98). This validates prompt delivery and board correction, not that a model can never misreport completion. Ruff/diff checks passed. Commit/local install/theta publication pending.
