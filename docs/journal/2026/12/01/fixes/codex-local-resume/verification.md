---
type: verification
title: Preserve the provider of a local Codex resume
description: Evidence for same-thread resume through the local Responses router.
tags: [codex, resume, windows, routing]
timestamp: 2026-12-01T18:34:00Z
---

# Reproduction

The affected thread's rollout and read-only SQLite lookup both record `openai`. The plain managed TUI launch previously emitted `model_provider="ciel-runtime"`. Native Codex TUI 0.172.0 reproduced the exact bootstrap error (`-32600`); the separate npm binary reports version 0.158.0, so its presence does not identify the failing binary.

# Fix

For a mapped explicit resume of an `openai` thread through the loopback HTTP Responses router, keep `openai`, set the local `openai_base_url`, and let an exact read-only SQLite lookup locate the original thread. The child gets a temporary Codex home with only the router placeholder login, not the native `auth.json`. Do not apply this projection to native launches, direct gateways, or non-loopback router addresses.

# Evidence

- RED: launcher regression test fails for explicit ID, picker, and `--continue` on the previous argv.
- Native Windows TUI (0.172.0), isolated profile and stub: RED rejects the provider change; GREEN displays `RESUME-STUB-OK`. The stub requires the placeholder key and rejects other credentials; every captured POST matched its expected stub key. The original rollout grew from 87,036 to 103,214 bytes and the same thread remained `openai`.
- Windows and existing Linux Python 3.10/3.11 containers: 205 tests per platform, 13 skipped each, no failures.
- The built-in provider attempts WebSocket before falling back to HTTP; the stub run observed that fallback. The built-in retry/transport policy is not configurable via a custom `model_providers.openai` table.

# Sources

- [Codex 0.172.0 built-in provider merging](https://github.com/openai/codex/blob/rust-v0.172.0/codex-rs/model-provider-info/src/lib.rs)
- [Codex 0.172.0 TUI authentication](https://github.com/openai/codex/blob/rust-v0.172.0/codex-rs/tui/src/lib.rs)
