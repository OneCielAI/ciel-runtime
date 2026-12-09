---
type: Goal
title: Work parallel tools declare only their own arguments
description: User order 2026-12-09 06:0xZ — remove the unused arguments from the Work parallel tool schemas first; merging similar tools is a later step.
tags: [work, work-parallel, mcp-tools, schema]
timestamp: 2026-12-09T06:10:00Z
---

# Request

"스키마를 줄이거나 함수들이 유사하면 하나로 합쳐도돼지않아? 파라미터를 추가해서?. 일단 사용하지않는것들먼저 정리"

First step only: remove what a model call never uses. Merging tools is not part of this step.

# Starting point

- `ciel_runtime_support/work_parallel_schemas.py` gave six tools (`work_parallel_status`, `_configure`, `_run`, `_event`, `_report`, `_item_review`) one shared `props` dict of about 60 arguments.
- Measured on Grant's router (8872) `tools/list`: those six were 22,763 of 77,167 bytes (29.5 %).
- Most of the shared arguments are the ciel-work host's own call fields (`projection`, `host_id`, `recovery_*`, `rows`, `names`, `ids`, `attempt_*`, ...). The host sends them through `$.mcp.call`, like `_host` and `session_id`, which were never in any schema.

# Done when

- Each tool lists only the arguments a model call of that tool uses (main or a Work fork), checked against the router handlers, the ciel-work interception and the managed texts.
- Host calls still work with arguments outside the schema, shown on the real CLI.
- Focused tests on Windows and Linux, the CI ruff version, and the npm test groups on Linux pass.
- A real launcher + claude.exe + both mods + router run shows: the model request carries the per-tool schemas, a fork is dispatched and reports, main reviews with `work_parallel_item_review`, main calls `work_parallel_event`, and no Work call is dropped. Screenshot of the result.
- theta published and installed; installed smoke passes.
