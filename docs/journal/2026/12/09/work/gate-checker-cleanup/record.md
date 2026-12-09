---
type: record
title: Gate checker cleanup record
description: What changed so only the one gate checker remains, how it was verified, and the QA result.
timestamp: 2026-12-09
tags: [work, gate-check, cleanup, qa]
---

# Change

Branch `fix/gate-checker-cleanup`, base origin/theta `b7ab230`.

- One checker remains: `work_side_gate_check`, backed by `work_gate_cycle.GateCycle` and `work_gate_policy`.
  - The host sends `poll` observations.
  - Main uses `status`, `instruction-page`, `instructions` and `report-page`.
  - The actor uses `status`, `page`, `report` and `finish`.
  - The operator `gate_check_run` goes through REST, the web console, ctl and the menu.
- The trigger is main's turn end in `register.js` (`workTurnComplete` → `armGate`), plus a Work fork's turn end while main is idle.
  - Each trigger arms one deferred check at the router's `due_in`.
  - Person input, a main turn start, a compact or a fork start cancels the check and tells the router.
  - Nothing polls on a timer. An operator's round is picked up by the existing 60 s periodic pump tick (`gateManualRound`, a status read).
- After a round, the next check is one interval later.
  - The same instructions run again unless a fork ran or a wait was released. Either of those advances `instruction_epoch`, and main is asked again.
- Removed (see [inventory](inventory.md)):
  - the 60 s gate tick and the host round;
  - the periodic approval re-check;
  - the workflow delegation, all of it;
  - the legacy rounds, including the thread cursors, the stall/silent/parked-fork notices and `work_silent_forks.py`;
  - the turn investigator (`work_turn_investigation.py`, its lane, route, prompts and settings);
  - the 30-minute aged-wait trigger;
  - the retired idle reminder's dead menu metadata.
- Fixed: `work_side_texts` (`mod_overrides`) now serves `gate_idle_instructions`. Before, it served only the investigator's text, so the mod's instruction request had no managed text.
- Fixed (found by the E2E, present on base): `GateCycle.status` now always returns `version` and `instruction_epoch`. Before, `instruction_epoch` was missing until it first advanced, so main could not store its first instructions as `gate_idle_instructions` directs.
- Fixed (found by the E2E, introduced earlier on this branch): `register.js` passes `work_side_gate_check` status, page, report and finish when the call comes from the ciel-work-gate plugin's bridge. The new main-operations refusal had blocked the actor's round calls.
- A round manifest item under a goal carries `goal: {id, title, priority, refs}`, as the removed rounds' rows did.
- Follow-up commit (after 3827af0): a scan for unreferenced top-level definitions in the changed modules found two more leftovers, now removed.
  - `work_mcp_tools._investigation_receipt_active`: investigator residue, already unreferenced on base.
  - `work_parallel_mcp._board_snapshot`: its only callers were the delegation code removed here.
  - The scan also listed `side_forward.SETTLED`, `side_intake_processing.fallback_pending`, `work_workflow.rework_resubmitted` and the mod's `recoveryRollBack`. They were unreferenced on base too and are not part of the gate checker, the investigator or the delegation, so they stay.
- Kept on purpose:
  - `work_workflow_main_delegates` ([goal](goal.md));
  - the 60 s periodic pump;
  - `work_gate_threads` node bindings, which the SSE side claim uses;
  - `fork_answers`;
  - the old lane file names in `side_sqlite_repository.AUXILIARY_NAMES`, which inbox migration needs.

# Verification

- Failing on the old code:
  - [status-epoch-before-fix.txt](evidence/status-epoch-before-fix.txt): `KeyError: 'instruction_epoch'`.
  - [bridge-origin-before-fix.txt](evidence/bridge-origin-before-fix.txt): page refused.
- Mods:
  - `claude plugin test`: ciel-work 123 pass / 0 fail, ciel-work-gate 5 / 0, after the last register.js change.
  - `claude plugin validate`: passed for both.
  - `node --check`: register.js parsed.
- Real CLI + router + both mods: [E2E notes](evidence/e2e/notes.md), run 7 `ok: true`.
  - No trigger before a main turn end.
  - Instruction request one interval after the turn end; main stores instructions.
  - Round 1 one interval later; the actor covers both items; report to main.
  - Round 2 one interval after that with the same instructions.
  - Operator run from the web console with automatic rounds off, picked up and reported.
  - Screenshots web-01..03. The ciel-work hooks are observed in the gate record timeline, so this run also serves as the real claude.exe load check.
