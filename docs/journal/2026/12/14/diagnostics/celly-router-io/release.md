---
type: Release Record
title: Router IO release to theta and installs
timestamp: 2026-12-14
description: Linux CI parity, theta push, Publish to npm, and installs for the router IO fix.
tags: [release, theta, router, celly]
---

# Goal

Release the [router IO fix](record.md) the usual way: Linux CI parity, push to `theta`, verify Publish to npm, install the published package to the seven targets without restarting running sessions, smoke each install.

# Linux and Python 3.10

Same commands as the publish workflow, in the reused containers, on a copy of the fix tree (file hashes of the four changed modules match the commit):

| Group (py311) | Result |
| --- | --- |
| router | Ran 1765, OK (skipped=2) |
| runtime | Ran 460, OK (skipped=19) |
| channel | Ran 649, OK (skipped=81) |
| unit 1/3 | Ran 1972, OK (skipped=90) |
| unit 2/3 | Ran 1857, OK (skipped=34) |
| unit 3/3 | Ran 2055, OK (skipped=77) |
| unit-real-backend | Ran 120, OK (skipped=4) |

Python 3.10 (python-minimum steps): compileall OK, import smoke OK, `test_pty_exit_status_race.py` OK, unit 1/3 Ran 1972 with 9 errors — the identical set to baseline 7bef9d4 (diffed), all tests that need `node`, which the container lacks. The first 3.10 run was cut by the host bugcheck at 13:23 local (see [record](record.md), host side); the container was started again and the job rerun.

# Publish

- Push: `57e736f..fb9f903 HEAD -> theta` (fast-forward; carries 7bef9d4 journal + fb9f903 fix).
- [Publish to npm run 49384680025](https://github.com/OneCielAI/ciel-runtime/actions/runs/49384680025): success — quality, test (router, runtime, channel, unit 1/3, 2/3, 3/3, unit-real-backend), python-minimum, publish.
- Registry `theta`: `0.2.51-theta.20261214-204346.fb9f903`, gitHead `fb9f9039527773d1fcaa27bd44732b8159d05f34`.

# Installs

Published version installed to npm-global, HOME runtime, Celly, Grant, Prody, Betty and Poseidon. All seven installed-package smokes passed **49/49**, including a real isolated HTTP server answering while its log writer is held, and draining the held records after release. Evidence: `evidence/release-fb9f903/summary.json` and `installed-*-smoke.json`.

Local npm / HOME / Celly and Poseidon used a three-way merge (no conflicts); Poseidon's local-only `work_parallel_workspace.py` was kept. Grant / Prody / Betty used verified-package copies with backups. No running session or router was restarted.

# QA

- Release/install QA passed: Publish successful, registry gitHead exact, seven targets on the published version, seven 49/49 installed smokes.
- **Live Celly adoption is not verified**: router PID 68996 started at 14:17 local, before this install, and remains on the old in-memory code. Its pre-install stalls at 14:36/14:40 were 74.7/39.4 s (durable lock / synchronous logging respectively). No claim that the fix already prevented a recurrence in that running session.
- All unresolved items and limits remain explicit in [record](record.md), including disk-dependent Work calls, health disk reads, unknown earlier process death, and host kernel bugchecks. Host OS/WSL settings were not changed.
- Additional read-only workload sample, 14:20–14:59 local: 9,046 POST `/ca/mcp`, 890 GET `/health`; `channel_mcp_http` tool counts included 7,601 `work_host_page`, 687 `work_side_claim`, 305 `work_parallel_status`. These counts do not establish which calls caused disk latency.
