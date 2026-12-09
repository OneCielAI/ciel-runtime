---
type: evidence
title: Gate checker E2E attempt 3
description: Third real-launcher run. Main's turn end led to the instruction request one interval later; the driver's stub crashed printing the Korean notice.
timestamp: 2026-12-09
tags: [work, gate-check, e2e]
---

# What happened

- `e2e-3.log`:
  - t=90.3: no gate record before any turn end (`no_turn_end_status` empty).
  - t=93.3: the typed turn was answered.
  - t=154.4: the router recorded `instructions_requested`, 61 s after that turn end. The interval was set to 1 minute.
- Main's request carried the instruction text (`main-requests.jsonl`, the 차단 조사 지침 request). The stub then crashed while logging it: `UnicodeEncodeError` writing Korean to a cp1252 console. So it answered with plain text and never stored instructions, and the run timed out at "instructions stored". The driver now writes UTF-8.
