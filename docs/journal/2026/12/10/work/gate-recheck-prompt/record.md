---
type: work-record
title: The gate report asks main to recheck when the checker found nothing
description: New managed prompt gate_idle_recheck is appended to every gate checker report; main re-checks the items itself before treating the board as idle; editable from the web console, REST, ctl and the menu
tags: [work, gate-checker, prompts, betty]
timestamp: 2026-12-10T23:40:00Z
---

# Goal

User order, 2026-12-10: "게이트 체커가 베티에서 제대로 조사를 못해서 주는경우가 많음으로
게이트체커가 종료할때 '게이트체커가 발견한게 없으면 다시한번 메인세션이 확인' 하라는
프롬프트가 추가되어야할거같아. 그리고 웹백엔드에서 수정할수있어야함".

# Change

- New managed prompt `gate_idle_recheck` in `work_workflow_prompts.DEFAULTS`
  (Korean, like the other gate texts). If the checker reported nothing to act
  on or release, main does not take that at face value: it re-reads each
  item's latest original source itself, starting with items reported as
  "미조회", "확인 불가", "접근 실패" or with thin evidence; releases met waits and
  runs runnable work through the normal procedures; and reports the blocker
  inventory and asks for compact only when its own recheck also finds nothing.
  It grants no execution approval.
- `side_intake_mcp`: the gate checker report notice main receives at the end
  of a round is now `gate_idle_report` + `gate_idle_recheck` + round id/total +
  the actor's reply. Both texts are read when the notice is built, so an edit
  applies from the next report without a restart.
- Editing: the registry already exposes every prompt on the web console
  Workflow tab (Apply / Reset to default, fingerprint conflict check), REST
  `/ca/work/api/v1/workflow/prompts` + `commands/workflow-prompt-set|reset`,
  `ciel-runtimectl work prompt-set|prompt-reset`, and the settings menu.

# QA

- `tests/test_work_gate_unified_mcp.py`: a real round (seed → instructions →
  round → report → finish → side claim → `work_side_resolve`) produces a notice
  with `gate_idle_report` followed by `gate_idle_recheck`; an edit stored
  through the REST operator command appears in the next report instead of the
  default.
- Related suites on Windows and Linux: 257 tests OK (gate cycle/check, side
  intake, prompts, workflow surfaces, ctl parity, web UI).
- Web console on a real router, isolated profile
  ([driver](evidence/gate-recheck-web-e2e.py), [facts](evidence/facts.json),
  `ok: true`): the Workflow tab lists `gate_idle_recheck` as default; typing a
  new text and Apply made REST report `using_default: false` with that text;
  Reset to default + the console's Confirm restored the default
  ([default](evidence/web-01-default-page.png),
  [edited](evidence/web-02-edited-page.png),
  [reset](evidence/web-03-reset-page.png)).

# Limits

The prompt is advice to main's model; whether main's recheck finds what the
checker missed depends on its tools and access, as for the checker itself.
