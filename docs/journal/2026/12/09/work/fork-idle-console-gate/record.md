---
type: verification-note
title: Fork round console lines and the gate checker on Celly
description: Celly on theta 5e23924 printed two console lines on every Work fork round and its gate checker did not run while one item's forks looped; cause from Celly's records, the mod change, and real-CLI verification.
timestamp: 2026-12-09T17:10:00Z
tags: [work, gate-checker, ciel-work-mod, celly, console]
---

# Goal

User report (2026-12-09, screenshot of the Celly console after the upgrade): unneeded per-round messages still appear and the gate checker does not run.

Done when:

- Celly's running version and the cause of both symptoms are shown from Celly's own records;
- the repeated per-round console lines no longer reach the main transcript;
- a real-CLI run shows the difference before and after, the module still loads on an engine without `agent.report`, and the change is released and installed.

# Evidence

Celly facts below are counts and timestamps only ([celly-facts.json](evidence/celly-facts.json)); no conversation text is recorded.

- Version: router `/health` and `router.log` show `0.2.51-theta.20261209-105251.5e23924` (`source_fingerprint ee8f3bb2c8be921c`), router started `2026-12-09T08:05:45` local (CST, UTC-6) = `14:05:45Z`.
- The two repeated lines, counted in Celly's main transcript after that restart: `Prompt dropped by a hook: Owned Work notification retained outside main conversation` 16 times, `ciel-work: Work forks confirmed by native agent list: N` 32 times. They are the lines in the user's screenshot.
  - The count line is a `$.ui.log` transcript row written on every change of the native fork count, so each fork start and end added one.
  - The drop line is the engine's own row. `ciel-work` dropped each owned fork's `<task-notification>` at `session.receive`/`prompt.submit`, after the engine had queued it, and the engine logs every hook drop.
  - Measured on `claude.exe 2.1.337` with probe hooks ([e2e-base-probe](evidence/e2e-base-probe/result.json)): for a fork `ciel-work` spawned, `agent.report` reaches both `ciel-work` and `ciel-work-gate` (provider `engine`) before the notification is queued.
- Why no gate round ran:
  - Celly's gate settings were on, 10 minutes; `router.log` has 104 `work_side_gate_check` calls after the restart.
  - Item `n456` had 139 leases: 138 ended `unreported` between `08:26Z` and `14:27Z` (5–30 per hour, one fork about every 2 minutes, each salvaged and dispatched again).
  - The rule needs no running Work fork for the whole interval, so while forks restarted every ~2 minutes no round could start. This is the rule working as specified, not a fault of the checker.
  - After the loop stopped, the checker ran on its own: forks reached 0 at `14:56:40Z`, main's last turn ended at `14:58:22Z`, and the gate instruction request reached main at `15:08:26Z`; main called `work_side_gate_check` at `15:10:58Z`–`15:11:12Z`.
- Why the `n456` forks ended unreported: the last forks' transcripts ([celly-facts.json](evidence/celly-facts.json), `last_forks`). Forks served by the upstream model `gemini-4-neon-medium` called only `Agent`/`Read`/`Write` and wrote that `Bash`, `work_parallel_report` and `SendMessage` were not in their tools. The fork that started at `14:28Z` was served by `claude-opus-5-5`, used `Bash` 42 times and reported through `work_parallel_report`.
  - The ciel-runtime router removes only `EnterWorktree`, `ExitWorktree`, `PushNotification`, `ScheduleWakeup` and `WaitForMcpServers` (`router.log` "filtered upstream tools").
  - The gateway serving `_Walkie_P1-Celly` (CielAiRouter, another project) chooses the upstream model and, for that model, builds the tool list in its agy bridge. Which layer dropped `Bash` and the report tool is not proven here: the gateway's data directory is access-denied, and this change does not touch it.

# Change

`ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`:

- The native fork count goes to the debug log only (`$.ui.log(..., { to: 'debug' })`). The Work band above the prompt already shows the count.
- An owned Work fork's or side actor's report is consumed at `agent.report`, so the engine never queues its notification and writes no drop row. Other agents' reports go on unchanged.
  - `agent.report` exists from Claude Code 2.1.330. The engine refuses the whole module for an event name a build does not know, so the hook is registered on the `agent.*` glob and tests `next.event`, the engine's documented way to span versions.
  - On an older build the existing `session.receive`/`prompt.submit` drops still take the notification.

`side-intake.js` exports `ownedSideAgent(agentId)`. Tests: `work.test.ts` gains the consume test and keeps debug-log lines apart from transcript lines; `work_mod_harness.mjs` and `test_work_mod_write_gate.py` require the count line in the debug log, not the transcript.

# Verification

