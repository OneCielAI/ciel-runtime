---
type: diagnosis-note
title: Ganti gate checker runs once and stops
description: Ganti still runs b36c11e; a gate round asks main to compact, the compact cancels the armed check and nothing re-arms it; the afternoon stop after 19:38Z is not explained from readable data.
timestamp: 2026-12-09T20:50:00Z
tags: [work, gate-checker, ganti, compact]
---

# Goal

User question (2026-12-09): why does the Grant (Ganti) session's gate checker run once and then not again?
Done when each stop is explained from Ganti's own records, or the missing data is named.

# Evidence

[ganti-gate-receipts.json](evidence/ganti-gate-receipts.json): REST (`/ca/work/api/v1/runtime`, `/settings`, `/side`, `/side/receipt`, `/parallel`) and the AAP console viewport. Ganti's transcript, router log and gate record are access-denied to this user.

- Ganti runs `b36c11e`. The compact re-arm fix (`5e23924`) and `78d4fd7` are not installed: its install path is access-denied.
- In `b36c11e` (`ciel-work/hooks/register.js`), `session.compact` and `session.start` call `gateActivity()`, which cancels the armed check. Only a main turn end (`reason: answer`) or a Work fork's turn end calls `armGate`.
- Morning: round `1145fe42` reported to main at `09:16:02Z`. Main's turn ended (`09:17Z`) after asking `compact_session`, and `/compact` ran. The next round came at `19:15:31Z`, more than 10 hours later. Same pattern as the 01:37 case in [gate compact re-arm](../../work/gate-compact-rearm/record.md); the round instructions themselves ask main to compact when nothing is left, so each round ends in a compact.
- Since `20:15Z`: the session restarted (launcher `20:14:59Z`, mod loaded `20:15:02Z`). A session start is not a trigger (user decision 2026-12-09), and main has had no turn since, so no round is expected.
- Not explained: round `99a8f969` was queued at `19:25:32Z` and its report was appended to main at `19:38:59Z`. The console shows no main turn after that, and no Work fork ran after `18:52Z`. In `b36c11e` the check's own 10-minute timer (`next = interval` after a queued round, then `in_flight`) should have queued another round at about `19:45Z`; none was received. What cancelled that timer would be in Ganti's router log or gate record (`sessions/<scope>/gate-check.json`), which this user cannot read. The two rounds that stayed `received` (`66ba33d5`, `9d732a46`) also need that record.
- Reading checks: the AAP "Buffer" button is a message composer, not a log; "Files" is rooted at the agent home and refuses `C:\Users\aapw-a20u22\...`; SSH to SAMA fails host-key verification and was not bypassed. Nothing was sent to Ganti's terminal (its prompt stayed empty).

# Result

| Stop | Cause | Status |
| --- | --- | --- |
| 09:17Z → 19:15Z | compact after the round cancels the check; `b36c11e` never re-arms it | confirmed; fixed in theta 5e23924, not installed on Ganti |
| after 20:15Z | session restart: nothing re-arms the check, and the new process's epochs drop main's instructions when forks ran | confirmed; fixed in theta `c11e038`, released as `6785b35` ([gate restart resume](../../work/gate-restart-resume/record.md)); not installed on Ganti |
| 19:38Z → 20:15Z | unknown | needs Ganti's router log and gate record |
