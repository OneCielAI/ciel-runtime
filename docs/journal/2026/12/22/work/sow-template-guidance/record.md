---
type: change
title: SOW guidance asks for the template and three sections
description: Goal, findings, change and QA for the 2026-12-22 request to improve SOW writing guidance without a gate.
timestamp: 2026-12-22T17:25:00-06:00
tags: [work, sow, guidance]
---

# Goal

User request (2026-12-22): change the guidance only, with no blocking. Before writing a SOW, read the
template; write goal/non-goals, the QA table and risks for small work too.

# Findings (measured, read-only on Prody)

- Four SOWs in `SOW/183754-183755-billing-takeover` had no goal/non-goals, no QA table and no risks section.
  Their common sections were evidence, to-do, prohibitions and completion criteria.
- In that conversation the template file was never opened. The earlier conversation read it six times.
- `sow_guidance` never reached that conversation (0 lines). The router appends it only when a goal is created
  **without** a SOW, and that workspace sets `work_sow_requirement=required`.
- `mod_instructions` (sent with every main request) did not mention the SOW. The skill was invoked seven times
  and said "for a small item keep it short; use the template as a guide".
- That this wording caused the short SOWs is an inference; it was not tested against a model.

# Changes (text only)

| Text | Reaches |
|---|---|
| `mod_instructions` | main, with every request |
| `sow_guidance` | main, when a goal is created without a SOW |
| `sow` field description | every caller of the Work tools |
| `work-operations` skill | main and forks that open the skill |
| `sow_template` comment | new template files only |

The mod test caps the prompt context at 4,000 characters. The limit was kept: three existing sentences in
`mod_instructions` (turn end, shell permission, history note) were shortened with the same rules.

Follow-up request the same evening: the skill is opened anyway, so give the SOW method there. The
`work-operations` skill now carries the default format itself, a table of what each section needs and what is
not enough, and a filled QA table. A configured template still takes precedence. A test compares the format in
the skill with `sow_template`, so the two cannot drift apart.

No validation, refusal or wait was added.

# QA

- The new test fails on the previous texts and passes on the new ones.
- Mod suites: `ciel-work` 145/145, `ciel-work-gate` 14/14; both validate.
- Work-related unit files (170, without the real-backend files): 2,797 tests passed on Windows (104 skipped)
  and on Linux (172 skipped).

# Release

Evidence: `evidence/rollout.json`.

- Published `0.2.51-theta.20261223-040418.a48a194` (gitHead `a48a194`); every CI job passed.
- Installed on HOME (three local overlays kept), user npm and Celly. The installed HOME copy loaded the mod in
  a real Claude Code session without a hook error.
- Idle routers 9468 and 9524 were restarted and report the new version. Routers 9469, 9465 and 9385 were
  handling requests and were left running on their earlier versions.
- Grant (8872) and Prody were not updated.

# Limits

- An existing `SOW/sow-template.md` is not rewritten: the runtime writes the default once and never overwrites it.
- Stored prompt overrides keep their own text.
- A session that was already open keeps the skill and main text it loaded until it is restarted.
- Whether agents now write fuller SOWs is not measured.
