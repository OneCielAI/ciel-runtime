---
type: Repair journal
title: Work order changes without user_requested are warned about, not refused
description: work_select, work_reorder, work_focus and work_urgent refused a change made without user_requested=true; they now apply it and return a warning.
timestamp: 2026-12-19
tags: [work, gate, select, reorder, focus, urgent, warning]
---

# Goal

The user wrote on 2026-12-19, with Image #111 from Betty on the Prody host:

> prody 세션에서 여전히 니가 만든 차단게이트 상황이 여전히 존재하는거같은데 확인해서 맞으면 개선해. 니가 만든 시엘 워크는 논리적으로 뭘 막으면안돼.. 경고정도는 해줘도..

Done means: a Work order change made without `user_requested=true` is applied, and the caller gets a warning instead of an error.

# Evidence

In the image, `work_select(root_id="n2522", user_requested=false)` returned an error:

> Error: changing the active goal requires an explicit user request (user_requested=true): without it only the goal holding the first runnable step can be selected, and the active goal n1919 still has a runnable step (n2689) …

The board did not change.

The same refusal family is in `work_plan_tree.py`, from `dc9914c` (2026-10-26):

| Function | Refusal text |
| --- | --- |
| `select_root` | "changing the active goal requires an explicit user request" |
| `reorder_root` (also used by `reorder_node`) | "moving the active goal requires …" |
| `set_focus` | "changing focus requires …" |
| `add_urgent` | "urgent mode requires …" |

The MCP schemas of `work_focus` and `work_urgent` also listed `user_requested` as required.

# Change

- **Tree.** Each of these functions takes `warnings=`. Without `user_requested`, the change is applied and one entry `{change, facts}` is appended. `facts` keeps the board facts that the old refusal named: the first runnable step, waits, blocked steps and the version.
- **MCP.** `work_select`, `work_reorder`, `work_focus` and `work_urgent` append "Warning (not a block): … was applied without an explicit user request (user_requested=true). … If the user did not ask for this, tell them and restore the previous order." The text comes from the managed registry key `work_unrequested_change`. Each transaction attempt starts with an empty list.
- **REST.** v1 `active-select`, `focus` and `urgent`, and the legacy `/ca/work/nodes/reorder`, return `warnings`.
- **Schemas.** `work_focus` and `work_urgent` no longer require `user_requested`. The descriptions now say "applied with a warning".
- **Kept.** Other refusals stay as they were: invalid ids, positions or specs, version conflicts, and "focus cannot release an unfinished urgent goal's hold".

# QA

| QA | Method | Result |
| --- | --- | --- |
| Tree: an unrequested switch, move, focus or urgent is applied and warned about, and the facts are kept | `tests/test_work_plan_tree.py` (8 tests converted), `tests/test_work_focus.py` | 65/65 and 9/9 on Windows |
| MCP: the response carries the warning; a requested change has none; version conflicts and invalid input are still refused | `tests/test_work_mcp_tools.py` | 38/38 |
| Affected files on Linux | 18 files: plan tree, MCP tools, focus, HTTP controller, write-gate harness, plan store, wait checks, queue dispatch order, web UI, architecture contracts, texts, command origin, ctl parity, operator receipts and key space, receipt eviction, sow, live settings | 18/18 rc=0 |
