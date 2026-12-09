# Changes

- 2026-12-09 — theta `0.2.51-theta.20261209-035615.b36c11e` published and installed in 4 places (local home, npm global, Celly G:, Prody u41); installed smoke passed everywhere; no restarts.
- 2026-12-09 — Removed two leftovers found by an unreferenced-definition scan (`_investigation_receipt_active`, `_board_snapshot`); 3827af0 was pushed to theta before the scan.
- 2026-12-09 — Real-launcher E2E run 7 passed (turn-end trigger, instruction request, rounds 1 and 2, operator run with automatic rounds off). Record verification filled in.
- 2026-12-09 — E2E attempts 4 and 5 found two product defects (gate status omitted `instruction_epoch` 0; ciel-work refused the actor's bridged round calls); both fixed with tests that fail on the old code.
- 2026-12-09 — Reverted counting pending items with only a `release_hint` as waiting (E2E attempt 1: Work dispatch runs them).
- 2026-12-09 — Inventory extended (retired idle reminder metadata, goal context in round items).
- 2026-12-09 — Goal recorded from the user's 12-06 redefinition and the 12-08/12-09 orders and decisions.
