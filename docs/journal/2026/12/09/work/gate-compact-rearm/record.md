---
type: verification-note
title: Gate checker re-arms after a compact while main is idle
description: A compact cancelled the armed gate check and nothing armed it again until a person's turn ended; the end of a compact run while main is idle now starts the idle clock again.
timestamp: 2026-12-09T09:40:00Z
tags: [work, gate-checker, compact, ciel-work-mod]
---

# Goal

User report (2026-12-09, screenshot of the ganti-ai console): the gate checker does not run in the Ganti session.
Done when: the cause is shown from Ganti's own records and the code, a fix makes the checker run again after the event that stopped it, and a real-CLI run shows the difference before and after.

# Evidence

- Ganti (`ganti-ai`, AAP agent 20, router `127.0.0.1:8872`, theta `b36c11e`): gate checking on, 10 minutes, side intake off. Read only, over REST (`/ca/work/api/v1/settings`, `/ca/work/api/v1/side`).
- Gate round receipts on Ganti's router ([ganti-gate-rounds.json](evidence/ganti-gate-rounds.json)):
  - round 1 received 01:20:47, consumed 01:37:08 (-06:00);
  - the next round received 02:36:48.
- Between them, the console showed: main reported the round at 01:37, asked for one compaction, `/compact` ran, and nothing else happened until a person typed at about 02:25. Main's turn ended at 02:26, and the round at 02:36:48 is 10 minutes after that turn end.
- The rule is to repeat every 10 minutes while nothing changes, so rounds were due from about 01:47. None came in 59 minutes.
- Code (`ciel-work/hooks/register.js`):
  - `session.compact` calls `gateActivity()`, which cancels the armed check.
  - `armGate` runs only from a main turn end (`workTurnComplete`, reason `answer`) and from a Work fork's turn end.
  - A compact run while main is idle (`/compact`, or the runtime `compact_session` a finished round asks for) has no turn end after it, so nothing armed the check again.
- Real CLI, before the fix ([compact-e2e-base](evidence/compact-e2e-base/result.json)):
  - Round 1 finished and main got the report. `/compact` ran at t=236.7 s and finished on screen.
  - The gate record never changed after t=230.5 s. Round 2 never came within 240 s (interval 1 minute).

# Change

- `register.js`, `session.compact`: when a main compact settles and main is not working, `armGate` runs.
  - The router hears a new activity epoch, the idle clock starts again, and the next check comes after `due_in`.
  - A compact inside a running turn leaves the arm to that turn's end, as before.
- Two mod tests in `tests/work.test.ts`:
  - an idle compact cancels the check and its end re-arms it with a new activity epoch;
  - a compact inside a turn arms nothing until the turn ends.

# Verification

- `claude plugin test ciel_runtime_support/claude_mods/ciel-work`: 125 pass, 0 fail (123 before, plus the 2 new tests).
- Real CLI, after the fix ([compact-e2e-fixed](evidence/compact-e2e-fixed/result.json)), with the same driver ([gate-compact-cli-e2e.py](evidence/gate-compact-cli-e2e.py)):
  - The compact finished at t=233.6 s, and the idle clock restarted at t=234.0 s.
  - Round 2 was queued at t=295.7 s, 62 s after the compact, with no person turn in between.
  - The actor reported every item, main got the report, and the instruction epoch was unchanged (no new instruction request).
- The driver also checks `~/.claude.json` and `~/.claude/settings.json`. `settings.json` stayed unchanged. `~/.claude.json` changed during both runs. Every live Claude Code session on this machine rewrites that file, and the fixture CLI ran with its own `CLAUDE_CONFIG_DIR`.
- Evidence note: this repository is public. Ganti's console text is not recorded here. After the compact, the fixture context also read the host user's own `CLAUDE.md`, so those excerpts were removed from the fixed run's files.

# QA

| Done-when item | Result |
| --- | --- |
| Cause shown from Ganti's records and the code | Done: receipts 01:20:47 and 02:36:48, the `/compact` at 01:37, and the cancel-without-re-arm path |
| Fix | Done: a compact that settles while main is idle re-arms the check |
| Before/after on the real CLI | Done: base gets no round within 240 s after `/compact`; fixed queues round 2 62 s after it |
| Mod suite | Done: 125/0 |
| Released and installed | Done: theta `5e23924` on local home, npm global, Celly, Prody; not Ganti (access denied) |

# Release

Released with the restart fork recovery fix as theta `5e23924` (`0.2.51-theta.20261209-105251.5e23924`), installed in 4 places with smoke passed; see [its record](../restart-fork-recovery/record.md#release). Not installed on Ganti (install path access-denied).
