---
type: work-record
title: One setting caps P1–P5 forks together
description: New Work setting work_parallel_total_limit (default 2) caps the forks a session runs at once across P1–P5; P0 stays unlimited; where fewer slots are free than items wait, higher priority starts first
tags: [work, parallel, priority, settings]
timestamp: 2026-12-11T10:00:00Z
---

# Goal

User order, 2026-12-11: "p0는 무조건 포크가 새로 실행이 될수있음 제한이 없음 하지만
p1-p5의 우선순위의 전체 개수를 한번에 통제하는 환경설정이있어야함.. 1 기본값은 2",
then "가능하면 높은 우선순위가 큐에서 먼저 실행이되어야함".

# Change

- `work_parallel_total.py` (new): the setting `work_parallel_total_limit`
  (workspace config.json, default 2, 1–80) and the refusal text
  "total P1-P5 fork capacity reached (n/m)".
- Where it lives: the workspace config, like the start delays, not the ledger
  policy. Routers of an earlier build check the policy's field set exactly
  (`validate_policy`), so a new policy field would make them refuse the ledger
  until they restart.
- Admission: the router builds its ledger store with the setting
  (`work_parallel_mcp.ledger(config)`), and every P1–P5 admission checks the
  session's P1–P5 forks together after the priority's own limit:
  reserve, rework, recovery, parked-worker reacquire, restart revival,
  stranded recovery, and the rework/wait-lane slot holds. P0 launches bypass
  it, and P0 leases are not counted (the same exclusion the per-priority
  limits use).
- Order: the scheduler already offers candidates focused first, then P1 → P5,
  then queue order (`work_plan_tree.runnable_leaves`); one free slot of the
  total goes to the first admissible one, so a P1 queued after a P5 starts
  first.
- Visible: the status projection (`total_limit`, `device.capacity`), the
  dispatch diagnosis ("P1-P5 total a/m · …", rows "P1-P5 total in use"), the
  ciel-work pane and `/work-mode parallel`, the web console's session
  capacity section, `ciel-runtimectl work status`.
- Settable from: settings menu (Work), web Settings tab (REST settings-update),
  `ciel-runtimectl work set work_parallel_total_limit N`, MCP
  work_live_settings; applies to the next dispatch. The P1–P5 limit help texts
  now say the limits are per session and stay within the total.

# QA

- Unit (`tests/test_work_parallel_total.py`, 8): default 2 and bounds; the
  refusal text; P1+P3 fill 2 and a P2 with its own slots free is refused;
  another session has its own total; no total without the router's setting;
  one free slot goes to a P1 queued after a P5; P0 leases are not counted;
  rework admission, wait-lane holds and the diagnosis name the total.
- Existing tests whose ledger stubs took no argument now accept the config
  (`ledger(config)`); no assertion changed.
- Real launcher (`evidence/total-limit-cli-e2e.py`, isolated config, stub
  model; forks held running). Four goals queued P5 (active), P3, P1, P0;
  start delays 0:
  - run 3 (`evidence/e2e-run3`, ok true, all 8 checks): P1 n6 and P3 n4
    reserved first (t 20 s), the P5 n2 queued first waited; with the total full
    the P0 n8 was reserved at t 21 s; the diagnosis read "P1-P5 total 2/2 · …
    P5 0/1 full"; `ciel-runtimectl work set work_parallel_total_limit 3`
    (rc 0) and the P5 started 31 s later; `/work-mode parallel` printed
    "P5 0/1 · runnable 1 · full · P1-P5 total in use".
  - run 1 (`e2e-run1`, ok true) found two display defects, fixed before run 3:
    the web total line wrapped word by word, and the lane header read
    "device 4/3" (P0 counted against the P1–P5 cap; the P0 fork was also
    counted as P1 in the per-priority rows, as before this change).
  - run 2 (`e2e-run2`, ok false): its P0 check read a later snapshot after the
    P0 fork's turn had ended; the P0 reservation beside the full total is in
    its events (t 22.5 s). The check now uses that reservation.
  - Web console (run 3): `web-01-session-capacity.png` ("Active slots 4 (P0 1 ·
    P1–P5 3 / 3)", per-priority "free 0 (P1–P5 total full)"),
    `web-02-settings-row.png` (the setting row), `web-03-priority-lanes.png`
    ("P1–P5 3/3 slots · P0 unlimited").
  - The live `~/.claude.json` holds no scratch path of these runs.

# Release

- `3bbe3c2` (with the decided-review change) pushed to theta; publish run
  48757719044 succeeded (every test job and publish).
- `0.2.51-theta.20261211-100720.3bbe3c2` installed hash-verified to local
  home, npm global, Celly, Prody and Betty: 670 files checked, 17 changed
  each, smoke 22/22 each (`total_limit_setting`, `review_decided_cache`
  included), no restart (`evidence/release/`). Betty's own patched
  `register.js` was replaced by this release, which carries the same fix.
- Running sessions load it on their next restart.
