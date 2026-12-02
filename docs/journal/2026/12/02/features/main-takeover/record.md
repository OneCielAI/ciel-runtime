---
type: feature
title: Main can take a stuck Work fork item over
description: A fork that cannot proceed no longer pins its item; main retires the lease with the observed workspace and edits directly until it records the takeover finished.
timestamp: "2026-12-02"
tags: [work, takeover, delegation]
---

# Request

The person asked, while a fork item was blocked, that main be able to take a fork session over and process it directly when needed.

# Change

- `work_parallel_event` gains `main_takeover` and `main_takeover_done`. The mod relays main's own request to the host (`internal: true`); a fork actor is refused. A submitted result cannot be taken over (it stays reviewable).
- The lease is retired as `unreported` with terminal reason `main_takeover`, keeping its recorded workspace; a `main_takeover` coordination receipt records the observed workspace, changed files and the remaining assignment.
- `project()` exposes `takeovers`, and `work_status` carries them so the mod's gate can see them. While any takeover is active, main's direct code edits are not refused for delegation; once `main_takeover_done` is recorded the refusal returns.
- The delegation refusal text now names the takeover call.

# Verification

- Windows Python 3.11: `test_work_parallel_mcp` 47, `test_work_parallel` 44, `test_work_texts` 12, `test_router*` 153 — all pass. Linux Python 3.11: same suites, all pass.
- `claude plugin validate` and `claude plugin test ciel-work`: 108 pass, 0 fail, including the new gate test (takeover allows a code edit; clearing it restores the refusal).
