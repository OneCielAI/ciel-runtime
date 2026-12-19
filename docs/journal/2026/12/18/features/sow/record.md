---
type: Feature journal
title: Work SOW (Statement of Work) — guidance only, never a gate
description: Main writes a SOW per Work item into a configurable SOW folder; forks run every QA in it and reviews are made against it; a missing SOW only reminds and never holds dispatch, reports or reviews.
timestamp: 2026-12-18
tags: [work, sow, review, qa, settings, guidance]
---

# Goal

The user asked on 2026-12-18:

> 목표 설정외에. SOW를 작성해서 넘기도록 하고 SOW는 별도의 폴더로 저장하도록. SOW 모음폴더는 별도로 지정할수있고..(설정), 만약 없으면 기본 워크스페이스 루트 SOW \ {id} 설명 폴더를 생성하고 SOW에는 오버뷰, 목표, 구현 구체화 (실제로 메인이 리뷰아래에 구체적으로 어떤파일까지 수정한다는 계획), QA 검증 방법 (포크는 검증방법에 따라서 모두 검수를 해야함), 등을 구체적으로 명기한 md/okf 파일을 작성해서 넘겨주도록하고.. 나중에 리뷰때도 이 SOW 파일에 의해서 리뷰하도록한다.. 기존에 SOW가 없는 아이템의 경우엔 강제하지않고 넘어간다. 간단한 업무의 경우에는 SOW가 넘어가는 허용옵션도주고 이거에 대한 힌트를 제공할수있어야한다.

The format was researched and presented first. The user approved it with "이렇게 구현". During implementation the user added a constraint: "명심할것 sow가 지금은 강제사항이나 논리게이트가 되어서는 안돼" and "차단게이트가되어서는 안댐".

Done means all of the following:

1. Main can create, attach, waive, clear and read a SOW per item.
2. The SOW folder is a setting. When it is empty, `<workspace root>/SOW` is used, and each item gets a `<id> <title>` folder.
3. The template states overview, goals, implementation detail (the files to change) and QA methods.
4. Forks receive the SOW path, run every QA in it and report each QA's result.
5. Reviews use the SOW. Fork reports go to `qa-report.md` and main decisions go to `review.md`.
6. Items made before this feature are left alone.
7. Simple work can be waived, and the waiver criteria are given as a hint.
8. Nothing is blocked by a missing SOW.

# Design

| Part | Where |
| --- | --- |
| SOW state on a node (`sow: {path, waiver, expected}`), inheritance from the nearest ancestor, folder and template writing, the QA report and review appenders, and the `work_sow` tool | `ciel_runtime_support/work_sow.py` (new) |
| Marking a new item `expected`, the same in MCP, REST v1, legacy `/ca/work/nodes/add`, web Add and ctl | `work_sow.mark_from_args`, called from `work_mcp_tools`, `work_application._apply` and `work_http_controller` |
| The reminder after `work_plan_set`, `work_node_add` and `work_execute`, worded "SOW 알림(배정은 막지 않음)" | registry key `sow_reminder` |
| The template (OKF `type: sow`) | registry key `sow_template` |
| Tool text and the waiver hint | registry keys `sow_tool_description` and `sow_created_next` |
| Main guidance | `mod_instructions` (one clause in the item-spec line) and `mod_review_checks` (3) |
| Fork rules: read the SOW, stay within section 4, run every QA in section 5, report `detail.qa_results` | `mod_fork_rules` |
| SOW in the assignment, rework and manual dispatch | `work_parallel_projection._item_sow`, the `work_parallel_mcp` P0 assignment, and `register.js` (`sow:r.item_sow`, `item_sow: meta.sow` / `review.sow`) |
| Settings `work_sow_dir` and `work_sow_reminder` | `work_live_settings` (one path for the menu, `/work-mode settings`, web Settings, REST `settings-update`, the MCP tool and ctl), plus `recent_menu_text` and `work_settings_menu` |
| Docs | `docs/CLI-Reference.md` § Work SOW |

How "no gate" is met:

