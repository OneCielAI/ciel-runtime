---
type: Feature journal
title: Work SOW is a reference template, not a workflow
description: The SOW tool, waiver, reminder, QA-report and review writers from 1835ac2 are removed; agents are only told where the SOW template and folder are, and an item may carry a free-form SOW reference.
timestamp: 2026-12-19
tags: [work, sow, advisory, settings]
---

# Goal

The user corrected the 2026-12-18 SOW feature ([record](../../../18/features/sow/record.md)) on 2026-12-19:

> 지금 워크보드의 컨셉은 규칙의 강제가아니라 올바른방법에 대한 조언이야. 정확히기억하고 앞으로 워크보드 구혅에 개념을 적용해

> 니가 버그를 안만들면 정확하게 원칙을 강제할수도있겟지만. 넌 지금 지속적으로 버그를 만들고있어서 , 완벽해지기전까지는 니가 규칙을 강제해서는 절대 안돼

> 우리툴에서는 sow의 형식을 강제하는게아니고.. 제안만 해주는거지. 참조 템플릿처럼

> 에이전트들에거넨 설정되어있는 템플릿파일의 경로를 주면서 참고해서 사용하라고만하면돼.

Done means: the runtime keeps a SOW folder and a template file as settings, tells main and forks where they are, and stores an optional SOW reference on an item. Nothing reads a SOW to allow, refuse, hold, mark or write anything else.

# Change

| Removed (1835ac2) | Now |
| --- | --- |
| `work_sow` tool (create/attach/waive/clear/status) | Removed from the tool list and `WORK_TOOL_NAMES` |
| `sow_waiver`, `sow.expected`, `sow.waiver` | `sow` is free text (`work_sow_field.text`); a stored `{path,…}` from the 12-18 build reads as its `path` |
| `work_sow_reminder` setting and the reminder appended to plan/add/execute replies | Removed; a new goal saved without `sow` gets one hint naming the template path (`_sow_hint`) |
| Fork QA → `qa-report.md`, main decision → `review.md` writers in `_worker_event` / `_main_review` | Removed; reports and reviews never touch SOW files |
| Mandatory "run every QA" wording in assignment/review texts | Registry texts point to the template "as a reference" |
| — | New setting `work_sow_template` (default `<SOW folder>/sow-template.md`; written once from the managed prompt `sow_template` when missing, best effort) |

Settings reach every surface through `work_live_settings` (menu, `/work-mode settings`, web Settings, REST `settings-update`, MCP, `ciel-runtimectl work set`). `docs/CLI-Reference.md` is updated.

# QA

| Check | Result |
| --- | --- |
| `test_work_sow.py` (no `work_sow` tool, no reminder setting, free-form `sow` stored/inherited/cleared, template written once, guidance in status JSON) | ✅ 9/9 |
| Architecture contracts (import graph acyclic, module budgets) | ✅ 261 run, 42 skipped |
| Work MCP / HTTP / settings / plan tree suites | ✅ (see the n427 record's full-group run) |
| `claude plugin test` ciel-work / ciel-work-gate | ✅ all pass |

Found during QA: Work status reads write the default template into the launch folder. Test runs started inside a Ciel session inherited `CIEL_RUNTIME_LAUNCH_CWD` and wrote `SOW/sow-template.md` into the live checkout. `scripts/run_test_group.py` now drops inherited `CIEL_RUNTIME_*` values and points the launch folder at a temporary workspace. The stray file (untracked, 960 bytes, created 16:04 by a test run) was removed from the main checkout.
