---
type: Diagnostic
title: Prody gate checker idle and Grant missing review tool
description: Read-only check of two sandbox reports on 2026-12-09 — Prody's gate checker never ran on its own, and Grant's main could not see work_parallel_item_review until /mcp reconnect.
tags: [gate-checker, work-parallel, mcp-tools, agy, prody, grant]
timestamp: 2026-12-09T05:40:00Z
---

# Goal

Answer two user reports without changing either sandbox:

1. Prody (`100.64.0.12`, u41, router 9592): the gate checker did not run after main's turn ended; the user triggered it by hand.
2. Grant (this host SAMA, `aapw-a20u22`, router 8872, workspace `e:\aap\u22\home\ganti-ai`): main reported `work_parallel_item_review` missing from its tool list, before and after a restart.

Both run `0.2.51-theta.20261209-035615.b36c11e` (Prody: npm-global and launcher; Grant: router `/health`).

# Prody — confirmed

- `GET /ca/work/api/v1/settings` on 9592: `work_gate_check_enabled: true`, `work_gate_check_minutes: 0`, `work_side_intake_enabled: false`.
- Interval 0 means no automatic round; only the operator "run now" paths start one.
- History: `../../../../11/20/operations/live-monitoring/log.md` (2026-11-26 01:07Z) set 10 → 0 on all five hosts by user order; on 12-01 only Andy went back to 10 (`../../../../12/01/features/turn-end-investigator/log.md`).
- Prody transcript 04:20Z–05:21Z: no gate instruction request and no gate report; the user's prompt at 05:11:57Z was the manual trigger.
- Not read: Prody's workspace folder (Access denied even as SYSTEM), so the gate round store was not inspected directly.

# Grant — confirmed

- Router 8872 `tools/list` now returns 60 tools; `work_parallel_item_review` is index 38 (all 7 `work_parallel_*`/`work_discovery_pickup` present).
- Router TUI buffer (starts at the 05:25:10Z router restart):
  - 05:25:51Z main: "재시작 후에도 … `mcp_ciel_runtime_router_work_parallel_item_review`가 여전히 누락 … 5개만 노출됨", and that the schema file exists at `C:/ProgramData/CielAiRouterGateway/data/agy-homes/de705304191f0006/.gemini/antigravity-cli/mcp/ide-tools/mcp_ciel_runtime_router_work_parallel_item_review.json`.
  - The five it saw are the first five of the router's `TOOL_NAMES` order (status, configure, run, event, report).
  - 05:26:20Z call to `work_parallel_item_review` → error result (220 chars; text not captured by the TUI buffer). The user interrupted.
  - 05:27:25Z user ran `/mcp` → "Reconnected to ciel-runtime-router."
  - 05:27:56Z `work_parallel_item_review` → success; n248 approved (`finalization_version: 2242`).
- Tool call ids are `agy_call_*`: the model behind `_walkie_p1` is the CielAiRouter gateway's Antigravity CLI (agy) bridge, not the router.
- Grant settings: `work_gate_check_enabled: true`, `work_gate_check_minutes: 10`, side intake off.

# Grant — not established

- Which layer dropped the tool. ciel-runtime's router has no tool-count cap; its only upstream filter (`tool_exposure_policy.py`) drops configured `blocked_tools`, and the 8872 router log that would record such a drop is ACL-denied to this account.
- The gateway's agy home and logs (`C:\ProgramData\CielAiRouterGateway\data`, `logs`, `package`) are ACL-denied to `sama\djlov` (not elevated).
- Gateway code read from the 12-07 snapshot `C:\Users\djlov\ciel-gateway-rs\pkg-8666\gateway.mjs` (whether it equals the running build is unverified): `fitTools` only trims descriptions and never drops a tool; when the client declares a new tool, `BridgeToolCatalog.updateTools` sends `tools_changed` and waits at most 5 s for agy to re-list, then proceeds. A stale agy tool list after a catalog change fits the observed symptom, but no log or file proves it.
- The 220-character error text of the 05:26:20Z call.

