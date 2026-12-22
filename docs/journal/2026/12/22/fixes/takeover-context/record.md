---
type: Repair journal
title: Usable recovery context after main takeover
timestamp: 2026-12-22
tags: [work, takeover]
description: Diagnose Barcode n194 restart and takeover loops and fix verified recovery-context defects without new enforcement.
---

# Goal

Repair the user-observed situation where neither fork recovery nor main takeover produces useful execution. Provide exact assigned Work identity, existing workspace and executable next actions through normal product interfaces; no blanket gates or destructive live ledger edits.

# Observed evidence

Barcode n194 main called main_takeover at 2026-12-22T01:55:19Z. The original fork issued tool calls at 01:55:38-39Z. Takeover recorded at 01:55:43Z, native transcript interrupted at 01:55:49Z, and the tool returned active takeover at 01:55:50Z. After the 01:59Z restart, the original lease is unreported/slot=false with terminal reason main_takeover. Main status projections contain the active takeover and actual workspace path.

The actual workspace contains the ciel-barcode-rust path component and exists. Main repeatedly omitted that component or ran commands at the launch parent directory. Main also repeatedly called work_status(root_id=n194), which returned is-not-a-goal errors; n194 is a child item. Earlier assistant advice calling the worktree deleted was incorrect.

# Changes

* A takeover answers with the exact recorded workspace path, a read_item call and a next step, also when the workspace cannot be observed; no object claims a clean or changed tree without an observation.
* work_status(root_id=child item) names the item_id call and the true goal.
* The prompt summary keeps next.root_id and lists the active goal's waits separately; the global continuation order is unchanged.
* TaskStop answered with deny or isError is not reported as stopped; the native list is read again after the call.
* fork_diagnose shows the current native list beside the router's older observation.
* New model-facing text is in the managed prompt registry.

# QA

* Python Work tests: 630 run, 32 skipped, no failures (baseline 625 had one outdated wording assertion after the first edit).
* claude plugin test: ciel-work 141/141, ciel-work-gate 14/14 (re-run by the main session).
* Real claude.exe with both mods and a real isolated router ([driver](evidence/mod_load_e2e.py), [result](evidence/mod-load-result.json)): the second turn's Work summary carries next.root_id and active_goal_waits for the waiting goal. Debug log: no module refusal; only the engine's re-entry skips.

Not verified: no live takeover was performed on the Barcode board. Receipt acceptance, notification wording or router health are not proof that native execution resumed.