- ctl: `ciel-runtimectl work gate-check-run "…" --session <unknown>` with an empty isolated config was refused with "no Work state for …". The command is wired, and it needs a known conversation.
- Python groups ([windows-groups.txt](evidence/windows-groups.txt), [linux-groups.txt](evidence/linux-groups.txt)):
  - Windows unit on the final tree: 5859 OK (130 skipped).
  - Windows router 1751 / channel 649 / runtime 460: OK. These ran before the two E2E-found fixes and the `waiting_items` revert; Linux re-ran those groups on the final tree.
  - Linux (reused container `ciel-runtime-test-py311`, final tree; the tar matches all 75 changed files byte for byte): router 1751, channel 649 and runtime 460 OK. Unit has 2 failures, both in `test_runtime_paths`. The same two fail on base `b7ab230` in that container ([linux-runtime-paths-on-base.txt](evidence/linux-runtime-paths-on-base.txt)).
  - Python 3.10 (CI's minimum job: compileall, imports, unit shard 1/3) in `ciel-runtime-test-py310`: 1847 passed. The 4 errors are `FileNotFoundError: 'node'` in `ApprovalReadHarnessTests`; that container has no node, the class runs node on base too, and the CI runner has node ([py310-unit-shard1.log](evidence/py310-unit-shard1.log)).
  - The first Windows unit run started before the late fixes. It had 7 failures and 2 errors, all in tests of deleted features (delegation, periodic re-check, legacy superseding, the `gate_check` argument). Those tests were rewritten and their files re-run green.
- CI quality steps run locally: `ruff 0.15.22 check .`, `npm run check:docs`, `compileall` and `npm pack --dry-run` all passed.
- OKF journal: `okf_validate.py --strict` reported conformant with no issues.

# Release

- Pushed to theta: `3827af0` (change), then `b36c11e` (two leftover helpers). Both theta publish runs passed every job. The installed package is the one run [48222421565](https://github.com/OneCielAI/ciel-runtime/actions/runs/48222421565) published for `b36c11e`.
- npm: `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261209-035615.b36c11e`, gitHead `b36c11e6e6016cc962089617e4b0938b15aaba01`, dist-tag `theta`. The sha512 integrity was checked against the downloaded tarball before install ([published-theta.json](evidence/release/published-theta.json)).
- Installed by copy, with no router or session restart ([installed-local.json](evidence/release/installed-local.json), [installed-prody.json](evidence/release/installed-prody.json)):

| Target | Version | Files checked | Changed | Restarted |
|---|---|---|---|---|
| `C:\Users\djlov\.local\share\ciel-runtime-4448e09332e461f1ff8efa203a415599a3dc6408` | 0.2.51-theta.20261209-035615.b36c11e | 664 | 47 | False |
| `C:\Users\djlov\AppData\Roaming\npm\node_modules\@one-ciel-ai\ciel-runtime` | 0.2.51-theta.20261209-035615.b36c11e | 664 | 47 | False |
| `G:\ciel-bridge-service\.npm-global\node_modules\@one-ciel-ai\ciel-runtime` | 0.2.51-theta.20261209-035615.b36c11e | 664 | 47 | False |
| `C:\ProgramData\aap-win\sandboxes\u41\home\prody-ai\.npm-global\node_modules\@one-ciel-ai\ciel-runtime` | 0.2.51-theta.20261209-035615.b36c11e | 664 | 47 | False |

- The installed smoke passed on all four targets ([installed-local-smoke.json](evidence/release/installed-local-smoke.json), [installed-prody-smoke.json](evidence/release/installed-prody-smoke.json)). It used a TEMP config and started no CLI or router. Each target checked:
  - the version;
  - no installed source references the retired modules;
  - the router gate flow: observe → instructions_required → status with `instruction_epoch` 0 → store → ready → page/report/finish → ready again one interval later;
  - the installed mod's turn-end trigger and actor bridge, with no 60 s gate tick, host round, delegation or investigator.
- The first Prody smoke attempts ended with an SSH chunk transfer exit 255 after Prody's install had completed. A plain SSH probe answered, and the next attempt passed.
- Left on disk: the installer copies files and never deletes, so the four installs still hold `work_turn_investigation.py` and `work_silent_forks.py` from the previous version. The smoke recorded this as `retired_files_left_by_copy_install`. No installed source of this version references them. They were not deleted, because live routers started before this install run older code that can still import them.

# QA

| Done when (goal) | Result |
|---|---|
| Only the one checker exists in code, settings, prompts and every surface | Done. The removed names have no source or doc hits outside the journal, migration file names and CHANGELOG. Settings show Automatic gate checker, interval and Run now (web-03). |
| Trigger from the turn-end hook, not a polling timer | Done. E2E timeline: nothing before a turn end; each round one interval after the turn end that armed it. |
| After a round with no fork and no release, it runs again after another interval | Done. E2E round 2 came 61 s after round 1's report turn, with the same `instruction_epoch` 0 and no new instruction request. |
| Manual external run works regardless of the flag | Done. Web console run with automatic rounds off (web-01, web-02). |
| Tests, plugin suites, real CLI load, isolated real-launcher run | Done (above). |
| theta published and installed | Done: `b36c11e` published to theta and installed in 4 places, with smoke passed on each (Release). |
