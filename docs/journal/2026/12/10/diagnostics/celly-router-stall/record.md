---
type: diagnosis-note
title: Celly router stalls and the stall stack record
description: Celly froze several times; its router wrote no log and answered no health probe for 1.5 to 5 minutes while the listener accepted connections. The logs cannot name the blocked code, so the router now writes every thread's stack during such a stall. Also the dangerous-removal prompt that held Celly at 15:23Z.
timestamp: 2026-12-10T16:20:00Z
tags: [router, stall, celly, faulthandler, dangerous-rm]
---

# Goal

User report (2026-12-10): the local Celly session freezes from time to time.
Done when each freeze is traced to what the records show, and anything the records cannot show is made recordable, released and installed.

# Evidence

Celly's router log (`router-instances/9385-…/router.log`, pid 30172, started 01:30:39 CST) and its main transcript, read only. All times are CST.

- [Lines per minute](evidence/celly-router-lines-per-minute.txt). The router normally writes 500 to 900 lines a minute. It wrote almost none at:

  | Window | Lines |
  | --- | --- |
  | 01:39–01:42 | none |
  | 02:10–02:13 | 5 to 44 per minute |
  | 02:25 | 1 |
  | 02:48–02:53 | 27, then none |
  | 03:41–03:43 | 5 to 9 |
  | 04:17 | 27 |
  | 07:49–07:50 | 5, then none |

- During each window the launcher logged `router_lifetime_keep_alive reason=listener_reachable_health_busy`: the port accepted connections, but `GET /health` got no answer. Clients that had waited were cut off (`router_post_client_disconnected` … `WinError 10054`).
- The 02:48 window is the freeze the user saw: main sent a model request at 08:48:00Z and its transcript has nothing more until 08:53:03Z ([non-access lines](evidence/celly-stall-0248.txt)).
- Other routers on this machine kept writing during that window, so the machine itself was not stalled.
- Main's Work tool calls often took 1 to 6 minutes. For example, `recover_parked_worker` took 337 s and 355 s, and `work_parallel_item_review` took 285 s.
- Before each window, several very large model requests were in flight: 380k to 860k tokens, 1.4 to 3.3 MB bodies, from main and the P1/P3 forks. Requests of the same size also passed through in about a second at other times.
- `fork_turn_watch` scans ended late (36 s, 47 s, 58 s) right as some windows closed. The scan before the 02:48 window started only after that window ended, so these scans are not proven to cause the stall.
- `router-fault.log` had only start headers. The router had no way to record what its threads were doing while it was not answering.

Not known: which code held the router. Two explanations fit the logs, and nothing above tells them apart:

- one thread held the GIL in a long C call, for example on a very large body;
- request threads waited on a shared lock or file.

# Change

- `ciel_runtime_support/router_stall_watch.py` writes every thread's stack to `router-fault.log` while the router does not answer, in two ways:
  - **hold:** a C-level timer (`faulthandler.dump_traceback_later`, 30 s) that a watch thread re-arms every 5 s. It fires only if that thread could not run for 30 s, meaning the GIL or the process was held. It reads the stacks without the GIL.
  - **probe:** the router's own `GET /health` every 15 s, with a 20 s timeout. If it is unanswered while Python threads still run, the watch writes every thread's stack once per stall.
  - Each stall gets a dated `=== router_stall …` line in the record and a `router_stall` line in router.log. Recovery is logged too.
  - Stacks stop once the record reaches 16 MB.
- `fault_log.record_handle()` gives the watch the open record. `previous_fault()` now reads a crash's frames from after its own marker, so an earlier stall dump is not reported as the crash.
- `RouterServerRuntime` starts the watch once the listener is up and stops it after `serve_forever`. `ciel_runtime.py` passes the record, an inline self probe of `GET /health` and `router_log`, keeping the facade at its 4,980-line bound.
- This records the cause; it does not fix it. The fix waits for the first recorded stall.

# Dangerous-removal prompt (same session, 15:23Z)

- Celly's console showed "Dangerous rm operation on critical path: /10-red.log … Do you want to proceed?" with main waiting on it. Celly had run `rm -f /10-red.log /10-red.start` to remove two stray files.
- Celly's launch did not have the option on:
  - its router log has no `claude_dangerous_rm_auto_allow env=` line;
  - its `settings.json` still registers the tool guard's `PermissionRequest` hook;
  - in the installed build (`d9396ea`), the option was opt-in and not a REST setting.
- Commit `33c747c` makes it on by default and adds it to the Work settings (REST, web, ctl, menu). It applies at Celly's next launch.

# Verification

- `tests/test_router_stall_watch.py` (6 tests):
  - In a subprocess, a real C call holds the GIL for 2.5 s. The C timer writes `Timeout (…)` and the holding frame `project_huge_prompt`, and the watch then writes `router_stall kind=hold … stacks=above`.
  - An unanswered probe dumps once, with the test and probe threads named, and logs the recovery.
  - A full record keeps the log line and writes no stacks.
  - A crash after a stall dump is reported by its own frames.
  - The runtime's default effect is a no-op.
- With `tests/test_fault_log.py`, the Windows result is 9/9.
- `tests/test_architecture_contracts.py` and `tests/test_router_server_runtime.py`: 267 run, 0 fail.
- Real router: [stall-watch-router-smoke.py](evidence/stall-watch-router-smoke.py) runs `ciel_runtime.py serve` from the tree with an isolated config. The probe's `GET /health` showed up in the access log every 15 s (10:03:02, 10:03:17, 10:03:32). No stall line and no stack were written in 50 idle seconds.
- Dangerous-removal default: 22 Windows tests (`test_dangerous_rm_auto_allow`, `test_dangerous_rm_launch`, `test_prelaunch_panel_projection`, `test_work_live_settings`, `test_work_settings_menu`).
- Linux (`python:3.11` container, the publish workflow's groups):
  - with `33c747c` alone: compileall OK, unit 5887 OK, router 1751 OK, channel 649 OK, runtime 460 OK;
  - with the stall watch: channel 649 OK and runtime 460 OK; the first unit run failed one test, because `ciel_runtime.py` is held to 4,980 lines and the wiring added 12;
  - after the wiring went onto the existing line (4,980 lines): unit 5887 OK and router 1757 OK.

# QA

| Done-when item | Result |
| --- | --- |
| Each freeze traced | Done for what the logs show: router stalls at seven windows, the 02:48 one matching the user's freeze; the 15:23Z hold was the removal prompt |
| What the records cannot show made recordable | Done: stall stacks in `router-fault.log` |
| Released and installed | Done: 18d22a2 published as 0.2.51-theta.20261210-173935.18d22a2 (publish run 48603075779 success), hash-checked install to local home, npm global, Celly (G:) and Prody (u41); installed smoke ok on all four ([release evidence](evidence/release/)); no router restarted |
| Cause of the stalls | Open: needs the first recorded stall, after Celly's router restarts on this build (user's decision) |
