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