# Gate interval back to default (user order 05:39Z: "기본값 제대로 동작하게해")

Why it was 0: the stored value from the 2026-11-26 01:07Z user-ordered change (all five test hosts 10 → 0, recorded in Prody's audit as REST `settings_update` `work_gate_check_minutes`). The default only applies while nothing is stored; the redesigned gate checker (12-04, 12-09) kept reading that stored 0.

Changed with REST CAS `settings-update` (`value: "default"`, which removes the stored value) and read back, 05:5xZ:

| Host | Build | Before | After |
| --- | --- | --- | --- |
| Betty (.12, 9564) | beta 4a60c59 | 0 | 10 |
| KOBE (.14, 9779) | beta 4a60c59 | 0 | 10 |
| Prody (.12, 9592) | theta b36c11e | already 10 when read (no write by me) | 10 |
| Andy (local) | — | workspace config has no stored value → default | unchanged |
| Grant (local, 8872) | theta b36c11e | 10 | unchanged; router and CLI not running when re-checked |
| Celly (local) | — | 0 as of 12-01; router not running, workspace config ACL-denied | not changed |

Effect check:
- A read-only watch of Prody's transcript ran 05:44Z–~06:55Z: no gate instruction request or report.
- Prody had native Work forks running all through it ("Work forks confirmed by native agent list: 2/3" at 06:25, 06:32, 06:40Z, and a parked worker resumed at 06:32Z). The gate checker runs only with no native Work fork running, so no round was due. An automatic round on Prody has not been observed yet.

# Schema review (gateway session claim, 05:46Z)

Claim: Work tool schemas copy ~60 shared properties into every tool (`work_parallel_schemas.py`), bloating the agy catalog to its 20k budget, which hid `work_parallel_item_review`.

- Confirmed: `work_parallel_schemas.py:103` gives the full shared `props` (~60 keys) to six of the seven tools (all but `work_discovery_pickup`). On Grant's router those six are 22,763 of 77,167 bytes of `tools/list` (29.5 %).
- Not established as the cause of the missing tool:
  - The gateway session's own largest-first simulation under 20k kept `item_review`.
  - It measured the central gateway's agy home (`100.64.0.3`, `082fa60f35a99f09`); Grant's main named the local Windows gateway's home (`C:/ProgramData/CielAiRouterGateway/.../de705304191f0006`), and Grant's router routed to `127.0.0.1:20128`.
  - Grant saw exactly the first five tools in router order; both `item_review` and `work_discovery_pickup` were absent. A size-only cut does not explain that pattern.
  - After `/mcp` reconnect the same schemas worked.

Follow-up (user order 06:0xZ "일단 사용하지않는것들먼저 정리"): [per-tool schemas](../../work/parallel-tool-schemas/record.md).

# ciel-kimbob fork report errors (user report 06:5xZ)

Read-only, from `C:\Users\djlov\.claude\projects\H--ciel-kimbob\*\subagents\*.jsonl` (router 9466, theta `b36c11e`).
- 211 `work_parallel_report` calls. 154 were refused "completion artifact SHA256 required": the artifact was a path, "path sha256:…", or an extra `artifact_sha256` field.
- 22 were refused "worker may only report question, completion or handoff", for event `complete`.
- Neither the schema nor the fork prompt said that the artifact is a bare SHA-256 hex digest or which event values exist. Fixed in the same change (report contract and error text).

# Changes

Settings only (table above). No restart, file, queue or code change on any sandbox.

# QA

| Check | Result |
| --- | --- |
| Prody version | theta b36c11e (confirmed earlier this session) |
| Prody cause | `work_gate_check_minutes: 0` (confirmed) |
| Grant version | theta b36c11e (`/health`) |
| Grant router exposes the tool | yes (`tools/list`) |
| Grant root cause | open — needs elevated read of the gateway agy home/logs or the Grant transcript |
