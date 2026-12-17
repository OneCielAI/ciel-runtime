---
type: implementation-journal
title: Ollama 1214 and discovered thinking support
description: Register the 1214 snapshot and consume model-scoped public thinking contracts through actual request paths.
timestamp: 2026-12-16
tags: [ollama-cloud, reasoning, verification, release]
---

# Goal

User requested updating and deploying support for deepseek-v4.1-flash:1214-cloud. Add offline registration without changing selected models; parse /api/show thinking values/default and use them instead of guessed architecture rules when available. Preserve context budgets and explicit user choices. Verify actual CLI/router wire behavior with fake upstream; no real credentials or paid generation, no live session restart.

# Evidence

Public /api/show for 1214, 1017 and untagged V4.1 Flash reports architecture deepseek_v41, context 1048576, completion/thinking/tools/vision and thinking values [false, low, high, max], default high. Other public models have boolean-only, mixed boolean/levels, or always-on contracts, so parsing must distinguish booleans from strings. [Public API observations](../../diagnostics/ollama-deepseek-v41-1214/record.md).

# QA

- Windows Ollama regression run: 90 tests and 13 subtests passed before the image projection fix. See the final Linux run and publication status in the release record when available.
- Isolated real CLI and router with a fixture upstream: CLI listed and selected `deepseek-v4.1-flash:1214-cloud` as `deepseek-v4.1-flash:1214`, and discovered 1,048,576 tokens. Messages and Responses each exercised streaming and non-streaming defaults, every available effort, inline images and a tool round trip. Responses initially dropped inline images in its legacy text projection; after the fix, all 36 wire checks passed. Fixture use, isolated configuration and router shutdown were verified.
- [CLI and wire evidence](evidence.txt).

# Status

Implementation and isolated CLI/router QA verified. Final Linux regression, publication and installed smoke pending.
