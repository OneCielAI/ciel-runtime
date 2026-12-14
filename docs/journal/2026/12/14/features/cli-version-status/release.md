---
type: Release Record
title: CLI version status release to theta and installs
timestamp: 2026-12-14
description: Linux CI parity, theta push, Publish to npm, and installs for the CLI version status bar change.
tags: [release, theta, statusline]
---

# Goal

Release [the CLI version status bar change](record.md): Linux CI parity, push to `theta`, verify Publish to npm, install to the seven targets without restarting running sessions, smoke each install.

# Linux and Python 3.10

Final tree 362d79f (`git archive HEAD`), same commands as the publish workflow, reused containers:

| Group (py311) | Result |
| --- | --- |
| router | Ran 1765, OK (skipped=2) |
| runtime | Ran 464, OK (skipped=19) |
| channel | Ran 649, OK (skipped=81) |
| unit 1/3 | Ran 1805, OK (skipped=35) |
| unit 2/3 | Ran 1921, OK (skipped=90) |
| unit 3/3 | Ran 2169, OK (skipped=76) |
| unit-real-backend | Ran 120, OK (skipped=4) |

- The first run on a0cd264 failed 4 runtime tests (`test_codex_runtime`): `-c tui.status_line` was also added to `codex exec` and to a bare app-server. Fixed in 362d79f: only launches that open the Codex TUI get it. Three of those tests now pass unchanged; the `resume` test expects the new argument.
- Python 3.10: compileall, import smoke and `test_pty_exit_status_race.py` OK. Unit 1/3: Ran 1778, with 2 errors, both `setUpClass` `FileNotFoundError: 'node'` (`test_side_ack_gate`, `test_side_wait_check`). The container has no node; the GitHub python-minimum runner does (fb9f903 publish: same shard, 1972 tests OK). The shard's file split changed with the added test file, so the node-dependent files landing in shard 1 differ from the 7bef9d4 baseline.

# Publish

- Push: `fb9f903..362d79f HEAD -> theta` (fast-forward; carries 21d9b74 router-IO journal, a0cd264 feature, 362d79f TUI-only fix).
- [Publish to npm run 49415940020](https://github.com/OneCielAI/ciel-runtime/actions/runs/49415940020): success — quality, test (router, runtime, channel, unit 1/3, 2/3, 3/3, unit-real-backend), python-minimum, publish.
- Registry `theta`: `0.2.51-theta.20261214-232508.362d79f`, gitHead `362d79fdf18bd023f77561e953fcd479005d7cb0`.

# Installs

`evidence/deploy-1214d.py` installed the published version to npm-global, HOME runtime, Celly, Grant, Prody, Betty and Poseidon. All seven installed-package smokes pass **52/52** (`evidence/installed-1214d-smoke.py`; `evidence/release-362d79f/`). The smoke adds three checks for this feature, each run against the installed files:

- the installed Ciel status line prints `claude 2.1.347` for that stdin;
- the installed Codex adapter emits `tui.status_line=["model-name", "codex-version"]` for a config with `["model-name"]`;
- the installed AGY adapter adds `--settings` with `stack_with_default:true`, and the installed command prints `agy 1.5.30`.

Local npm / HOME / Celly and Poseidon were three-way merged with no conflicts; Poseidon's local-only `work_parallel_workspace.py` was kept. No running session or router was restarted.

# QA

- Done: real CLIs show their version in the bottom bar through the launcher: Claude 2.1.347, Codex 0.177.4 (interactive and `--remote` TUI), AGY 1.5.30 ([record](record.md), screenshots). Unit tests and Linux CI parity pass; the theta Publish succeeded; seven installs are on the published version with 52/52 smokes.
- When it shows: a session started before this install keeps the old launch arguments (Codex, AGY) until it is relaunched. A running Claude session re-reads the status line script whenever it is regenerated; the launcher regenerates it at the next Claude launch on that host.
- Not changed: Kimi, Grok, Muse, ZCode (no session-only mechanism; see record).
- Not covered by a real run: AGY after sign-in (the isolated run has no Google account) and a user's own AGY `statusLine.command` (unit-tested only).
