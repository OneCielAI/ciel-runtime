---
type: diagnosis-note
title: Betty fork that seemed to end without a report
description: The n2193 rework fork on Betty did report; three refused report calls and a 1m43s gap before the review reached main made it look lost.
timestamp: 2026-12-09T18:10:00Z
tags: [work, betty, fork-report, review-wake]
---

# Goal

User report (2026-12-09, Betty console screenshot): the fork ended and disappeared without a completion report.
Done when the fork's report path is traced from Betty's own records and every gap is explained with evidence.

# Evidence

Read-only over SSH as SYSTEM on 100.64.0.12 (sandbox u42). Facts: [betty-timeline.json](evidence/betty-timeline.json). No conversation text is recorded.

- Betty runs beta `0.2.51-beta.20261202-203303.4a60c59` with Claude Code 2.1.337. It is on the beta channel; none of today's theta fixes are installed there.
- The fork is lease `6bf62413` (item `n2193`, rework fork `work-rework-6bf62413…-a1`). It called `work_parallel_report` four times:
  - `17:27:50Z` `event: completed` → refused ("worker may only report question, completion or handoff");
  - `17:28:02Z` artifact as a file path → refused ("completion artifact SHA256 required");
  - `17:28:41Z` path plus hash text → refused (same);
  - `17:29:15Z` a 64-hex SHA-256 → accepted, lease `submitted`, slot released. The completion receipt is stored at `17:29:17Z`.
- The fork's last row is `17:29:44Z`; its meta says `finished: true`.
- The review reached main at `17:31:02Z` as the held "Ciel Work result is awaiting main review" note for this lease, 1m43s after the accepted report and 4 s after the person asked at `17:30:58Z`. Main approved it at `17:32:38Z`; the review is `finalized` (`17:32:45Z`), the lease `done`.
- So the report was not lost. Two gaps made it look lost:
  1. Three refused report calls (about 1.5 minutes). Betty's build lacks `b9ad7ab` (theta), which gives each parallel tool its own schema and states the report contract (event names, SHA-256 artifact).
  2. The review is published only after the fork is seen idle, and each step re-reads the whole host status. Betty's status is paged: 535 `work_host_page` calls between `09:29:20` and `09:31:05` local (PST), and single `work_parallel_status` reads took 10–21 s (for example 98 page calls from `09:30:00` to `09:30:21`). Native evidence marks the fork idle at `17:30:16Z`; the review note followed at `17:31:02Z`.
- Separately, main's own reply at `17:31:10Z` (model `gemini-4-neon-medium`) said only one tool, `manage_task`, was offered in that turn; its next step at `17:31:28Z` used `Read` and `Bash` normally. `manage_task` is not a ciel-runtime tool, and this machine's copy of the gateway bundle does not contain it either. Where it came from is not identified.

# Result

| Question | Answer |
| --- | --- |
| Did the fork report? | Yes, at `17:29:15Z` on its fourth call |
| Did main get it? | Yes, at `17:31:02Z`; approved at `17:32:38Z` |
| Why it looked lost | 3 refused calls (contract fixed in theta `b9ad7ab`, not on Betty's beta) and 1m43s of idle observation plus paged status reads |
