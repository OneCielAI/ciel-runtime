---
type: Repair journal
title: Observatory empty filter
description: Clarify Work board version, progress scope, and an empty filtered view.
timestamp: 2026-12-17
tags: [work, terminal, observatory]
---

# Goal

Investigate screenshot 97 and prevent the Work panel from looking like it still contains completed rows after the processing filter reports zero. Clarify that board progress does not establish whole-product completion. Verify and deploy locally and on theta.

# Evidence

The screenshot showed the processing filter, zero matching rows, and visible old completed labels. The barcode board was independently read as version 53 with no open nodes; the footer SSE identity state was later open. Source inspection shows the client applied the filter correctly but used a different element shape for occupied rows and blank padding, and narrow work lists removed their row containers entirely. This is a rendering hardening target, not proof of the terminal's internal paint mechanism. The number labeled SESSION was props.version, not a session identifier.

# Change and QA

Label the revision `WORK / BOARD v…` and the progress fraction `보드 …`. Keep stable, full-width row slots and display a filter-specific empty message. In actual Windows ConPTY, the initial ASCII-space implementation still left `CompletedBeta` visible after switching from Done to Running. Captured ANSI output showed consecutive non-advancing erase operations around that row. Replacing blank padding in vacated work slots with printable non-breaking spaces eliminated the old labels in the same actual CLI scenario. No claim is made about every terminal renderer.

Four Node-renderer regression cases passed on Windows, including stable slot dimensions and blank overwrites in narrow/wide views. Actual Claude Work pane: completed view showed both fixture items, then `WORK 0` and `처리 중인 항목 없음` without either old label. Isolated fixture used no inference. Evidence: local scratch `observatory-filter-source/empty-processing-view.txt` (initial reproduction), `observatory-filter-final/{result.json,empty-processing-view.raw,empty-processing-view.png}` (verified terminal stream and reconstructed screen). This change does not mutate boards, leases, or approvals.
