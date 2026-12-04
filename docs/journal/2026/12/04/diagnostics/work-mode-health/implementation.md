---
type: verification
title: CLI Work mode availability and lightweight pane bootstrap
description: Local native host health observation, display projection and bounded parallel page reads.
tags: [work-mode, health, observability, theta]
timestamp: 2026-12-04T22:41:00Z
---

# Scope

- Separate HTTP router health from native CLI Work mode availability.
- Native host writes bounded local observations (`mode-health.js`) via temp write + atomic rename without requiring MCP.
- `work_mode_health.py` projects `available`, `unavailable`, `unknown`, `disabled` using live launcher identity and the latest router attachment under that launcher; snapshot and pane outcomes are kept separate.
- `work_status` adds `projection="display"` to skip parallel ledger and side enrichment during pane bootstrap; `hostJson` bounds page reads to 4 concurrent calls in order with SHA-256 verification.
- Exposed via REST `GET /ca/work/api/v1/runtime`, `ciel-runtimectl work mode-health` (works offline without a board), Work web UI Runtime tab, and `work_mode` menu description.

# Evidence

- Native plugin engine suite (scoped release): 114 pass, 0 fail; `claude plugin validate`: passed.
- Isolated real launcher + `claude.exe` + loopback stub E2E (`.resume-scratch/mode-native-ctl-proof/result.json`):
  - Before disconnect: REST returned `state=available`, `snapshot_available=true`, `pane_observed=true`, `process_identity_verified=true`.
  - During isolated router suspension: native host wrote `router-timeout`; offline `ciel_runtime.py work mode-health --json` returned exit 0, `state=unavailable`, `reason=router-timeout`, `process_identity_verified=true`.
  - After resume: REST returned `state=available` while retaining `last_failure_stage=router-timeout`.
  - Live `~/.claude` files unchanged.
- Browser Runtime tab verification: `.resume-scratch/mode-native-web-evidence/runtime-available.png`.
- Linux verification in `ciel-runtime-test-py311`:
  - `test_work_mode_health.py`, `test_work_mode_health_mod.py`, `test_work_mode_display_projection.py`, `test_work_ctl_parity.py`, `test_work_settings_cli.py`, `test_work_observatory.py`, `test_work_mod_write_gate.py`, `test_side_intake_mod.py`, `test_work_mcp_read_reconnect.py`: 331 passed, 32 skipped, 160 subtests.
  - `test_work_http_controller.py`, `test_work_mcp_tools.py`, `test_work_settings_menu.py` plus mode health/ctl: 141 passed, 96 subtests (final offline-path rerun running).
- Windows verification: 110 passed across observation/REST/ctl suites; `ruff check .` and `npm run check:docs` passed on scoped snapshot.
- Final Linux offline path/REST/ctl rerun: 151 passed, 96 subtests. Added an offline-import regression preventing runtime_paths/port-selection dependency.
- First Linux real-backend attempt did not run tests: the scoped archive omitted scripts/run_test_group.py. Included the tracked scripts and restarted the same existing container's CI shard; this was a harness packaging error, not a product test failure.
- Windows real-backend run was stopped before completion after prolonged execution (38 progress marks); it is not counted as passed. Linux real-backend CI shard is still running in the existing test container and advancing between scenarios.
- Linux real-backend CI shard completed: 120 tests in 1138.096 seconds, OK (4 skipped). No product failures.
- Release gates passed; publish and installation follow.

# Citations

- `ciel_runtime_support/work_mode_health.py`
- `ciel_runtime_support/claude_mods/ciel-work/hooks/mode-health.js`
- `ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`
- `ciel_runtime_support/claude_mods/ciel-work/hooks/side-intake.js`
- `ciel_runtime_support/work_mcp_tools.py`
- `ciel_runtime_support/work_http_controller.py`
- `ciel_runtime_support/work_ctl.py`
- `ciel_runtime_support/work_settings_cli.py`
- `ciel_runtime_support/work_settings_menu.py`
- `ciel_runtime_support/work_web_ui.py`
- `docs/CLI-Reference.md`
