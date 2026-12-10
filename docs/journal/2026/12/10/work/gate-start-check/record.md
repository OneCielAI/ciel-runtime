---
type: verification-note
title: Gate checker runs after a (re)start without a person turn
description: A restarted CLI whose items were all waiting or blocked never got the gate checker; the session start now arms the regular check (first observation 15 s after the start phase), and it stands down when a main turn or person input came first.
timestamp: 2026-12-10T06:40:00Z
tags: [work, gate-checker, restart, ciel-work-mod, celly]
---

# Goal

User report (2026-12-10): Celly was restarted and stayed stopped. Every item was waiting or blocked, so no fork could start; that part is expected. But with main and the forks idle, the gate checker should run after the CLI starts, and it did not run at the first start.

Done when:
- a real-CLI run shows the checker running after a start with no person turn, both on a first launch and after `/exit` and `--continue` with stale instructions;
- the change is tested;
- it is released and installed.

# Evidence (Celly)

These were read without changing anything:
- Celly's launcher started at 04:55:01Z, with 6785b35 installed (`package.json` of `G:` npm global).
- Gate checking is on with a 10-minute interval (`/ca/work/api/v1/settings`).
- From Celly's transcript:
  - main stored gate instructions for instruction epoch 1303 at about 03:45Z;
  - after the restart, a plugin wake turn ran from 04:55:19 to 04:55:57;
  - the start phase's notice came at 04:56:53;
  - a person typed at 04:58:47.
- Celly's gate record and router-side gate decisions are in its workspace folder, which this user cannot read (access denied). The router log shows `work_side_gate_check` calls, but not their operation or result.

What follows from the 6785b35 code, with Celly's state partly inferred:
- 6785b35's session-start arm was a "resume" check. It read the gate status and went on only when instructions were stored for the current instruction epoch; otherwise it stopped for good.
- The instruction epoch advances with every fork run and released wait (epoch 1303 on Celly), so after a restart stored instructions are usually for an older epoch. Celly's current epoch at the restart was not read.
- The resume arm also called `cancelGateTimer()`. It ran after the start phase (04:56:53), so it replaced the check that the wake turn's end (04:55:57) had armed.
- In this instance the person typed 2 min 50 s after that turn end. A correct 10-minute checker could not have run a round before then either.

# Change

Mod (`register.js`):
- The session start arms the same gate check as a main turn end (`armGate($, {sessionStart:true})`, both start paths).
- Its first observation runs `GATE_START_DELAY_MS` (15 s) after the start phase, the same delay as the first native observation. The start phase itself makes no native list or gate call, which keeps the KOBE 2026-11-18 start budget; the real-backend tests that count start-phase calls pass.
- `gateStartFence` (set at `session.start`): the start arm stands down once a main turn started or a person typed since the start. That turn's end arms the check, and the start phase never replaces it.
- With no stored instructions for the current epoch, the checker asks main after the interval, as after a turn end.
- The resume mode is deleted: `row.resume`, the status-first gate, and the poll's `resume` argument.

Router:
- `GateCycle.poll` loses `resume` and `resume_without_instructions`; `host_start` stays.
- The MCP schema drops `resume`.
- The `gate_resume` capability now means `host_start` only. A 6785b35 mod that still sends `resume` gets it ignored.

Tests:
- `tests/test_work_gate_cycle.py` and `tests/test_work_gate_unified_mcp.py`: after `host_start` with no stored instructions, main is asked after the interval.
- `ciel-work/tests/work.test.ts`:
  - a session start arms one deferred check (no poll before 15 s);
  - after a restart, main is asked with no person turn (`host_start` once, no `resume`);
  - the start arm keeps the check a resumed main turn armed;
  - a router without `gate_resume` gets the start check but no `host_start`.
- The 12-09 test that asserted "session start, no check" now asserts the start check.
- The operator-run test expects the start check's one observation.

# Verification

Real CLI E2E: [gate-start-cli-e2e.py](evidence/gate-start-cli-e2e.py). Isolated config, loopback stub upstream, 1-minute interval, and nobody types unless an expectation fails.

| Run | First launch, nobody types | After `/exit`, stale instructions (epoch +1), `--continue` |
| --- | --- | --- |
| [6785b35](evidence/gate-start-base/result.json) | no instruction request in 180 s; it came only after a person turn | nothing in 245 s; after a person turn, main asked again (2 requests) |
| [fix](evidence/gate-start-fixed/result.json) | main asked at t=89.3 s (72 s after seeding), 0 person turns; round 1 followed | main asked 88.7 s after the relaunch, 0 person turns; round 2 151.2 s after the relaunch |

Suites:
- The first two E2E runs lost `result.json`: a driver variable shadowed the guard snapshot. Their logs show the same timelines. The runs above are the reruns.
- `claude plugin test ciel_runtime_support/claude_mods/ciel-work`: 131 pass, 0 fail. `claude plugin validate` passed.
- Python gate tests: 35/0.
- Windows, on a snapshot of the change: the four real-backend tests that counted start calls pass, and a batch of 405 tests had 0 failures (`test_work_mod_real_backend`, `test_work_mod_write_gate`, `test_side_real_backend`, `test_work_fork_gate`, gate tests).
- Linux (`python:3.11` container, both 2026-12-10 changes):
  - the publish workflow's `npm test` groups: compileall OK; unit 5883 OK (205 skipped, which includes the changed settings tests); router 1751 OK; channel 649 OK; runtime 460 OK;
  - pytest over the side, mod-loading and settings lists: 1224 passed, 114 skipped, 4 failed. The 4 are `test_prelaunch_work_settings_pin`, which reads `sys.stdin.fileno()`. Under pytest capture that raises `redirected stdin is pseudofile`; HEAD's unchanged file fails the same way, all 4 pass with `-s`, and the CI unit group runs them under unittest (4/4 OK).
- `~/.claude.json` changed during both E2E runs. Every live Claude Code session on this machine rewrites it, and the fixture CLI used its own `CLAUDE_CONFIG_DIR`. `~/.claude/settings.json` was unchanged.

# QA

| Done-when item | Result |
| --- | --- |
| Checker runs after a first launch with no person turn | Done: main asked 72 s after seeding, round 1 followed |
| Checker runs after a restart with stale instructions | Done: main asked 88.7 s after relaunch, round 2 at 151.2 s |
| A turn end's check is never replaced by the start arm | Done: mod test, plus the fence on main turns and person input |
| Tests | Done: mod suite 131/0; Windows test batches 0 failures; Linux CI groups OK |
| Released and installed | RESULT_QA_RELEASE |
| Celly | Uses it after its router and CLI restart (the user's decision) |
