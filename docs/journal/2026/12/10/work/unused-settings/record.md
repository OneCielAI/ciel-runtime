---
type: verification-note
title: Unused Work and SSE settings removed
description: Every row of the Work & SSE settings panel was traced to the code that reads its value; the three side settings no code read (concurrent side actors, side pickup aging, side priority policy) are removed from the menu, REST, ctl, web and docs.
timestamp: 2026-12-10T06:40:00Z
tags: [work, settings, side-intake, cleanup]
---

# Goal

User order (2026-12-10): audit every option in the Work & SSE settings that is not actually used, and delete those options. The user's screenshots showed "Work rework limit", "Concurrent side actors" and "Side pickup timing".

Done when:
- every panel row has a recorded consumer, or is removed;
- removed keys are gone from every surface;
- stored values stay inert;
- tests pass and the change is released.

# Audit

The rows come from the code (`work_settings_menu.panel_rows`). For each row, the consumer is the code that reads the stored value.

| Row | Consumer | Kept |
| --- | --- | --- |
| Work mode, plan approval, SSE injection mode | `work_mode_launch`, `work_setting_values.injection_mode` | yes |
| Work auto continue | `register.js` Stop path (`s.auto_continue`), Codex instructions | yes |
| Completed auto-delete, worktree retention | `work_retention`, `work_worktree_retention.sweep_completed_worktrees` | yes |
| Left arrow / background agents | Claude Code user settings (`claude_user_settings`) | yes |
| Parallel on/paused, P1–P5 limits, launches per minute, orphan cleanup | `work_parallel` policy, ledger | yes |
| Discovery on, default override, instruction, file | `work_discovery`, `register.js discoveryNotice` | yes |
| Main, P0–P5 and side models | `work_fork_models`, `ciel-work-gate` | yes |
| Gate checker on, interval, run | `work_gate_check`, `work_gate_cycle` | yes |
| Main delegates execution to forks | `register.js` main edit refusal | yes |
| Approval workflow (+ status/actions, stage prompts) | `work_workflow*`. It only starts for a goal the SSE side actor creates. | yes (user choice 2026-12-10) |
| Reply route, side instruction, side actor session | `side_reply_connector`, `side-intake.js`. SSE side events only. | yes (user choice 2026-12-10) |
| **Concurrent side actors** (`max_active`) | none: side events dispatch independently of active side actors since `a193117` | **removed** |
| **Side pickup aging** (`aging_seconds`) | none: `side_intake_processing._claim` validated its parameter but never used it, and no caller passed the setting | **removed** |
| **Side priority policy** (`priority_policy`) | none: no host code reads it, and no text defines `adaptive` or `explicit`; it only reached the side actor brief as an undefined label | **removed** |

- "Work rework limit" (`work_parallel_max_rework`) in the user's screenshot was already removed by `7fa39c1` (2026-12-07, rework is unlimited until main approves).
- That label is in neither the current tree nor the installed trees checked (local home, Celly), so the screenshot comes from an install older than `7fa39c1`. The screenshot does not identify the host.

# Change

- `side_intake_settings.py`:
  - the three keys leave `FIELDS` and join `RETIRED`, so a stored value stays on disk but is never projected to runtime or shown;
  - `LIMITS` is removed, and so is its numeric branch in `set_value`.
- `side_intake_processing._claim`: the unused `aging_seconds` parameter is removed.
- Removed from the menus and the REST projection:
  - `recent_menu_text`: the three labels;
  - `work_settings_menu`: presets, help texts and the policy choice;
  - `work_live_settings`: their enum and number kinds.
- `side-intake.js`: `priority_policy` is gone from the actor profile and the actor brief. The profile is a process-local map key, so nothing durable changes.
- `docs/CLI-Reference.md`: the two `ctl` examples are removed, and the paragraph that described the side slot cap is rewritten.
- Tests that used these keys as example settings now use live ones: `work_gate_check_minutes` / `work_gate_check_enabled`, or `work_side_intake_session`.
  - Changed files: `test_prelaunch_work_settings_pin`, `test_work_ctl_parity`, `test_side_instruction_view`, `test_work_events_from_ctl`, `test_work_live_refresh`, `test_work_settings_pin_rest`, `test_work_web_ui`.
  - `test_work_settings_cli` now asserts that the three keys are refused and never reach the runtime settings.
  - The side harness fixtures no longer send them.

# Verification

- A tree search finds no reference outside the `RETIRED` comment and the retired-key test.
- Settings test files on Windows: 132 run, 0 failures, 11 skipped.
- `claude plugin test ciel_runtime_support/claude_mods/ciel-work`: 131 pass, 0 fail.
- Side and mod-loading tests on Windows (every `tests/test_side_*.py`, plus `test_work_mod_write_gate`, `test_work_mod_real_backend`, `test_work_approval_workflow_mod`, `test_work_texts`): 865 run, 0 failures, 55 skipped.
- Linux (`python:3.11` container, both 2026-12-10 changes):
  - the publish workflow's `npm test` groups: compileall OK; unit 5883 OK (205 skipped, which includes the changed settings tests); router 1751 OK; channel 649 OK; runtime 460 OK;
  - pytest over the side, mod-loading and settings lists: 1224 passed, 114 skipped, 4 failed. The 4 are `test_prelaunch_work_settings_pin`, which reads `sys.stdin.fileno()`. Under pytest capture that raises `redirected stdin is pseudofile`; HEAD's unchanged file fails the same way, all 4 pass with `-s`, and the CI unit group runs them under unittest (4/4 OK).

# QA

| Done-when item | Result |
| --- | --- |
| Every row has a consumer or is removed | Done: table above |
| Removed on every surface | Done: menu, REST/web projection, ctl (same settings path), docs |
| Stored values inert | Done: `RETIRED`; `test_work_settings_cli` |
| Tests | Done: mod suite 131/0; Windows test batches 0 failures; Linux CI groups OK |
| Released and installed | RESULT_QA_RELEASE |
