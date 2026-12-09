# Changes

- 2026-12-09 — Task opened: Celly console lines per fork round and the gate checker that never ran (theta 5e23924).
- 2026-12-09 — Confirmed Celly version (`0.2.51-theta.20261209-105251.5e23924`), diagnosed both symptoms, moved fork-count log to debug, consumed owned Work/side reports at `agent.report`, and verified with unit tests and real-CLI E2E (`prompt_dropped_rows: 1→0`, `forks_confirmed_rows: 2→0`, gate round 1 reported).
- 2026-12-09 — theta `0.2.51-theta.20261209-181518.78d4fd7` (78d4fd7) published and installed in 4 places (local home, npm global, Celly, Prody); installed smoke passed; no restarts.
- 2026-12-09 — Re-verified after a session restart: npm theta and all four installed register.js hashes match 78d4fd7; Celly restarted on 78d4fd7 (20:14Z router, 20:17Z session) and a finished fork left 0 console rows.
