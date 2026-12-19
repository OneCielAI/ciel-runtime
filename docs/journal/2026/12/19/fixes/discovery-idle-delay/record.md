---
type: Repair journal
title: Work discovery waits for the idle interval and needs an unfinished item
description: The "Work 미결 아이템 탐색" Stop block fired 1-4 s after every main turn end, even on a board with nothing unfinished; it now reaches main only after work_gate_check_minutes of idle, and never without an unfinished item.
timestamp: 2026-12-19
tags: [work, discovery, stop, idle, gate-check]
---

# Goal

The user wrote on 2026-12-19, with Image #109 (a Stop hook block that read "Ciel Work stopped: unfinished items remain but none can run now … Work 미결 아이템 탐색: …"):

- "이 메시지는 메인세션의 턴이 종료되고 아무런 포크가 없을때 나오는건데 바로 나오는게 아니라 5분 혹은 10분 설정값에 따라서 나오는거 아닌가? 지금은 턴이 종료되자마자 바로 나오는거같은데"
- "또 미결아이템이 없으면 나오면 안되는데 지금은 무조건 나오는거같아"

Done means:

1. The discovery request reaches main only after the `work_gate_check_minutes` idle interval. Idle means main's turn ended, no Work fork is running and there was no activity.
2. It never comes when no item is unfinished.

# Evidence

**Timing.** Kimbob transcript `H--ciel-kimbob/90dd13bd…jsonl`: each `stop_hook_summary` carrying this block came 1-4 s after the assistant's `end_turn`:

| end_turn | Stop block |
| --- | --- |
| 03:43:06.562 | 03:43:09.654 |
| 04:09:34.955 | 04:09:38.972 |
| 04:30:02.490 | 04:30:05.684 |
| 04:51:38.906 | 04:51:40.066 |
| 05:13:59.064 | 05:14:03.549 |
| 05:22:34.689 | 05:22:38.527 |

The file holds 93 of these blocks.

**Nothing unfinished.** On the same session, kimbob router 9466 `GET /ca/work/api/v1/board` returned:

- 17 nodes, 0 unfinished;
- active root `n280`, status `done`;
- queue 0;
- `continuation.actionable` 0, `waiting` 0, `blocked` 0.

**Cause in code.** `register.js` `workStop`, on the no-actionable branch, returned `discoveryNotice(…)` as a Stop `block` without checking whether any item was unfinished (`openWork`). The approval-ask and no-progress branches did the same. The only throttle was a 5-minute floor (`discoveryLast`). Commit `ff1463d` (2026-12-03) had moved the wait reassessment to an idle interval but left discovery on the Stop.

# Change

- **No block at the Stop.** `armDiscovery` records the reason and the board version, then arms one timer for the gate checker's interval (`gateInterval`). When the router's gate poll reports another `interval_minutes`, the timer is rescheduled (`discoveryReschedule`).
- **What cancels it.** The timer uses the gate checker's fences: lifecycle, main turn epoch, person-input epoch and fork epoch. Any activity in between drops it: person input, a main turn, a compact, a fork start, a checker round or a session change.
- **Checks when it fires.** Every one of these must hold, or nothing is sent:
  - the native agent list shows no running Work fork;
  - the board is re-read and its version is unchanged;
  - auto continue is on and discovery is enabled;
  - `openWork(s)` holds: an unfinished active goal or a queued goal.
- **Delivery.** It is sent as a host notice with a wake (`mod_discovery_notice` / `mod_discovery_wake`, both in the managed registry). The first line is "Ciel Work 유휴 N분(메인 턴 종료, 실행 중인 포크 없음): …".
- **Once per board version.** The wake turn's own Stop does not arm another delivery. A person's input clears that marker.

# QA

| QA | Method | Result |
| --- | --- | --- |
| The Stop has no block, nothing shows at the Stop, and delivery comes only after the interval (5 min from the router poll), once per board version | `claude plugin test` "discovery waits for the idle interval and is not shown at the Stop" | Passes. Nothing at 299 s, one notice at 301 s, none after a wake turn on an unchanged board, and the next one 5 min after a person's input |
| Nothing is sent when no item is unfinished | "discovery is never sent when no item is unfinished" | Passes. Nothing in 30 min |
| Person input or a running fork cancels it | "activity during the idle interval cancels discovery" | Passes |
| Whole ciel-work suite | `claude plugin test ciel-work` | 139/139 |
| Real load | `run_load_gate.ps1` | No refusal lines (checked before the try/catch hardening) |
| Python harnesses on Linux | `test_work_mod_real_backend` alone; `test_work_mod_write_gate`; 10 text/mod files | 121 tests in 1126 s, OK (4 skipped). 237, OK (32 skipped). 10/10 rc=0. In the 12-file parallel run, real-backend hit the 1200 s `timeout` (rc=124) after 120 of its 121 tests had run; run alone it passed. |
| Robustness | `armDiscovery` and `discoveryReschedule` swallow their own errors | A discovery failure never changes the Stop or the gate check. register.js sha256 `e82275c5…` |
