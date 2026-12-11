---
type: task
title: Main code edits allowed and delayed slot priority preemption
description: Remove the main edit restriction and let a later higher priority take an unstarted lower priority reservation.
timestamp: 2026-12-11
tags: [work, parallel, priority, main-edit]
---

# Goal

User ordered removal of `work_workflow_main_delegates`, including its refusal and model instructions. Later higher P1–P5 priorities take a lower priority slot still in its start delay when the combined limit is full; started/starting forks continue.

# Changes

- Removed setting/menu/display and main code-edit refusal; old stored values are ignored. Planning approval hold remains unchanged.
- Managed instruction text permits main code edits; regenerated both mod text bundles.
- Host offers only its local delayed worker reservations, excluding rework/P0. Reserve and timer claims share a local queue; timer removes entry before its first asynchronous router read.
- Ledger atomically replaces an offered lower-priority unbound same-owner reservation when combined capacity is full. Displaced item remains queued; coordination and start trace are released.

# Verification in progress

- Regression: 312 tests, 0 failures/errors, 32 skipped (`.local/main-edit-preemption-tests.log`).
- Store total/preemption tests: 11 passed.
- MCP reserve-next preemption test: passed; verifies coordination cleanup and displaced item still runnable.
- Mod harness plain and reserve/timer race: offered `[L9]`, low timer spawns none, high timer spawns one.
- Base register.js comparison: offers no delayed lease; race starts the low fork. Base main-edit scenario refuses; changed version allows.

- Mod suites: ciel-work 129/129 (three restriction tests replaced by one allow test), ciel-work-gate 7/7, `claude plugin validate` passed, ruff clean.

# Real-launcher E2E (isolated config, loopback stub, `evidence/e2e-run1`)

Driver `evidence/preemption-cli-e2e.py`: total limit 1, start delays P5 180 s and P1 3 s. A P5 leaf is reserved first; then a P1 leaf is released.

- t=18.7 s: the P5 lease is reserved with no host (still in its start delay). The P1 leaf is released.
- t=19.2 s: the P1 lease holds the only slot, and the P5 lease is gone.
- t=23.7 s: the P1 fork's first model request.
- At hold (t=203.8 s, past the P5 timer at about 198.7 s), no fork request for the P5 item.
- Checks: `low_reserved_unbound`, `higher_took_slot`, `p1_actually_requested`, `p5_never_started` and `setting_removed` are all true.
- Web console (`evidence/web-preempted-p1-running.png`): P1 lane "1 running", P5 lane "full (1 ready)", "P1–P5 1/1 slots".
- `guard_unchanged` is false: `~/.claude.json` changed during the run. The scratch path is absent from both `~/.claude.json` and `~/.claude/settings.json`, and `settings.json` was last modified before the run. The change comes from this live Claude session's own writes, not from the E2E.

- Linux (`ciel-runtime-test-py311`, HEAD plus 18 changed files): unit 5951, router 1757, channel 649 and runtime 460 tests, all OK.

# QA / release

Code QA passed. The release and install verification is recorded in `release.md`.
