---
type: goal
title: Gate checker cleanup goal
description: The gate checker spec as the user stated it, and what has to be removed so only that checker remains.
timestamp: 2026-12-09
tags: [work, gate-check, cleanup]
---

# Spec (user)

- 2026-12-06 04:26: the gate checker triggers after the main turn ends, with no activity for 10 minutes and no running fork session; it tells main, investigates waiting and blocked items, and tells main to run the runtime compact when there is nothing to do. The turn-end side and the investigator are merged into it. Every waiting and blocked item is checked.
- 2026-12-08 23:48: "할일이 없고, 메인이 턴 종료한 상태에서 포크가 동작하는 게 없으면, 게이트 체커가 돌면서 게이트가 차단된 아이템이 있는지 메인에게 물어봐서 조사해서 메인한테 보고한다. 이거 하나면 된다."
- 2026-12-07: the checker counts real (native) forks.
- 2026-12-08 01:00: no work items means no reason to run.
- 2026-12-04: its own setting flag, separate from side intake; an external run with a prompt works regardless of that flag; a running checker is never duplicated.
- 2026-12-05: it uses the side actor model.
- 2026-12-09: after a round, if no fork is working and nothing was released, it runs again after another interval.

# Decisions (user, 2026-12-09)

- The 30-minute aged-wait trigger is removed.
- The periodic approval re-check (approval workflow §4.4.1) is deleted: it re-reads what the Walkie approval SSE already delivers.
- The workflow delegation feature (§6.1: proposal/review forks, auto-delegation settings, `workflow_delegate`, the review fork's decision path and its prompts) is deleted entirely.
- Kept, not part of that feature: `work_workflow_main_delegates` (user 2026-11-19, "main plans and reviews, Work forks execute"). My 12-09 question listed it with the delegation settings and called it uncalled code; it is a live write gate (`register.js` main edit refusal, `work_mcp_tools` status) that does not depend on the delegation forks, so deleting it would cut a stated requirement.

# Remove (user order, 2026-12-09)

- The host round.
- The 60-second tick's approval re-check and delegation forks.
- The legacy automatic gate rounds.
- The turn investigator (`turn_investigation`) residue: its lane, `work_turn_investigation.py` and every reference.

# Done when

- Only the one checker above exists in code, settings, prompts and every surface; no dormant branch or retired-name handling is left.
- The trigger comes from the turn-end hook, not a polling timer.
- Tests, the plugin suites, a real CLI load and an isolated real-launcher run show the behavior; theta is published and installed.
