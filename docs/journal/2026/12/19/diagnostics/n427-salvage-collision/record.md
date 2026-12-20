---
type: Repair journal
title: A second fork of one item could never be salvaged after an outage
description: Test1 n427 lease 4ac61b5c kept its slot for 93 minutes because its host_salvage receipt had the same content digest as the previous lease's receipt.
timestamp: 2026-12-19
tags: [work, parallel, fork, salvage, receipt, outage]
---

# Goal

The user wrote on 2026-12-19 (16:46Z), with Image #110 from the Test1 session (`ea91d74c`):

> 이세션이.. .llm 공급자와 인터넷이 연결이 종료되어있다고 한참만에 복구되었는데 복구후 재시작했을때. 포크들이 스스로 재시작을 못하고. 병렬처리도 펌프가 안된거같은데 확인

Done means: the cause is found from recorded evidence and reproduced on the real router code. The request was to check, so no code is changed here.

# Evidence

Sources: `workspaces/3872555c92df` (lease DB, `work-parallel-coordination.json`, `work-parallel-native.json`), `router-instances/9468-3872555c92df/router.log`, the main transcript, and the subagent transcripts `agent-abd2e990d8f5a5151.jsonl` and `agent-af8d4c2096ae65347.jsonl`. Times are UTC. The router log is UTC-6.

- sglang (`127.0.0.1:33001`) refused connections (502, WinError 10061) from 07:52Z until 16:20Z.
- n427 had three leases. None of them had a workspace.

| lease | fork | API retries | exit-contract nudge | receipt |
| --- | --- | --- | --- | --- |
| e88efa41 | a3f5df799bb9 | — | — | host_salvage `6177b1ce`, blockers `["error"]`, 10:08:14Z |
| 44eea019 | abd2e990d8f5 | 20/20, exhausted 12:23:08Z | 12:23:24Z → 502 | host_salvage `36cd86e8`, blockers `["native agent absent"]`, 12:28:58Z |
| 4ac61b5c | af8d4c2096ae | 20/20, exhausted 14:43:14Z | 14:44:41Z → 502 at 14:49:00Z | **none** until main_takeover `1ed09eab` at 16:22:44Z |

- 4ac61b5c: the native list last showed the fork (status `failed`) at 14:49:07Z. After that it was absent. This matches `fork_stop: not listed in this process` in the takeover reply.
- An absent fork goes through `parallelSettleEndedForks`. That calls `host_salvage` with reason `native agent absent` (`register.js:4693`).
- For a lease without a workspace, `host_salvage` builds `{done:[], remaining:[item], blockers:[reason], workspace:null, next_step:<fixed text>}` (`work_parallel_mcp.py:4790`). `persist_receipt` keys a receipt by `sha256(body)`. If that digest already belongs to another lease, it refuses with `receipt already belongs to another run` (`work_parallel_receipts.py:919`).
- I recomputed the digest of the body 4ac61b5c would send: `native agent absent` → `36cd86e8d9d4`. That digest is 44eea019's receipt. The same item, reason, workspace and next_step give a byte-identical body.
- The mod swallows the refusal (`catch { return false }`, `register.js:4669`). It retries after `ABSENT_EXIT_GRACE_MS` with the same body. `router.log` shows 12–16 more `work_parallel_event` calls per 10 minutes from 08:50 to 10:10 local (14:50–16:10Z) than in the hours before. That is one extra call every 30–50 s, which matches this retry loop. The router log does not record event names, so this match is not direct proof.
- The running lease kept n427's P3 slot. So the pump did not dispatch a new fork when sglang came back at 16:20Z. The item moved again only when main took it over at 16:22:44Z.

Reproduction (`evidence/repro_salvage_collision.py`, output in `evidence/repro-before-fix.txt`) runs on the real router handler:

```
first lease salvaged: f5a668218f10
second lease reason='native agent absent': REFUSED receipt already belongs to another run
second lease state/slot: running True
```

