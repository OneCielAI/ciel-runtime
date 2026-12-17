---
type: Implementation journal
title: Work reports and manual recovery
description: Remove Work-only action vetoes and let workers record handoffs in plain language.
timestamp: 2026-12-16
tags: [celly, work, handoff, recovery]
---

# Goal

Remove redundant Work logic gates and give people and agents usable manual recovery steps. Keep native permissions and exact identity/receipt integrity. A bookkeeping issue must not masquerade as an authorization failure or tell the caller to retry an unavailable tool.

# Reproduction

Celly MCP log `2026-12-17T04-12-22-717Z.jsonl`: `work_parallel_report` refused `handoff done` at 04:31:44.624Z, 04:32:31.421Z and 04:35:44.526Z. User's screenshot shows scalar strings in three handoff fields and a bare workspace path. The receipt validator expected arrays and a structured Git snapshot; `handoff` was misclassified as Side intake. No live credentials or raw report are included here.

# Changes

- Native file edits, other MCP tools, AskUserQuestion, SendMessage, Agent spawn/resume and worker turn stop no longer receive an extra Work veto. Native Claude permissions remain authoritative.
- Explicit native messages execute first; only positive delivery triggers best-effort Work slot bookkeeping. A stale board or failed bookkeeping does not rewrite a successful delivery into failure.
- `work_node_update(status=done)` forwards the complete update and adds advice instead of refusing it because review/cleanup tracking is pending.
- A bound parked worker can submit authenticated question/completion evidence without acquiring an execution slot. No concurrency limit is raised; reporting does not mark the board complete or bypass completion evidence verification.
- Scalar done/remaining/blockers are normalized into lists. A bare reported workspace path is retained as text, not manufactured into a verified Git snapshot.
- Handoff format failures no longer suggest enabling Side. Missing conversation identity no longer suggests repeating the same identity-less read. Recovery texts include terminal/manual recording paths instead of “임의로 켜지 마십시오”.

# QA

- Actual router HTTP `POST /ca/mcp` with fixture credentials and Side disabled: scalar handoff persisted, path retained, slot returned; board completion was not claimed. Local evidence `C:/Users/djlov/.claude/jobs/7e3fe3d7/tmp/work-handoff-http-evidence/result.json`.
- Final focused Windows reports/diagnostic/router suites: 84 tests passed. Earlier combined environment/report suite: 197 passed.
- Linux Python 3.11 and 3.10: each 270 tests and 202 subtests passed, including environment/passthrough and slot-free reports. Frozen snapshot logs are under local scratch `work-freedom-linux/`.
- Actual Claude Code 2.1.351 isolated print run with loopback stub: both modules loaded, tool.call settled, marker `WORK_GUIDANCE_NATIVE_OK` written. Evidence `C:/Users/djlov/AppData/Local/Temp/ciel-work-guide-qa-6f9rz922/`.
- Full Windows regression: 399 run, 35 skipped, one stale failure-log count assertion failed. Full Linux regression: 362 passed, 36 skipped, 86 subtests passed, the same single assertion failed. Native message veto removal intentionally leaves only decision_refused_stop; corrected the assertion to require that exact code. Both affected real-backend scenarios reran successfully on Windows and Linux.
- Final changed prompt/text/report/history suites: Windows 57 tests passed; Linux 51 tests and 45 subtests passed. Both idle checker prompts require measured usage strictly above 60%; <=60% or unknown does not compact.
- Final actual engine plugin tests: ciel-work 135 passed, companion 11 passed, zero failures. Architecture validation previously passed (261 tests, 42 skipped). Changed-file Ruff and diff whitespace checks passed.
- Workspace failure history now displays its UTC time and History label, rather than an undated red current-error mark. Render regression covers the user's three-event barcode row.

# Status

Core implementation and fixture HTTP/native Write smoke verified. Full regression and publication/install pending.
