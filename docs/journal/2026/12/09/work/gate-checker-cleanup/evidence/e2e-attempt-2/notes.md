---
type: evidence
title: Gate checker E2E attempt 2
description: Second real-launcher run. It showed no gate state before the first turn end and an idle observation after it; the driver's stub then missed the typed prompt.
timestamp: 2026-12-09
tags: [work, gate-check, e2e]
---

# What happened

- Seed: n1 goal, n2 pending with `waiting_on`, n3 blocked. No item could be dispatched, and no fork started.
- `e2e-2.log` t=90.4 (`no_turn_end_status`): 75 s after launch and the settings change (`work_gate_check_minutes` 1), no main turn had ended. The gate record was empty: no version, no `idle_since`, no instruction request. Session start and elapsed time are not triggers.
- `result.json` `gate_status_at_error`: after the typed turn ended, the record was at version 2 with `idle_since` set. Main's turn end sent the idle observation.
- The run stopped because the stub read only the last user message. Claude Code sends the typed prompt and its attachments (skills list, date) as separate user messages (`main-requests.jsonl`: 2 messages). The stub now reads every user message after the last assistant message.
- Guard: `~/.claude/settings.json` was unchanged (`result.json` `guard`). `~/.claude.json` changed; live Claude Code sessions on this machine write it.