| Check | Result |
| --- | --- |
| `claude plugin test` ciel-work (Windows, CC 2.1.336) | 128 pass, 0 fail (127 before + the new test) |
| `claude plugin test` ciel-work-gate | 5 pass, 0 fail |
| `claude plugin validate` ciel-work on CC 2.1.328 (no `agent.report`) | passed with the glob; a plain `on('agent.report')` was refused there ("is not an event"), which is why the glob is used |
| Windows pytest `test_work_mod_write_gate.py`, `test_claude_typed_turn_resend.py` | 204 passed, 32 skipped |
| Linux (`ciel-runtime-test-py311`, tree byte-identical to the worktree: 1,371 files, 0 diffs; node 24 added), same two files | 204 passed, 32 skipped |
| Linux, every Python test that loads the ciel-work mod (24 files + `test_claude_typed_turn_resend.py`) | 598 passed, 39 skipped |
| Linux npm test groups (the publish workflow's set) | unit 5875 OK, router 1751 OK, channel 649 OK, runtime 460 OK |

Real CLI, isolated config, loopback stub upstream, gate interval 1 minute ([driver](evidence/fork-idle-gate-e2e.py)). The run: the pump starts a fork that never reports, main's turn ends while it runs, the host nudges and salvages the lease, and main stays idle.

| | Base (HEAD + probe hooks), CC 2.1.340 | Fixed, CC 2.1.340 |
| --- | --- | --- |
| `Prompt dropped by a hook` rows | 1 | 0 |
| `Work forks confirmed …` rows | 2 | 0 |
| gate idle while the fork ran | yes | yes |
| lease salvaged | yes | yes |
| gate instruction request and round 1 report after the fork ended | yes | yes |

In the fixed run the only system row in main's transcript is the Work mode start notice ([e2e-fixed](evidence/e2e-fixed/result.json)).

Older engine, real launch on the Claude Code 2.1.328 `claude.exe` (its folder first on PATH; the transcript records `version 2.1.328`):

- Fixed tree ([e2e-cc328-fixed](evidence/e2e-cc328-fixed/result.json)) and clean HEAD ([e2e-cc328-head](evidence/e2e-cc328-head/result.json)) behave the same: ciel-work loads, writes its start notice and draws the Work band. The module is not refused.
- Both stop at the same point: no `work-mode-health` file within 150 s, so the driver ends there. HEAD has this too, so the change did not cause it. The theta installs run newer engines (Celly and Prody 2.1.337, this machine 2.1.340), so this was not pursued here.
- A first attempt put the `claude.cmd` folder first; the launcher picks `claude.exe` before `.cmd`, so that run used 2.1.340 and is not counted as a 2.1.328 run.

# QA

| Done-when item | Result |
| --- | --- |
| Version and causes from Celly's records | Done |
| Repeated lines gone from the transcript | Done (real CLI: 1→0 and 2→0) |
| Old engine still loads the module | Done: validate passes and a real 2.1.328 launch loads it, same as HEAD |
| Released and installed | Done: theta `78d4fd7` on local home, npm global, Celly, Prody; takes effect at next launch |

# Release

- Pushed `78d4fd7` to theta. Publish run [48368098319](https://github.com/OneCielAI/ciel-runtime/actions/runs/48368098319): every job passed, including publish ([publish-ci.json](evidence/release/publish-ci.json)).
- npm `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261209-181518.78d4fd7`, dist-tag `theta`; beta, nightly and latest are unchanged. The sha512 integrity was checked against the tarball before install ([published-theta.json](evidence/release/published-theta.json)).
- Hash-checked copy install, no router or session restart ([installed-local.json](evidence/release/installed-local.json), [installed-prody.json](evidence/release/installed-prody.json)): local registered home, npm global, Celly (`G:`), Prody (u41). 664 files checked, 5 changed on each.
- Installed smoke on all four ([installed-1209c-smoke.py](evidence/release/installed-1209c-smoke.py)): version matches; the mod sends the fork count to the debug log, hooks `agent.*` for `agent.report`, consumes owned Work reports, and side-intake exports `ownedSideAgent`; the previous release's compact re-arm and restart revival are still present.
- Takes effect at each session's next launch. Live routers and loaded mods keep the previous code until then; Celly's running session still prints the two lines until it restarts.
- Not installed: Betty (beta channel by design) and Ganti (install path access-denied).
- Re-checked after this session restarted (20:19Z): npm `theta` is `…181518.78d4fd7`, and the installed `register.js` on all four targets hashes `1723ec68affe27d2…`, the same as commit 78d4fd7.

# Live check on Celly

- Celly's router started on 78d4fd7 at `14:14:54` local (CST) = `20:14:54Z`; its session started again at `20:17:02Z` (Work mode start notice, Claude Code 2.1.337).
- From `20:14Z` to `20:19Z`: one Work fork (`work-auto-mxggdmem…`) ran and finished at `20:17:32Z`. Main's transcript has 0 `Prompt dropped by a hook` rows, 0 `Work forks confirmed …` rows and 0 queued task notifications. Before the restart, from 18:20Z, there were 1 and 2.
- The gate checker on Celly was already shown running on 5e23924 once the fork loop stopped (instruction request `15:08:26Z`, see Evidence); a gate round on 78d4fd7 had not had its 10 idle minutes yet at this check.
