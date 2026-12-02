---
type: fix
title: Main may write a file no Work fork can reach (outside the session repository)
description: Prody's main was refused an edit of a guard file outside the session repository with "delegate to a fork", while every fork lease is confined to a worktree of that repository; the main-delegation refusal now applies only inside the repository.
tags:
  - work-mode
  - main-delegation
  - ciel-work
  - prody
timestamp: "2026-12-02T14:30:00Z"
---

# Report

Prody Ai (Walkie 169200, 2026-12-02 06:48 local): after Daniel's manual-resume order (169074) the change to
`C:\ProgramData\aap-win\sandboxes\u41\home\prody-ai\.local\guards\unanswered_mentions.py` (remove the WMS-DEV room)
could not be made; Prody asked for an official maintenance path and owner.

# Evidence (read-only, Prody main transcript `8ee391dd-281a-447c-84bd-fa55a5674b37`)

- 04:27:56.904Z main PowerShell backup `unanswered_mentions.py.bak-20261202-168938` succeeded.
- 04:27:58.142Z and 04:27:58.984Z main `Edit` calls were refused (04:28:03.700Z / 04:28:08.668Z) with
  `mod_main_delegates`: "Work 실행 단계에서 메인은 코드를 직접 수정하지 않습니다. 실행은 Work 포크의 일입니다. …".
- No fork tried this file on 12-02; the fork gate refusals that day were unrelated (SendMessage, state-unreadable).
  Prody's "a fork cannot write outside its worktree" was derived from the rules, not observed.
- Main cwd `…\prody-ai\work\sgswms` (git repository); fork n1546 worktree `…\sgswms\.claude\worktrees\work-parallel-…`;
  the home folder `prody-ai` has no `.git`. File unchanged (WMS-DEV still at lines 16-17).

# Root cause

- `ciel-work/hooks/register.js:blocked()` refuses main's own Edit/Write/NotebookEdit/apply_patch in the executing phase
  while `main_delegates` is on (`work_workflow.py:141-144`), except docs/evidence/mockups.
- A Work fork may write only inside its lease worktree (`ciel-work-gate/hooks/register.js:284-301`, `outside-worktree`),
  and every worktree is prepared from the session repository (`$.session.repo().root`). A file outside that repository
  can therefore be written by no fork, yet main was told to delegate it: the work could not proceed except by turning
  `main_delegates` off globally.

# Fix

- `register.js`: `outsideForkRepository($, e)` — an absolute, normalizable target outside `$.session.repo().root` —
  lifts only the `mod_main_delegates` refusal (`blockedWrite`). Inside the repository main still delegates; a relative
  path, an unknown repository, or no repository at all (forks then run unconfined and can write anywhere) keeps the
  refusal; the planning phase still waits for approval.
- `work_texts.py` `mod_main_delegates` (regenerated `texts.generated.js`): names "files outside the session repository
  that no fork can reach" among what main may write.
- User direction applied: do not stop work behind a restriction nobody can satisfy (2026-12-01 "최대한 허용점").

# Verification

- RED: the new plugin test fails on `11b2608` (`Expected: undefined`, received the delegation refusal for the guard file).
- GREEN: `claude plugin validate` + `claude plugin test ciel-work` 106 pass, 0 fail.
- `tests/test_work_texts.py` had one pre-existing failure on `11b2608` (`investigation_instructions` travels with the mod
  texts since `e235313`); the test now states that contract. 18/18 with `test_side_instruction_view.py`.
