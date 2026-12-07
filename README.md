<div align="center">

# Ciel Runtime

**Run the coding agent you want on the model provider you choose.**

Ciel Runtime is a cross-platform launcher, local protocol router, and workspace
control plane for Claude Code, Codex, Codex App Server, the Codex desktop app, AGY, Grok Build, ZCode, and
compatible AI coding-agent CLIs.

[![npm](https://img.shields.io/npm/v/@one-ciel-ai/ciel-runtime?label=npm)](https://www.npmjs.com/package/@one-ciel-ai/ciel-runtime)
[![CI](https://github.com/OneCielAI/ciel-runtime/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OneCielAI/ciel-runtime/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Node.js 18+](https://img.shields.io/badge/node-%3E%3D18-339933?logo=node.js&logoColor=white)](package.json)
[![Python 3.10+](https://img.shields.io/badge/python-%3E%3D3.10-3776AB?logo=python&logoColor=white)](docs/Installation.md)

[Install](#install) · [Quickstart](#quickstart) · [Capabilities](#what-ciel-runtime-does) · [Providers](docs/Providers.md) · [Remote Bridge](docs/Remote-Bridge.md) · [CLI reference](docs/CLI-Reference.md) · [Changelog](CHANGELOG.md)

</div>

## Why Ciel Runtime

Coding-agent CLIs and model APIs do not all speak the same protocol. Ciel
Runtime keeps the native CLI experience while handling provider selection,
protocol translation, model metadata, workspace context, message delivery, and
operational telemetry in one local runtime.

Use it when you need to:

- run multiple coding-agent CLIs without maintaining separate provider setups;
- connect Anthropic, OpenAI-compatible, Ollama, and provider-specific APIs;
- keep tools, thinking, streaming, and context behavior intact across protocol boundaries;
- synchronize project-scoped instructions and memory before every launch;
- deliver external messages to active sessions and export transcript deltas;
- audit routed token usage without storing prompts or provider credentials.

## Install

```sh
npm install -g @one-ciel-ai/ciel-runtime
```

The package installs three commands:

| Command | Purpose |
|---|---|
| `ciel-runtime` / `cielrt` | Configure and launch an agent runtime |
| `ciel-runtimectl` | Inspect and change providers, models, memory, events, and router settings |
| `ciel-runtime-stop` | Stop the managed local router |

Requirements: Node.js 18 or newer, Python 3.10 or newer, and at least one
supported coding-agent CLI or provider credential. Set `CIEL_RUNTIME_PYTHON` to
select a specific Python executable. A Python older than the pinned 3.14.10 (or
none at all) is replaced automatically, sha256-checked against the package: the
official python.org runtime on Windows, python-build-standalone on Linux and
macOS. See the [installation guide](docs/Installation.md)
for shell installers, unattended setup, and diagnostics.

## Quickstart

Start the interactive setup and launch Claude Code:

```sh
ciel-runtime
```

Or configure a provider explicitly:

```sh
ciel-runtimectl provider openrouter
ciel-runtimectl set-api-key openrouter YOUR_API_KEY
ciel-runtimectl model MODEL_ID
ciel-runtime
```

Launch another runtime while preserving its remaining CLI arguments:

```sh
ciel-runtime codex
ciel-runtime agy
ciel-runtime grok
ciel-runtime zcode
ciel-runtime muse
ciel-runtime --ca-runtime codex-app-server
ciel-runtime codex-desktop      # Windows Codex desktop app, see docs/Codex-Desktop.md
ciel-runtime codex-remote       # Codex TUI attached (--remote) to a routed app-server, see docs/Codex-Remote.md
```

Check the effective configuration and upstream compatibility:

```sh
ciel-runtimectl status
ciel-runtimectl models
ciel-runtimectl test
```

## What Ciel Runtime does

| Capability | What it provides |
|---|---|
| Runtime launch | Claude Code, Codex, Codex App Server, the Codex desktop app, AGY, Grok Build, ZCode, and Muse Code from one entrypoint |
| Provider routing | Native connections where supported; otherwise a loopback HTTP router with provider-owned endpoint and authentication rules |
| Remote Runtime Bridge | One authenticated OpenAI/Anthropic-compatible network endpoint with per-request provider/model routing, protocol projection, Router-host OAuth, and isolated request keys where allowed |
| Protocol adaptation | Anthropic Messages, OpenAI Chat, OpenAI Responses, Ollama Chat, tool calls, thinking blocks, and SSE streams |
| Model control | Provider catalogs, context/output limits, reasoning effort, sampling options, API-key rotation, and rate-limit handling |
| Workspace context | Remote instructions plus atomic, workspace-scoped OKF/Markdown/JSON/YAML/TOML/text memory trees |
| External channels | Web Chat and explicit event delivery to live terminal sessions with runtime-specific submission policies |
| Transcript delivery | Incremental CloudEvent webhooks with durable cursors around normal turns and compaction boundaries |
| Usage observability | Workspace SQLite ledger, authenticated events/SSE/snapshots, outbound delivery, daily audits, and legacy JSONL backfill |
| Recovery | Invalid replay repair, repeated-tool protection, context compaction, Windows ConPTY Unicode handling, and launch-state isolation |

## Runtimes and providers

Ciel separates the **runtime** (the coding-agent CLI) from the **provider** (the
model API). A runtime/provider pair can use one of four launch modes:

```text
native  -> the CLI connects directly to its supported provider endpoint
routed  -> the CLI connects to Ciel's loopback router, which adapts the wire protocol
router  -> Ciel runs only the local router for a loopback client
bridge  -> Ciel Router and the agent CLI run on separate networked machines
```

Dedicated adapters cover Anthropic, Ollama and Ollama Cloud, DeepSeek, OpenCode
Console/Go, Kimi, Z.AI, Alibaba Model Studio, xAI, OpenRouter, TaBiAI, Fireworks,
NVIDIA NIM, vLLM, SGLang, and LM Studio. A declarative catalog adds other
OpenAI-compatible services and private gateways. The authoritative list,
endpoint rules, and model constraints are in [Providers](docs/Providers.md).

The router binds to `127.0.0.1` by default. Remote Bridge is an explicit mode
and requires its dedicated bearer token for non-loopback bridge endpoint
requests. It can present Chat Completions, Responses, or Anthropic Messages to
a remote client while selecting a compatible upstream provider protocol.
Router-managed OAuth credentials such as GitHub Copilot stay on the Router
host. See [Remote Runtime Bridge](docs/Remote-Bridge.md).

## Workspace context and memory

Remote Instructions can download the native instruction file used by the
selected CLI. Remote Memory can independently download a manifest-defined tree
into `<workspace>/.ciel/memory` before launch.

- Every file is staged and validated before the prior tree is replaced.
- Paths are constrained to the active workspace.
- Memory pointers are projected as workspace-relative paths so projects remain portable.
- The memory index guidance stays at the end of native and routed system context.

See [Remote Memory](docs/Remote-Memory.md) and [Configuration](docs/Configuration.md).

## Events, transcripts, and usage

Ciel's router exposes separate interfaces for inbound work and outbound
observability:

- external events, Web Chat, and Ciel MCP inputs use Claude Code's authenticated
  session socket by default while an interactive Claude session is active, with
  Windows named-pipe and Unix AF_UNIX support;
- transcript webhooks emit only new deltas and retain a retry cursor;
- routed token usage is stored per workspace without prompt or credential bodies;
- authenticated consumers can read immutable usage events, resume an SSE stream,
  or request a time-range snapshot;
- outbound usage delivery retries with stable event IDs and emits periodic audit snapshots.

Native/direct CLI traffic that bypasses the Ciel router is outside the usage
collector's visibility. See [Usage observability](docs/usage-observability.md),
[MCP and channels](docs/MCP-Channels.md), and the [CLI reference](docs/CLI-Reference.md).

## Configuration

Configuration is stored under `~/.config/ciel-runtime/` on macOS/Linux and
`%APPDATA%\ciel-runtime\` on Windows. Workspace-owned state is isolated by the
resolved launch workspace. Override the global configuration directory with
`CIEL_RUNTIME_CONFIG_DIR`.

Common commands:

```sh
ciel-runtimectl provider [NAME]
ciel-runtimectl models [PROVIDER]
ciel-runtimectl model MODEL_ID
ciel-runtimectl zai-oauth login --profile coding-plan
ciel-runtimectl status
ciel-runtimectl remote-memory
ciel-runtimectl transcript-events
ciel-runtimectl usage-events
```

Failed SSE side receipts can be discarded in one step from every surface:
`/work-mode discard-failed [category]` in a Claude session (no model turn), the
launcher menu (side settings → *Discard failed side receipts*), the web console
Side view, `POST /ca/work/api/v1/side/discard-failed`, or
`ciel-runtimectl side discard-failed [CATEGORY] --session S --confirm` (also
`ciel-runtimectl work side-discard-failed`).
Discarded receipts are never retried or forwarded to main and stay for audit.

From a routed workspace, `ciel-runtimectl restart-router --reason "MCP not responding"`
restarts only the local router owned by its registered launcher, even if the
router's HTTP interface is unresponsive. It does not restart the CLI or its
forks. Live streams may be interrupted briefly. The command refuses uncertain
ownership, and reports success only after a replacement passes health checks.

Use the [CLI reference](docs/CLI-Reference.md) for every command and
[Configuration](docs/Configuration.md) for files, environment variables, and
security boundaries.

## Releases

Stable releases are published from `main`:

```sh
npm install -g @one-ciel-ai/ciel-runtime@latest
```

Nightly builds are published from `nightly` for pre-release validation:

```sh
npm install -g @one-ciel-ai/ciel-runtime@nightly
```

Experimental beta builds are published from `beta` and opt in separately:

```sh
npm install -g @one-ciel-ai/ciel-runtime@beta
```

Automatic updates stay on the installed channel: beta follows only `beta`,
nightly only `nightly`, and stable only `latest`. A failed lookup or a candidate
from another channel is never a reason to switch channels. These commands are
explicit install/channel choices; they do not restart an existing session.

Installs made before 2026-10-03 use the former package name
`@oneciel-ai/ciel-runtime`, which no longer receives builds. Remove it once
before installing the new name (both provide the `ciel-runtime` command):

```sh
npm uninstall -g @oneciel-ai/ciel-runtime
npm install -g @one-ciel-ai/ciel-runtime@nightly
```

See [CHANGELOG.md](CHANGELOG.md) for grouped release notes and the complete
commit ledger included in each stable release.

## Documentation

| Topic | Guide |
|---|---|
| Install and unattended setup | [Installation](docs/Installation.md) · [Setup modes](docs/install.md) |
| Commands and settings | [CLI reference](docs/CLI-Reference.md) · [Configuration](docs/Configuration.md) |
| Providers and model routing | [Providers](docs/Providers.md) · [Router](docs/Router.md) · [Remote Bridge](docs/Remote-Bridge.md) |
| Runtime design | [Architecture](docs/Architecture.md) · [Module map](docs/Module-Map.md) |
| Memory and messaging | [Remote Memory](docs/Remote-Memory.md) · [Remote Provision](docs/Remote-Provision.md) · [MCP and channels](docs/MCP-Channels.md) |
| Operations | [Observability](docs/Observability.md) · [Usage observability](docs/usage-observability.md) |
| Verification | [Test suite](docs/Test-Suite.md) |

## Development

```sh
npm test
npm run lint
npm run check:docs
npm pack --dry-run
```

`npm test` compiles the Python entrypoints and runs the unit, router, channel,
and runtime test groups. CI additionally checks Python 3.10 compatibility,
documentation links and release metadata, lint, and the npm package contents.

## Security

- Keep provider and consumer API keys out of source control and shell history.
- Keep the router on loopback unless authenticated external access is required.
- Treat traces, transcripts, event payloads, and usage metadata as sensitive.
- Review Tool Guard policy before granting an agent destructive capabilities.

Report security issues privately to the maintainers; do not open a public issue
containing credentials, private prompts, or request traces.

## License

MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
