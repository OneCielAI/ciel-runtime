---
type: verification
title: Turn-end side investigator with main-authored instructions
description: Report-only turn-end investigation workflow with exact conversation opt-in.
tags: [work, side, investigator, gate-check]
timestamp: 2026-12-01T20:44:00Z
---

# Design

The user requested converting the turn-end gate side actor into a read-only investigator: main supplies per-item meaning, lookup method, criteria, and limits for open Work items, and the side actor checks external evidence and returns a report to main. Main alone decides and executes wait release, fork recovery, rework, and review. Ordinary external-SSE side intake remains unchanged.

- `ciel_runtime_support/work_turn_investigation.py`: exact conversation scope opt-in (`work_turn_investigation.enabled_scopes`, default empty/off), durable CAS per-session store separate from the Work board, semantic item pin ignoring routine progress, fair bounded batch rotation across all open statuses with lease/review facts, deduplicated missing-instruction requests, and strict report-only validation rejecting mutation fields.
- `ciel_runtime_support/work_mcp_tools.py` & `work_mode_launch.py`: main-only `work_side_investigation` (status/instructions) and `work_side_gate_check` integration for enabled scopes.
- `ciel_runtime_support/side_intake_mcp.py`, `side_understanding_outbox.py`, `work_workflow_prompts.py`: managed `investigation_actor`, `investigation_event`, and `investigation_instructions` prompts; report-only decision fields and rejection of board/worker mutations at both understanding and resolve.
- `ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`, `side-intake.js`, `ciel-work-gate/hooks/register.js`: main-only forwarding of `work_side_investigation`, one-time main instruction request append, investigator prompt delivery without duplicating raw envelopes, and expanded read-only Walkie lookup allowlist while blocking Work/external writes.
- `ciel_runtime_support/work_live_settings.py` & `recent_menu_text.py`: validated `work_turn_investigation_scopes` setting exposed through existing Work settings surfaces.

# Verification

- RED on isolated `feature/priority-models` HEAD (`9bfd005`): `ImportError: cannot import name 'work_turn_investigation'`.
- Windows isolated suites: 256 run, 0 failures, 0 errors, 1 skipped (`test_work_turn_investigation.py`, `test_work_gate_check.py`, `test_work_live_settings.py`, `test_work_mcp_tools.py`, `test_side_intake_mcp.py`, `test_work_fork_gate.py`, `test_work_http_controller.py`, `test_work_ctl_parity.py`), plus `test_work_mod_write_gate.py`: 205 run, 0 failures, 0 errors, 32 skipped.
- Ruff check on all 10 changed/added Python files: passed.
- Native `claude plugin validate`: passed on both `ciel-work` and `ciel-work-gate` (existing icon warning only).
- Native `claude plugin test`: `ciel-work-gate` 3 pass / 0 fail; `ciel-work` 104 pass / 0 fail across 4 files.
- Real isolated router process (`ciel_runtime.py serve`, PID 72152, temp config, no real credentials): enabled exact scope via `work_live_settings`, confirmed non-listed session stayed off, triggered `instructions_required`, stored instructions via `work_side_investigation`, queued `turn_investigation` receipt `6982030599ea`, claimed/prepared/resolved report-only, and verified `[Ciel Turn Investigation]` notice without mutating the Work board.
- Linux Python 3.10/3.11 affected suites, npm publication, hash-verified installation, and Andy-only live flag verification are recorded in `log.md`.
