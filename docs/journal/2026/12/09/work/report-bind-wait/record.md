---
type: verification-note
title: A fork report that arrives before the host bind waits for it
description: The router refused a fork's report as "worker lease is not active" when it reached the router before the host bound the lease; a report on an unbound reservation now waits for the bind (up to 30 s).
timestamp: 2026-12-09T09:40:00Z
tags: [work-parallel, lease, bind, race]
---

# Goal

User order (2026-12-09): fix the lease bind race.
Done when: a fork whose report reaches the router before the host's `bind` is accepted, with no change to what a report may do. Shown by unit tests and by a real-CLI run where the race actually happened.

# Evidence

- Run `schema-e2e` ([record](../parallel-tool-schemas/record.md)): the stub fork's report came 1.4 s after `work_execute`, and another came 0.1 s after its spawn. Both were refused "worker lease is not active". The bind landed 1.43 s after reserve.
- Order on the host: `register.js` `parallelDirectSpawn` reserves, spawns with `$.agent.spawn`, then sends `event: bind` only after the spawn returns. The fork runs concurrently and holds its `worker_token` from the spawn prompt.
- `work_parallel_mcp.report` authenticated the token, and `_worker_event` then refused any lease that was not `running`. A reservation stays `reserved` until the bind.
- The router serves MCP calls on threads (`ThreadingHTTPServer`), and calls from one claude process are concurrent. In a real-CLI router log, request 33 (`work_parallel_event`) completed after requests 34–49, and request 51 (`work_parallel_report`) completed before request 50 (`work_parallel_event`).

# Change

- `work_parallel_mcp.report`: when the authenticated lease is an unbound reservation (`reserved`, slot held, no host id), it polls the ledger every 0.2 s until the bind lands, for up to `REPORT_BIND_WAIT_SECONDS` (30).
  - If the reservation is released or its capability rotates meanwhile, the report is refused as an invalid capability.
  - If the bind does not land in time, the report is refused with the managed text `worker_report_bind_pending`. It says nothing was reported and to report again with the same arguments.
  - After the wait, the report goes through the unchanged `_worker_event` checks.
- `work_mcp_tools`: logs `work_parallel_report_bind_wait lease=… waited_ms=… bound=…` whenever a report waited.
- `work_texts.TEXTS['worker_report_bind_pending']`: a new managed prompt (REST/web/ctl/menu override like every Work text).
- Tests:
  - `tests/test_work_parallel_mcp.py`: 4 new tests. A real-thread bind arrives 0.4 s into the wait and the report is accepted. A bind that never lands is refused and changes neither the ledger nor coordination. A reservation released during the wait revokes the report. A bound lease does not wait.
  - The rework worktree tests and the mod real-backend bridge call `report(..., bind_wait=0)`. They model a lost bind on a single-threaded bridge, and their refusal text is now "worker lease is not bound yet".

# Verification

- Windows: `test_work_parallel_mcp.py` 59/59; `test_work_parallel_mcp`, `test_work_parallel_rework_worktree`, `test_work_parallel_finalization` 271/271; `test_work_mod_real_backend.py` 120 run, 0 fail (3 skipped).
- Real CLI ([bind-race-cli-e2e.py](evidence/bind-race-cli-e2e.py), isolated config, loopback stub):
  - [bind-wait-e2e](evidence/bind-wait-e2e) runs 1–4 and [bind-race-e2e](evidence/bind-race-e2e) natural-1…8: all `ok`, 0 refused reports.
  - natural-7 hit the race. When the fork's first model request arrived, its lease was still `reserved` with no host. The router logged `work_parallel_report_bind_wait lease=9d77c261… waited_ms=1016 bound=true`, and the first report was accepted (`submitted`).
  - `--hold-bind=3` (a 3 s SQLite write hold after reserve) did not produce the race. The fork's first request also waited for the hold, so it came 0.3 s after the hold ended in both base and fixed. That run proves nothing either way and is kept only as a record.

# QA

| Done-when item | Result |
| --- | --- |
| A report before the bind is accepted | Done: unit (real thread) and real CLI natural-7 (`waited_ms=1016 bound=true`) |
| Nothing else a report may do changed | Done: same `_worker_event` path after the wait; released or rotated capability refused |
| Lost bind still reported | Done: refused with the managed text after the wait; repair paths unchanged |
| Released and installed | Done: theta `5e23924` on local home, npm global, Celly, Prody; not Ganti (access denied) |

# Release

Released with the restart fork recovery fix as theta `5e23924` (`0.2.51-theta.20261209-105251.5e23924`), installed in 4 places with smoke passed; see [its record](../restart-fork-recovery/record.md#release). Not installed on Ganti (install path access-denied).