Not confirmed: 44eea019 was seen `failed` at 12:27:47Z and 4ac61b5c at 14:49:07Z, but neither got a `native failed` salvage receipt. No log records whether that call ran or what it returned. The fix does not depend on this.

# Cause

A host salvage receipt of a lease without a workspace has no field that identifies the lease. If a later lease of the same item is salvaged for the same reason, its receipt digest is the earlier lease's. The router refuses it on every retry, so the lease keeps its slot until main acts.

# Fix

The user then said to keep fixing and deploying on my own (2026-12-19 18:32Z: "니 임무는 지속적으로 수정 개선 배포를 알아서 하는거자나").

The two receipt bodies the host builds itself now name their lease, so two leases can no longer produce the same body:

- `host_salvage` (`work_parallel_mcp.py`): `next_step` of a workspace-less salvage reads "Resume the recorded assignment of lease <id>; …". The workspace salvage text names the lease as well.
- `main_takeover` (`work_lease_takeover.py`): `next_step` ends with "Taken over from lease <id>." Without a workspace this body had the same exposure.

The receipt store is unchanged. A first attempt keyed receipts by `sha256(lease, kind, body)` in `work_parallel_receipts.py`. `test_work_parallel_rework_worktree` then failed with `detail digest mismatch`: the installed beta `57dbfb3` reads the same coordination file and validates `sha256(body) == key`, so a new key would make that build refuse the whole file. That attempt was reverted. Receipts a fork writes (completion, handoff, question) are not changed. They come from the fork's own text, so a second lease does not repeat a fixed body.

Receipts already stored keep their digests. An existing run replays its stored receipt through the `prior_exit` branch, not by rebuilding the body.

`test_work_parallel_owner_offline.test_two_concurrent_roll_forwards_reserve_exactly_one_lease` entered and left `patch.object(m, "ledger")` in two threads at once. One thread could restore the other's mock, so `m.ledger` stayed a MagicMock for the rest of the process, and a later `test_work_mcp_tools` capacity test saw `total_limit` None. The patch is now entered once around both threads. This was a test-isolation defect, not a product one.

# QA

| Check | Result |
| --- | --- |
| Running router is the code read here | ✅ PID 59132 runs `ciel-runtime-4448e09…` (0.2.51-hotfix.fbe7da3); its `host_salvage` block is identical to this worktree's |
| Stored digest matches recomputation | ✅ body with blockers `native agent absent` → `36cd86e8d9d4…` = 44eea019 receipt |
| Refusal reproduced on real handler | ✅ `evidence/repro-before-fix.txt` |
| Refusal text in a live log | ❌ not recorded anywhere (mod swallows it; router logs no event names) |
| Same repro after the fix | ✅ `evidence/repro-after-fix.txt`: the second lease is salvaged with its own receipt for both reasons |
| Regression test | ✅ `test_work_parallel_mcp.test_host_salvage_and_main_takeover_with_identical_bodies_across_leases`: two leases salvaged for the same reason get different digests, replay is idempotent, `unreported` releases the slot; two `main_takeover`s for the same reason get different digests |
| Mixed build (beta `57dbfb3` reads the file) | ✅ `test_work_parallel_rework_worktree` 113 tests pass |
| Full CI groups, Windows, `scripts/run_test_group.py` (inherited `CIEL_RUNTIME_*` dropped) | ✅ unit 1/3 1,987 OK · 2/3 1,996 OK · 3/3 2,118 OK · channel 649 OK · runtime 483 OK · router 1,804 with 1 failure: `test_router_io_performance…test_scan_caches_unchanged_queue_and_sees_new_appends` (50 ms file-quiet cache timing, run while 4 suites ran in parallel; 5/5 pass alone; file not touched here) |
| `claude plugin test` ciel-work / ciel-work-gate | ✅ all pass |

Note: in `repro-after-fix.txt` the second lease still shows `running True` because the scratch repro does not call `unreported`; the regression test does, and the slot is released.
