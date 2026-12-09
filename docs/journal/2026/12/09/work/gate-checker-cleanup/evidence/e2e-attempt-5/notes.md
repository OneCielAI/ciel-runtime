---
type: evidence
title: Gate checker E2E attempt 5
description: With the status fix, main stored instructions and the first round started one interval later. A second product defect then surfaced. ciel-work refused the actor's bridged page/report/finish calls.
timestamp: 2026-12-09
tags: [work, gate-check, e2e, defect]
---

# What happened

- `e2e-5.log`:
  - t=93.3: the person turn ended.
  - t=157.4: the instruction request reached main.
  - t=158.7: main stored its instructions with `instruction_epoch` 0 from status (`stored: true`, version 5).
  - t=220.6: round 1 was queued with trigger `idle` and 2 items (n2, n3), 61 s after main's turn ended.
  - t=221.5: the gate actor (`ciel-work:gate-checker-fresh`) started and called `work_side_gate_check(operation=page)`.
- The actor's transcript showed every call refused: page, report and finish all returned "ciel-work-gate: $.mcp.call(ciel-runtime-router, work_side_gate_check) refused: work_side_gate_check: main uses operation status, …". The ciel-work-gate plugin bridges the actor's calls with `$.mcp.call`, and that call passes through ciel-work's own `tool.call` hook with origin plugin `ciel-work-gate`. My new main-operations deny in `register.js` treated those calls as main's.
- The round never finished. The router refused the actor's decision (`invalid_answer`, quarantined), so no report reached main. That refusal is correct for an unfinished round.
- Fix: `register.js` passes `work_side_gate_check` calls with operation status, page, report or finish when they come from the ciel-work-gate plugin. Main (engine origin) is still refused for page, report and finish, and the host's poll is not bridged. Test: `test_work_mod_write_gate.test_gate_actor_round_calls_bridged_by_the_gate_plugin_pass` (scenario `gate-actor-bridge-origin`). It fails without the fix ([bridge-origin-before-fix.txt](../../evidence/bridge-origin-before-fix.txt)). The `claude plugin test` binding test did not catch this, because it does not chain the ciel-work hook.
