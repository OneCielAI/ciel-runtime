---
type: work-record
title: Unranked goals run as P3; forks wait a per-priority start delay
description: Default priority P3 for goals without one, and a configurable start delay per priority for every dispatched fork
tags: [work, parallel, priority, dispatch, kimbob]
timestamp: 2026-12-10T20:00:00Z
---

# Goal

User orders, 2026-12-10:

1. A goal that arrives without a priority runs as P3 ("우선순위없이 들어오는것은 p3 로 기본으로 잡아").
2. A fork that is dispatched and activated does not start at once: it waits a
   delay per priority, then starts. Defaults P0 0 s (immediate), P1 1 min,
   P2 3 min, P3 5 min, P4 7 min, P5 9 min; changeable in the settings and over
   the web backend.

# Evidence before the change

- kimbob's board had one goal (n39) with priority `''` and 24 items without
  one; the diagnosis read `P5 1/1 full`, 7 candidates.
- `work_plan_tree.py:895`, `work_parallel_mcp.py:1330` and
  `work_parallel_diagnosis.py:105` mapped an unranked goal to P5. The rule came
  with 4eebfdc (2026-11-09) with no user decision recorded; the P1–P5 limits
  themselves (ac88bfd) are recorded as the user's.

# Change

- `work_plan_tree.DEFAULT_PRIORITY = "P3"` and `effective_priority()`; used by
  reservation, the runnable rows, the diagnosis, queue ranking and the
  insertion of a new unranked goal (it queues at P3, ahead of P4/P5).
- `work_fork_start_delay`: settings `work_parallel_start_delay_p0..p5`
  (0–3600 s, `default` restores), stored as `work_parallel_start_delays` in the
  workspace config; on the settings menu, web Settings (REST
  `settings-update`), `ciel-runtimectl work set`, and the `work_live_settings`
  tool.
- The router adds `start_delay_seconds` (effective priority; P0 for a P0
  launch) to every reservation it returns (reserve, reserve_next, P0 shape,
  rework_dispatch).
- ciel-work: after the reservation, a positive delay keeps the request pending
  (slot held, so neither the lost-reserve sweep nor another rework pass takes
  it), returns `dispatch: scheduled`, and starts the native fork when the delay
  ends. At that moment a lease that was released, bound or not reserved starts
  nothing; a paused or disabled policy releases a first-run reservation. The
  pump keeps filling other slots meanwhile. `/work-mode parallel` lists
  `WAITING START DELAY` rows with the start time.

# QA

- Unit: `test_work_fork_start_delay.py` (5), `test_work_plan_tree` (P3
  dispatch, P3 queue placement), `test_work_parallel_mcp`
  (`test_reservation_names_its_priority_start_delay`), mod harness
  (`test_dispatched_fork_waits_its_priority_start_delay`, paused release,
  released-meanwhile).
- Every surface, isolated config ([driver](evidence/start-delay-surfaces.py),
  [facts](evidence/surfaces/facts.json)), 8/8: REST defaults, REST update and
  range refusal, ctl set/get, menu row/presets/save, MCP tool, a real router
  reservation of an unranked goal (P3, 120 s), and the web console Settings tab
  showing 120 and saving 240 ([before](evidence/surfaces/web-desktop-01-settings.png),
  [after](evidence/surfaces/web-desktop-02-saved.png)).
- Real launcher (router + Claude Code + ciel-work, stub upstream;
  [driver](evidence/start-delay-cli-e2e.py), [result](evidence/cli/result.json)):
  P3 delay set to 20 s over REST; the pump reserved the unranked goal's task as
  P3; 8.4 s later it was still `reserved`, unbound, no fork request; the fork's
  first model request came 21.1 s after the reservation and the lease bound
  (`running`). `/work-mode parallel` showed `WAITING START DELAY (1) … P3 ·
  starts at 19:38:38Z (in 15s)` ([screen](evidence/cli/screen-02-waiting.txt)).
  The live `~/.claude` files were unchanged.
- Test runs: see [log](log.md).
