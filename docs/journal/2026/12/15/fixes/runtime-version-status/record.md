---
type: Correction Record
title: Display Ciel Runtime version instead of CLI versions
timestamp: 2026-12-15
description: Correct the prior interpretation of the status-bar request; every target should display the Ciel Runtime package version, not Claude/Codex/AGY versions.
tags: [statusline, version, correction, theta]
---

# Goal

User correction: "claude 버전을 넣으라는게 아니고 ciel runtime.의 버전을 표시하라고". Replace the mistaken CLI-version labels with `ciel-runtime <full installed version>` in Claude, Codex and AGY status bars. Acknowledge the previous implementation was based on the wrong interpretation.

# Design

- Claude: generated Ciel statusline reads the bound installed package's runtime_constants.py VERSION text on every execution. The publisher stamps the full theta version there. CLI stdin `version` is ignored.
- AGY: status command reads runtime_constants.py beside itself; preserves a prior user command and stacks with the default as before. CLI stdin `version` is ignored.
- Codex: official 0.177.4 MCP statusline provider replaces native statusline rather than appending. The user explicitly chose replacement (with model/cwd, not all native Git fields preserved). Implemented as a session-only MCP provider (`codex_runtime_statusline.py`, `codex_runtime_statusline_launch.py`), wired into the Codex adapter and the codex-remote app-server; minimum Codex 0.177.3. Do not use provider/model/thread identity hacks. Older Codex without the feature must not receive unsupported settings.

# QA

Real CLIs through the real Ciel launcher (isolated: stub upstream, TEMP config, `CIEL_RUNTIME_TEST_ISOLATED=1`, inherited CIEL_RUNTIME_*/CLAUDE*/ANTHROPIC_*/CODEX_*/OPENAI_* removed; live profile hashes unchanged):

| Surface | CLI | Bottom bar | Evidence |
| --- | --- | --- | --- |
| Claude | 2.1.347 | `[stub-model (vllm)] ws \| ciel-runtime 0.2.51 \| SSE gate on: open` | `evidence/claude-agy/claude-statusbar.png` |
| AGY | 1.5.30 | `ciel-runtime 0.2.51` under AGY's own line | `evidence/claude-agy/agy-statusbar.png` |
| Codex | 0.177.4 | `… · ready · ciel-runtime 0.2.51` | `evidence/launcher-codex/codex-screen.txt` |
| Codex `--remote` | 0.177.4 | `stub-model (vLLM) medium · …\ws · ready · ciel-runtime 0.2.51` | `evidence/launcher-codex/codex-remote-statusbar.png` |

The working tree's VERSION is `0.2.51`; a published build shows the stamped full theta version. Codex provider runs outside the launcher (`evidence/codex-provider/`): a changed VERSION shows in the same session within 3 s; Codex 0.158.0 keeps its own footer with no added arguments. Tests: status line, AGY command, Codex provider (19), Codex runtime suites pass on Windows.

Not verified: Codex `working`/`thinking` states (the stub answers in under a second). A user's AGY `statusLine.command` is unit-tested only.

# Release

- Linux parity on 7623312: router 1765, runtime 483, channel 649, unit 1/3 1799, 2/3 1923, 3/3 2169, unit-real-backend 121 — all OK. The first run (309dbef) failed 17 `test_work_breakdown_statusline` cases: in a plain session the version line came before the `[work]` rows. 7623312 keeps the `[work]` rows first and prints the version after them; a new test checks that line. Python 3.10: compile, import, pty race OK; unit 1/3 has only the two node-missing `setUpClass` errors (container without node).
- Push `946f7cc..7623312` to theta; [Publish to npm run 49504269611](https://github.com/OneCielAI/ciel-runtime/actions/runs/49504269611) success (10 jobs); registry theta `0.2.51-theta.20261215-092511.7623312`.
- `evidence/deploy-1214f.py` installed it to eight paths (npm-global, HOME runtime, Celly, Grant, Prody, Betty, Poseidon workspace, Poseidon `AppData/Roaming/npm`). All eight installed-package smokes **54/54** (`evidence/release-7623312/`), including `claude_statusline_runtime_version`, `codex_runtime_statusline`, `agy_runtime_version_status_line`. Merges kept the same local-only files as the previous release. No session or router restarted.
- From the installed npm-global package: the Claude status line, the AGY command and the Codex provider each print `ciel-runtime 0.2.51-theta.20261215-092511.7623312`.

# QA result

Done: the three CLIs show the Ciel Runtime version (real TUIs through the real launcher; installed package prints the full published version). A running session shows it once it is relaunched (Codex/AGY take launch arguments; Claude regenerates its status line script on the next Ciel launch). Codex below 0.177.3 keeps its own footer. Not verified: Codex working/thinking states on screen.
