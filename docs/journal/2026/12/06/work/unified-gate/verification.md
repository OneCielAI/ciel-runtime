---
type: verification-record
title: Unified gate checker local verification
description: Isolated real-launcher, settings surface and regression evidence for the unified idle gate checker before release.
timestamp: 2026-12-06T08:10:00Z
tags: [work, gate-check, verification, e2e]
---

# Real launcher (isolated, loopback stub, no real credentials)

Driver: `.resume-scratch/unified-gate-cli-e2e.py` (derived from the earlier triple-role driver). Inherited `CIEL_RUNTIME_*`, `CLAUDE*`, `ANTHROPIC_*`, `OPENAI_*` and `CODEX_*` variables are removed; `CIEL_RUNTIME_TEST_ISOLATED=1`; config and Claude config directories are under a TEMP scratch directory; the upstream is a loopback stub with a fixture key.

Observed in three separate runs:

- The native fresh gate checker (registered type `ciel-work:gate-checker-fresh`) called `work_side_investigation(unified=true)` with `page`, `report` and `finish` through the separate fork-gate plugin, then answered.
- The receipt reached `processed` with action `answer`.
- `report-page` returned the one manifest item with its finding and evidence, `finished: true`, `cancelled: false`, `next_offset: null`.
- Only the `gate_check` role reached the model stub; no `turn_investigation` role request was observed.

Run results are in `.resume-scratch/unified-native-evidence/result.json` and `.resume-scratch/unified-native-mod-settings/stdout.json` (local scratch, not committed).

# Settings surfaces

- Web console (isolated router): the row "Idle gate checker interval (min, default 10, 0 = off)" was changed to 12 and applied; REST `GET /ca/work/api/v1/settings` then returned `work_gate_check_minutes = 12`. The separate legacy idle reminder row and investigator scope row are no longer projected. Screenshot: [settings-web.png](settings-web.png).
- Mod (real CLI `/work-mode settings`): the same row is listed on settings page 6/8 of the Work & SSE pane. The terminal bytes were rendered with xterm.js for the screenshot: [settings-mod-terminal.png](settings-mod-terminal.png). The row is truncated by the pane width in that capture; the stored value is shown by the REST read above.
- The side actor model label now names SSE and the gate checker only.

# Guard observation

The first two real-launcher runs reported the hashes of `~/.claude/settings.json` and `~/.claude.json` unchanged. The third run reported a change: `~/.claude.json` mtime 02:06:23 local, inside the run window (launch observed 02:05:56). The home file contains no project entry for the scratch workspace, and the scratch Claude config file exists. Other live Claude sessions were running at the time. Which process wrote the home file is not established.

# Automated regression

- Windows: targeted Python groups for gate, settings, board store and side mod passed (latest: 206 tests and 118 subtests; side mod and ctl parity 128 tests and 89 subtests).
- Linux reusable container `ciel-runtime-test-py311`: targeted unified-gate/settings/board groups 166 tests and 118 subtests passed. Full CI-equivalent run is recorded in [log.md](log.md) when it completes.
- `claude plugin validate`: ciel-work and ciel-work-gate passed (existing missing-icon directory warning only).
- `claude plugin test`: ciel-work 117 passed 0 failed; ciel-work-gate 3 passed 0 failed.
