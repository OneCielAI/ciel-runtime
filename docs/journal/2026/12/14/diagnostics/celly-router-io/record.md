---
type: Diagnostic
title: Celly router connection failures and synchronous IO
timestamp: 2026-12-14
description: Celly's periodic ciel-runtime-router MCP failures traced to request threads blocked in router.log IO on a stalling volume; logging moved off request threads, request errors and supervisor checks hardened.
tags: [celly, router, mcp, io, stall, logging]
---

# Goal

User order: "celly 세션에서 주기적으로 ciel-runtime-router 연결이 실패해. 로그를 확보해서 본질적인 문제를 찾아서 해결해" — obtain the logs, find the underlying cause, fix it.

# Confirmed evidence

## Client side (what failed)

Claude Code MCP logs (`G:/ciel-bridge-service/AppData/Local/claude-cli-nodejs/Cache/G--ciel-bridge-service/mcp-logs-ciel-runtime-router/`), 2026-12-12 to 12-14, by hour (`correlate-stalls-mcp.py`):

- Main pattern: `Connection error: The operation timed out.` and tool calls failing `after 60s` (Claude's MCP request timeout), plus `MCP session expired during tool call (connection closed)`.
- 225 one-minute failure bursts since the stall watch was installed (12-10 04:54Z); 143 fall inside a recorded router stall ±90 s. The other 82 are all `timed out`; no stall dump exists for them (the probe fires only after 20 s without /health).
- 12-14 11:46Z–11:54Z: the router answered `Ciel Runtime router error: MemoryError:` (12 lines). 12:05:37Z onward: `ECONNREFUSED` every ~5 min until 15:42Z (listener gone). Recovery at 15:48Z was a new launcher run, not the supervisor (router.log.1:16-19).

## Router side (why it did not answer)

`router-fault.log{,.1}` in instance `9385-52ea0f8a2296`, read 12-14 12:55 local: 91 probe stalls since 12-10, 89 with a recovery line (median 67.3 s, max 554.3 s; the other two ended with the process), 21 hold stalls. The frame table and stall classes below cover the first 89 dumps (read before the 12:43 stall). Request-thread top frames (`classify-stall-frames.py`, `stall-frame-classes.txt`):

| Count | Top frame | Caller |
|---|---|---|
| 465 | `runtime_logging.py:161 write` (router.log open) | |
| 392 of those | | `router_http._safe_log` ← `log_message` ← `http.server.log_request` ← `send_response` |
| 46 | `pathlib open` | `runtime_logging.write` |
| 32+19 | `pathlib exists`, `glob scandir` | `router_client_lifecycle.active_pids` ← `/health` payload |
| 14+5 | `socketserver.handle_error` → `traceback.print_exc` → `linecache` (source file reads) | |

Stall classes: 19 stalls had only logging-blocked request threads, 56 mixed logging and other file IO, 8 had no logging frame, 6 had no blocked request thread.

`http.server` logs from `send_response` before headers are sent, so a blocked `router.log` open holds every response, including `/health`.

Fresh stall on the currently installed 57e736f router (12:43:00–12:45:11 local, 150.7 s, hold 119.6 s): request threads in `active_pids` `exists` and `router.log` open; fork-turn-watch in `json.dump`; telemetry retention in `mkdir`; work-retention in `realpath`. MCP logged `work_parallel_status failed after 159s` at 18:44Z.

## Host side (why file IO stalled)

- NTFS Operational event 147 (IO > 30 s) on G: (CT4000BX500SSD1, SATA): PID 98228 (Celly router) 2026-12-10 23:32:43 local, 368,300–368,329 ms in `router.log` read/write, `work-parallel-coordination.json` tmp, `work-parallel.db-wal`; PID 51180 12-12 15:45:05, 31,119 ms `router.log` cleanup. Event 157 (VCB exclusive > 30 s) for Celly-router python PIDs 4772, 98228, 31172, 16696, 76512 and others. Event 147 only records ≥ 30 s, so shorter stalls are not visible there.
- Disk counters: CT4000BX500SSD1 ReadLatencyMax 7,029 ms, WriteLatencyMax 14,653 ms; other disks ≤ 1,321 ms except the C: NVMe (25,652 ms read).
- System event 26 at 2026-12-14 05:46:03 local (11:46Z): "Your system is low on virtual memory" — the same minute the router's MemoryError replies began. System bugchecks 0x7E on 12-08 (×2), 12-09, 12-10, 12-11, 12-12 reboot the host.
- Host bugchecks, symbolized (kd `!analyze -v` with Microsoft public symbols; the `*_analyze_v.txt` files already in `C:\Windows\Minidump` had wrong symbols): the dumps of 12-10 01:30, 12-11 01:36, 12-12 06:58 and 12-14 13:23 local are all `FAILURE_BUCKET_ID 0x7E_C0000420_nt!VmpInvalidateSingleGpaRange`, `Assertion: (((NTSTATUS)(Status)) >= 0)`, `PROCESS_NAME vmmemWSL`, `FAILURE_ID_HASH {a9270265-d553-0ae1-9a99-f3429c97b86d}`; the 12-14 stack starts in a host worker thread (`ExpWorkerThread → MiRebuildLargePages → MiStealPage → VmpFlushTb`) (`host-bugcheck-buckets.txt`). The same bucket and hash are the open issue [microsoft/WSL#41364](https://github.com/microsoft/WSL/issues/41364) (label hypervisor-platform, MSRC case cited there, no fix posted as of 2026-12-08); its reporters tried `pageReporting=false` and `autoMemoryReclaim=disabled` and still crashed. The 12-14 13:23 crash also ended this release's own Docker test run (Linux CI runs in the WSL2 VM). At 14:19 local `vmmemWSL` held 81.6 GB of the host's 139.8 GB committed (limit 195.3 GB; `.wslconfig` `memory=64GB`, `swap=16GB`, `autoMemoryReclaim=dropCache`). Low-virtual-memory popups: 12-10 13:35, 12-11 16:12, 12-14 05:46. Whether WSL2's commit drove the 05:46 low-memory event is not measured.
- 60 s IO sample (elevated, 12-14 ~12:10): Celly router 1,111 MB read / 72,150 read ops; other local ciel-runtime routers 300–5,252 MB read in the same minute.
- py-spy (40 s, non-blocking) of the Celly router: most sampled time in `SqliteStateBackend._load` (Work ledger loaded whole per call), JSON validation, `exclusive_file_lock`, `appended_records` (`celly-pyspy-summary.txt`).

## Process death (not established)

- `Windows fatal exception: stack overflow` in `router-fault.log:1483` (PID 57984, after the 04:57:35 recovery; no stack, no time).
- PID 61816 (started 05:53:44 local) has no exit record; its last dump shows the accept thread in `Thread.start`.
- `router.log` for 11:46Z–12:05Z was lost to rotation. The python crashes at 05:37 and 06:53 local are a different interpreter (`C:/Users/djlov/AppData/Local/Python/pythoncore-3.14-64`).

# Defects fixed (branch `fix/router-io-20261214`)

1. **Logging on request threads** — `RouterLogDispatcher` (`runtime_logging.py`): while `serve` runs, `router_log` enqueues; one `ca-router-log-writer` thread opens, rotates and writes. Bounded queue (50,000 lines); lines past it are counted and the count is logged once the device answers. CLI processes keep synchronous logging. Level filtering uses the in-memory cache only (`cached_allows`). Shutdown flushes with a 2 s bound.
2. **Request-error tracebacks read source files** — `logging_request_errors(ThreadingHTTPServer, router_log)` (`router_server_runtime.py`): failed requests write one `router_request_error` line (file:line in function, no linecache, no stderr).
3. **Supervisor ended on one exception** — `RouterClientSupervisor.start` (`router_client_lifecycle.py`): an exception in a check is logged (`router_lifetime_supervisor_check_failed`) and the watch continues. Reproduced first: one `MemoryError` from the health probe ended the only thread, restart count 0.

# Open items (not fixed in this release)

1. **Wedged router kept alive without bound** — the launcher supervisor keeps a router whose listener accepts while `/health` never answers, for as long as that lasts (`router_client_lifecycle.py` `listener_reachable` branches; fixture: 3 checks → 3 keep-alives, 0 restarts). Observed 11:54Z–12:05Z on Celly and 2026-11-27 on Andy (both after MemoryError). Not changed: a bound means killing a router that may only be busy (longest self-recovered stall: 554.3 s), and restarting during a disk stall starts the new router on the same stalled disk. The bound and its value are a policy choice.
2. **`/health` still reads the disk** — `router-clients/` scan (`active_pids`) and the config load in `do_GET`. Claude's MCP traffic uses `/ca/mcp`, not `/health`; a blocked `/health` affects the supervisor and the stall probe, not MCP calls directly.
3. **12:05Z process exit and the stack overflow** — cause unknown; router.log for that window was rotated away. The supervisor death fixed above is consistent with the 3.7 h without a restart (the launcher is also Python on the same host that was out of commit), but no launcher log line survives to prove it.
4. **Disk itself** — G: (CT4000BX500SSD1) IO of 30–368 s is outside this codebase. Tool calls that need Work state on that disk still wait for it after this fix; only the requests that do not need that IO stop waiting.
5. **Host bugchecks** — the 0x7E reboots (every session and router on the host ends with them) are a Windows kernel assertion in the hypervisor memory path with `vmmemWSL` current, tracked upstream as microsoft/WSL#41364. Outside this codebase; no fix exists in ciel-runtime for it.

Observation, not a defect claim: the Work ledger is loaded whole per call (largest py-spy share); its effect on the failures was not measured.

# QA

- Real router E2E (`stalled-log-router-e2e.py`, isolated TEMP config, fixture provider `127.0.0.1:9`, no real key): every router.log write held 45 s, then 8× `GET /health` + 4× MCP `initialize` + 4× `tools/list` concurrently.
  - Baseline 7bef9d4: **0/16** answered, all `TimeoutError` at 30 s (`e2e-baseline-7bef9d4.json`).
  - Fix: **16/16** answered, max 0.17 s; injected handler fault logged as `router_request_error … RuntimeError: e2e injected handler fault frames=bootstrap.py:13 in faulting_get < …`, no stderr traceback (`e2e-fixed.json`). Baseline printed a stderr traceback and no router.log line.
- Unit tests: `test_router_log_dispatcher.py` (5), `test_router_server_runtime.py` (8), `test_router_client_lifecycle.py` (14) on Windows; affected suites green incl. `test_architecture_contracts.py` 261 (42 skipped).
- Linux / Python 3.10 / publish / install: see [release](release.md).
