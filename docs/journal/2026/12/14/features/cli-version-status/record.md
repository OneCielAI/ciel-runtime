---
type: Implementation Record
title: CLI versions in bottom status bars
timestamp: 2026-12-14
description: Show the running Claude, Codex and AGY CLI versions in their bottom status bars and release to theta.
tags: [statusline, claude, codex, agy, theta]
---

# Goal

Each launched CLI shows its own running version in its bottom status bar (request: "claude, codex, agy등 현재 버전을 화면 하단 상태바에 표기"), keeping what the bar showed before, then a new theta release installed to the seven targets.

# Supported mechanism per CLI (sources)

| CLI | Mechanism | Source |
| --- | --- | --- |
| Claude Code | Status line command gets `version` (Claude Code version) on stdin | code.claude.com/docs/en/statusline, "Available data" |
| Codex | Built-in status line item `codex-version` (renders `CODEX_CLI_VERSION`) in `tui.status_line`; default items `model-with-reasoning, current-dir, thread-name` | openai/codex `codex-rs/tui/src/bottom_pane/status_line_setup.rs`, `chatwidget.rs` `DEFAULT_STATUS_LINE_ITEMS`, `chatwidget/status_surfaces.rs` `configured_status_line_items` at tags rust-v0.158.0 and rust-v0.177.4 |
| AGY | `statusLine` command gets `version` on stdin; `stack_with_default:true` keeps the built-in line; `--settings` overrides settings.json keys for the session only, never saved | antigravity.google docs/cli/statusline.md, docs/settings.md, docs/cli/reference.md; `agy --help` 1.5.30 |
| Kimi, Grok, Muse, ZCode | Not changed. Kimi's `[status_line].command` (has `version`) lives only in `tui.toml` with no session flag; Grok's documented command payload has no version field and installed 1.0.5 shows no such feature; Muse `/hud` fields have no version and no documented HUD key for `-c`; ZCode's line is fixed in source | Read-only check of official docs and installed binaries (subagent report, 2026-12-14) |

# Implementation (commit a0cd264)

- `statusline_script.py`: `cli_version_status_text` prints `claude <version>` as the second segment of the Ciel line; a plain `claude` session (not routed by Ciel) prints only that segment plus the existing `[work]` row.
- `cli_version_status.py`:
  - `codex_version_status_args` reads `tui.status_line` from the nearest project `.codex/config.toml`, else `CODEX_HOME/config.toml`, else Codex defaults, and appends `codex-version` as `-c tui.status_line=[...]`. Only for launches that open the Codex TUI: no subcommand, `resume`, `fork` (`codex --help` 0.177.4), and the app-server that feeds a `--remote` TUI (launch mode `codex-remote-router`). `exec`, `review`, a bare app-server and other subcommands get nothing. Nothing is added when the list already has it or the command line sets `tui.status_line`.
  - `agy_version_status_args` returns `--settings {"statusLine":{...,"stack_with_default":true}}` for interactive launches only (not for `--print`, `--settings` or any AGY subcommand). When the user's AGY settings have an enabled `statusLine.command`, that command runs first and keeps its output and its `stack_with_default`.
- `cli_version_status_command.py`: the AGY status command; prints `agy <version>` from AGY's stdin JSON.
- Wiring: `CodexRuntimeAdapter`, `AgyRuntimeAdapter` (`runtime_adapters.py`), and the codex-remote / app-server `config_args` (`runtime_launch.py`), which `remote_tui_command` passes to the `--remote` TUI.
- `agy_cli.AGY_SUBCOMMAND_NAMES`: every subcommand `agy --help` 1.5.30 lists.

# QA

## Real CLIs through the real launcher (isolated)

`evidence/e2e_version_status.py`: local stub upstream, provider `vllm` with a dummy key (AGY uses its own provider `agy` with an empty USERPROFILE, so no sign-in is reused), TEMP/TMP and config under one scratch root, `CIEL_RUNTIME_TEST_ISOLATED=1`, own `CLAUDE_CONFIG_DIR` / `CODEX_HOME`, every inherited `CIEL_RUNTIME_*` / `CLAUDE*` / `ANTHROPIC_*` / `CODEX_*` / `OPENAI_*` removed. Each runtime in its own conhost; `console_reader.py` reads the screen; `shot_hwnd.ps1` saves a PrintWindow screenshot.

| Runtime | CLI | Bottom bar (screen text) | Screenshot |
| --- | --- | --- | --- |
| claude | claude.exe 2.1.347 | `[stub-model (vllm)] ws \| claude 2.1.347 \| SSE gate on: open` | `run-1/claude-statusbar.png` |
| codex | codex.exe 0.177.4 | `stub-model (vLLM) medium · …\codex\ws · 0.177.4` | `run-1-codex/codex-statusbar.png` |
| codex-remote | codex.exe 0.177.4 (`--remote` TUI) | `stub-model (vLLM) medium · …\codex-remote\ws · 0.177.4` | `run-5-codex-remote/codex-remote-statusbar.png` |
| agy | agy 1.5.30 | AGY's own line (`Gemini 4 Neon · high`) with `agy 1.5.30` below it, on the first-run color-scheme screen | `run-4/agy-statusbar.png` |

- Codex baseline (fb9f903, same driver): bottom line `stub-model (vLLM) medium · …\codex\ws` with no version (`run-2-codex-baseline`). Both builds show the same two startup warnings: project-local config not trusted, and "Running without the shared background server: a command-line configuration override (-c, --enable, or --disable)". The baseline already passes other `-c` overrides, so the second warning is not new with this change.
- Live profile: hashes of `~/.claude/settings.json`, `~/.claude.json`, `~/.codex/config.toml`, AGY `settings.json` and `AppData/Local/ciel-runtime/bin/*` before and after each run. Unchanged except `~/.claude.json` in two runs (codex-only and codex+agy), where the key-level diff names only `/promptQueueUseCount`. Neither run started a Claude CLI, and the E2E Claude run used its own `CLAUDE_CONFIG_DIR` and left the file unchanged. Which live process wrote the counter was not traced; the live Claude sessions on this host are the inferred writer, not a proven one.
- Not covered: AGY after sign-in (the isolated run has no Google account, so the TUI stops at first-run setup; the status line already runs there). A user's own AGY `statusLine.command` is covered by unit tests only.

## Tests

- New `tests/test_cli_version_status.py` (10), plus `tests/test_statusline.py` (18, three new) and `tests/test_agy_runtime.py` (7, argv assertion updated for `--settings`).
- Windows: `test_architecture_contracts` 261 OK (skipped 42), `test_codex_app_server` 10, `test_codex_app_server_session` 44, `test_codex_launch_configuration` 18, `test_channel_injection_architecture` 4, `test_work_breakdown_statusline` 22, all OK; compileall, ruff, check:docs, import smoke OK.
- Linux / Python 3.10, publish and installs: see [release](release.md).