- The reminder is text appended to a successful response.
- `qa-report.md` and `review.md` writes are best effort: an exception is swallowed and the report or review result is returned unchanged.
- No dispatch, report or review path reads SOW state to decide anything.

# QA

| QA | Method | Result |
| --- | --- | --- |
| Unit tests: reminder without a block, create/inherit/idempotence, waive/attach/clear/status, legacy items get no reminder, reminder off, `sow`/`sow_waiver` at creation, assignment `item_sow`, qa-report/review writing, settings, REST marking equal to MCP, Windows-safe names | `tests/test_work_sow.py` on Windows and Linux | 10/10 pass on both |
| REST and MCP give equal boards | `test_work_http_controller.test_v1_commands_match_mcp_tree_results` | Failed until REST v1, legacy add and the P0 create marked through `work_sow.mark_from_args`; it now passes |
| Affected test files | Linux `ciel-runtime-test-py311`: 76 files importing the changed modules, then 24 files touching registry texts (run again after the text change) | 76/76 rc=0 and 24/24 rc=0. `test_work_mod_real_backend` ran 121 tests in 1152 s, OK (4 skipped) |
| ciel-work mod suite | `claude plugin test ciel-work` | The first run had 1 failure: "immediate command, router tree, bounded prompt context". The context was measured at 4142 chars against a bound of < 4000. I folded the SOW clause into the item-spec line, removed the duplicated "준비되면 work_execute를 호출합니다" and moved the review rule into `mod_review_checks`, leaving `mod_instructions` at 3632 chars. The suite now passes 136/136, and ciel-work-gate passes 11/11 |
| Real load | `run_load_gate.ps1` against real claude.exe | No refusal lines. ciel-work hooks observed: agent.offer, session.append, prompt.submit, turn.start. register.js sha256 is `c0350c17…` |
| ctl surface | `ciel-runtimectl work set/get/list` with an isolated `CIEL_RUNTIME_CONFIG_DIR` | `work_sow_dir = D:/tmp/sow-e2e [next_sow]` and `work_sow_reminder` off. Both appear in `list --json` with labels and descriptions |
| Package smoke | `.local/tmp/agentid-probe/installed_smoke_sow.py <dir> <version> <register sha>` | Worktree: ok. The reminder appears, `work_execute` still executes, `sow.md` has the OKF type and sections 1/4/5, `index.md` and `log.md` exist, n3 inherits `attached`, n4 is `waived`, and the REST `node_add` result is marked `expected` |

# Deploy

- **`1835ac2` (feature):** publish run 50443477585 failed `unit 3/3` on `test_architecture_contracts.test_support_module_import_graph_is_acyclic`. The cycle was `work_plan_tree → work_sow → work_plan_tree`, and it counts lazy imports as edges.
- **`9064514` (fix):** `normalize` and the field bounds moved to the leaf module `work_sow_field`. Linux passed 6/6 files, including the architecture contracts. Publish run 50444808314 published theta `0.2.51-theta.20261219-050124.9064514` (gitHead `9064514`).
- **Local install** (`hotfix-local-install.py`, `0.2.51-hotfix.9064514`):
  - Targets: home, npm global, G: and Grant (installed elevated).
  - The SOW smoke returned ok on all 4.
  - At home, the installer kept three local overlays outside git: `work_parallel.py`, `work_parallel_mcp.py` and `work_parallel_stranded.py`. They contain `settled_elsewhere` and related code. They were left as they were.
- **Router restarts:**
  - 9465 (omini-router): pid 136076
  - 9466 (kimbob): pid 126020
  - 9467 (barcode): pid 47208
  - 9468 (test1): pid 129092
  - 8872 (Grant): killed by pid, and the launcher respawned it as pid 138532. It had been on `13fecb8` until this deploy.
  - 9524 (this session): restarted after the turn.
- **Live check:** Test1 router `GET /ca/work/api/v1/settings` returns `work_sow_dir` as `''` (effective `E:\test1\SOW`) and `work_sow_reminder` as `true`.

# Log

- 2026-12-19: deployed `9064514`; fixed the import cycle that CI found.
- 2026-12-18: implementation, tests and the prompt-budget fix.
