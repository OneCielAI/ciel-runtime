---
type: Implementation Record
title: Codex MCP statusline provider showing the Ciel Runtime version
timestamp: 2026-12-15
description: Replace the Codex footer with an official MCP statusline provider that shows the core thread fields and `ciel-runtime <installed VERSION>`.
tags: [statusline, codex, mcp, version, theta]
---

# Goal

Part of [the runtime-version correction](record.md), Codex only. User decision: replace the Codex footer with a custom statusline that shows `ciel-runtime <installed runtime_constants.VERSION>`; built-in items such as Git are not kept.

- New stdio MCP server `ciel_runtime_support/codex_runtime_statusline.py` implementing the Codex rust-v0.177.4 statusline provider protocol, plus a launch-argument builder, with stand-alone tests.
- A user's own MCP provider selection is never overwritten. A Codex without the provider API (0.158 checked) keeps its current footer and gets no new settings.
- Main owns `cli_version_status.py`, `runtime_adapters.py`, `runtime_launch.py`, `statusline_script.py` and their tests: this work does not edit them and reports the wiring points instead.
- Verify on a real Codex 0.177.4 TUI with a temporary `CODEX_HOME` and a stub upstream (no real credentials).

# Sources checked

| Fact | Source |
| --- | --- |
| Tool advertises one `_meta["openai/ui"].entrypoints` `{type:"statusline", resourceUri:"ui://..."}`; a second valid entry hides the tool | `codex-rs/tui/src/statusline_provider/descriptor.rs` (rust-v0.177.4) |
| Read = `resources/read` with the snapshot in `_meta["com.openai/codex-statusline-state"]`; reply must be one text content, same URI, `application/json` | `statusline_provider.rs`, `chatwidget/statusline_reader/resource.rs` |
| Snapshot fields (`thread.model.display_name/reasoning_level`, `thread.workspace.cwd`, `thread.usage.context.used_percentage`, `thread.agent.state`, `thread.name`) | `chatwidget/statusline_state.rs`, `statusline_state/usage.rs`, bundled skill `references/statusline.d.ts` |
| UI tree: `row` needs `gap`; `rowGap`/`wrap`; `text.props.color` takes `status-*`; 64 KiB / 256 nodes / depth 16 / 16 KiB text | `ui_tree.rs`, `ui_tree/decode.rs`, `ui_tree/theme.rs`, bundled `SKILL.md` |
| `tui.status_line_provider` = `"default"` or `{server, tool}`; ignored in project layers; honored from user, profile, system, session flags | `config/src/types.rs`, `config/src/config_layer_source.rs`, `config/src/loader/mod.rs` |
| Provider lookup refuses a server a project layer defines; session `-c mcp_servers.*` is fine | `statusline_provider.rs` `resolve` |
| Feature key `tui_extensions_statusline`, default off | `features/src/lib.rs` |
| Version floor: `rowGap` first in `ui_tree.rs` at rust-v0.177.3; provider/reader/snapshot/tree files identical at 0.177.3 and 0.177.4; installed 0.158.0 binary has no `com.openai/codex-statusline-state` string | GitHub raw files at tags 0.171.0, 0.172.0, 0.174.0, 0.175.0, 0.177.3, 0.177.4; byte search of installed binaries |

# Implementation (uncommitted)

- `ciel_runtime_support/codex_runtime_statusline.py`: stdlib-only MCP server (server `ciel-runtime-statusline`, tool `statusline`, URI `ui://ciel-runtime-statusline/footer`). Each read renders a wrapping row: model + reasoning, cwd (home as `~`), `Context N% used`, run state, thread name, `ciel-runtime <VERSION>`; absent fields are omitted. VERSION is read from `runtime_constants.py` beside the script on every read. Replies are written as bytes ending in `\n`.
- `ciel_runtime_support/codex_runtime_statusline_launch.py`: `codex_runtime_statusline_args(passthrough, codex_version, env=None, *, tui_command=None, python=None)` returns four `-c` overrides (`features.tui_extensions_statusline`, `mcp_servers.ciel-runtime-statusline.command/args`, `tui.status_line_provider`) or `[]` for: non-TUI subcommands, Codex below 0.177.3 or unknown, an existing CLI/user/selected-profile/system MCP provider selection, or a CLI registration of the same server name. No file is written. An explicit `"default"` selection is replaced (user decision: replace the footer).
- `tests/test_codex_runtime_statusline.py`: 19 stand-alone tests.

# Wiring left to main (files not edited here)

- `runtime_adapters.CodexRuntimeAdapter.build_command`: where `codex_version_status_args(list(spec.passthrough), self.environment, spec.cwd)` is added, use `codex_runtime_statusline_args(list(spec.passthrough), codex_current_version(executable), self.environment)`.
- `runtime_launch` codex-remote branch (the `REMOTE_TUI_LAUNCH_MODE` check that now adds `codex_version_status_args(..., tui_command="")`): use `codex_runtime_statusline_args(list(passthrough), codex_current_version(codex), env, tui_command="")`. `remote_tui_command` forwards all four keys (only `approval_policy`, `sandbox_mode` are server-only).

# QA

All on this host, 2026-12-15. Evidence in `evidence/codex-provider/`.

| Check | Result | Evidence |
| --- | --- | --- |
| Stand-alone tests, Windows Python 3.11 / 3.10, Linux container Python 3.10 | 19/19 OK each | `unit-tests.txt`, `unit-tests-py310.txt`, `unit-tests-linux-py310.txt` |
| ruff, compileall on the new files | pass | command output |
| Codex 0.177.4 TUI, temp `CODEX_HOME`, stub model provider, args from the helper with the probed version, provider run from the repo file | footer `stub-model · ~\…\ws · ready · ciel-runtime 0.2.51` | `run-1-0.177.4/screen-start.txt`, `codex-statusline-start.png` |
| Final build, one turn against the stub | `stub-model · ~\…\ws · Context 0% used · ready · hello · ciel-runtime 0.2.51-theta.e2e.first` | `run-6-0.177.4-final/screen-turn.txt`, `codex-statusline-turn.png` |
| Stamped VERSION changed in place mid-session (scratch copy of the provider) | `0.2.51-theta.e2e.first` → `0.2.51-theta.e2e.second` in the same session; found 3 s after the rewrite (runs 3 and 6) | `run-6-0.177.4-final/screen-updated.txt`, `codex-statusline-updated.png` |
| `codex app-server --listen ws://` + `--remote` TUI with the same args | footer shows `ciel-runtime 0.2.51`, then `Context 0% used` after a turn | `run-4-0.177.4-remote/` |
| Codex 0.158.0 | helper returns `[]`; its own footer `stub-model default · ~\…\ws` | `run-5-0.158-legacy/` |
| Live `~/.codex/config.toml`, `~/.codex/auth.json`, `~/.claude/settings.json` | sha256 unchanged in every run | `summary.json` `live_changed: []` |
| Startup warnings (F2) | 1/2: project-local config under `C:\Users\djlov\.codex` disabled (untrusted parent of the scratch tree); 2/2: `-c` override requires embedded mode (also seen before this change in the 12-14 record). Neither concerns the provider. | `run-6-0.177.4-final/screen-start-after-1-f2.txt`, `screen-start-after-2-right.txt` |

Not covered: the real Ciel launcher path (main has not wired the helper yet); the `working`/`thinking` run states (the stub turn finishes in under a second, so every capture shows `ready`). Run 2 failed only because the driver's scratch-copy path rewrite missed, so the provider read the repo VERSION; fixed for runs 3 and 6. Not committed, not pushed, nothing installed.
