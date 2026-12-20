---
type: Feature journal
title: Ciel Work and SOW operating skill
description: Verify the bundled Work operating skill and SOW guidance without adding runtime blocking gates.
timestamp: 2026-12-19
tags: [work, sow, skill]
---

# Goal

Bundle a practical Ciel Work operating guide for agents. The skill tells agents to write and attach the SOW while creating a board, using the configured template as a reference. Missing or unreadable SOW is not a runtime gate; plan creation, execution, dispatch, reporting and review retain their existing behavior.

# Change

- `ciel_runtime_support/claude_mods/ciel-work/skills/work-operations/SKILL.md`: Expanded `ciel-work:work-operations` into an end-to-end operating guide covering board setup (`work_status`, `work_plan_set`, `work_node_add`, `work_execute`, `work_focus`), SOW drafting and attachment (`work_sow_dir`, `work_sow_template`, `work_node_update(id, sow, expected_version)`, ancestor inheritance, explicit non-gate rule), fork execution and SOW QA reporting (`detail.verification`, `SendMessage(to="main")` fallback), main review (`expected_finalization_version`), and a concise tool map.
- `ciel_runtime_support/work_texts.py`: Aligned `sow_guidance` with the skill so agents always draft and attach a SOW when creating a goal (short for small items, template as reference only), while keeping the explicit non-blocking statement (`SOW가 없어도 배정·보고·검수는 막히지 않습니다`).
- `docs/CLI-Reference.md`: Documented the bundled `ciel-work:work-operations` skill and reiterated that SOW guidance is not a runtime gate.
- `tests/test_work_texts.py` & `tests/test_work_sow.py`: Added regression tests verifying the skill guidance and confirming that missing SOW / missing template files never block plan execution or step completion.

# QA

| Check | Result |
| --- | --- |
| `scripts/run_test_group.py unit --only test_work_texts.py --only test_work_sow.py` (Windows) | ✅ 24/24 pass (0.935s) |
| `scripts/run_test_group.py unit --only test_work_texts.py --only test_work_sow.py` (Linux `python:3.11-slim`) | ✅ 24/24 pass (0.485s) |
| `scripts/run_test_group.py unit --only test_architecture_contracts.py --only test_architecture_budget.py` | ✅ 263 run, 42 skipped, OK |
| `claude plugin validate` & `claude plugin test` (`ciel-work`) | ✅ 139/139 pass (5 files) |
| Real `claude.exe` skill listing gate (`evidence/skill-listing.jsonl`) | ✅ `ciel-work:work-operations` and updated description advertised in `/v1/messages` |
| Real `claude.exe` `/ciel-work:work-operations` invocation gate (`evidence/skill-invocation.jsonl`) | ✅ Full skill body (SOW practice + non-gate rule) delivered in `/v1/messages` |
