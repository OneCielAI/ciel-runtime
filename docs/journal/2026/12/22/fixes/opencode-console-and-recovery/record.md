---
type: fix
title: OpenCode Console connection, lineage leases and Settings pane
description: Goal, findings, changes and QA for the 2026-12-22 OpenCode Console failure and the two Prody reports.
timestamp: 2026-12-22T14:00:00-06:00
tags: [opencode, compaction, responses, work-parallel, ciel-work]
---

# Goal

1. OpenCode Console provider "keeps failing to connect" (Omini): find the cause and fix it.
2. Prody: the Work & SSE pane Settings tab is incomplete.
3. Prody: fork leases disappear after a restart.

# Findings (measured)

The configured endpoint `https://opencode.ai/inference` matched the Console documentation. The failures
were in ciel-runtime.

| Symptom (router 9468 log) | Cause | Evidence |
|---|---|---|
| No upstream request for minutes | Chat-wire compaction serialized the whole payload once per candidate message | py-spy stack in `compact_chat_messages_for_budget`; 365.8 s on the same session shape |
| `400 Anthropic fields cannot be projected to Responses: context_management` | The strict Responses projection refused ordinary Claude Code fields | Session API error text; probe of seven request shapes |
| Responses turns repeat `No such tool available: read` | The bridge returned the provider's renamed tool names | Loopback E2E: 1,237 upstream requests in 90 s |
| `400 Model is unavailable` with model `model` | An emptied model (endpoint change) was launched as the literal `model` | `ANTHROPIC_MODEL=ciel-runtime-opencode-model[1m]`, snapshot `model=-` |

Prody Settings: the pane printed "router host bridge not reachable" before any read had failed, the
settings read waited behind the whole native observation, and Refresh held its press for that chain
(`ui.press: ciel-work did not answer within 10000ms`). A settings GET on Prody took 1.9–2.2 s.

Prody leases: Claude Code parked conversation `89fe54f7` into background session `263fcd63`
(`continued-in`, 18:20:57Z). The board followed the continuation; leases are keyed by conversation id,
so the new conversation read `leases: {}`. The sweep released the two running leases at 10:21:55.
Their forks' transcripts were not copied into the new conversation.

# Changes

- `token_estimate.ListPayloadEstimate`: each message is serialized once. Output is byte-identical.
- `protocols/claude_client_responses.py`: local Claude Code requests are restated for the Responses wire.
  Remote bridge clients still get the strict 400.
- Responses bridge (collected and streamed) returns the client's declared tool names.
- OpenCode and OpenCode Go require a concrete model: an empty one is chosen or refused at launch.
- `work_parallel_status` adds `lineage_leases` (read-only: lease, item, state, previous conversation,
  workspace) with an editable note. Nothing is moved, claimed or refused.
- Settings tab: read beside the native observation, shows the router's error or "Reading…", and Refresh
  answers its press without waiting for the projections.

# QA

- Loopback E2E, real `claude.exe` and router, dummy key: `deepseek-v4.1-flash` (Chat) and
  `subq-savant-1.4-free` (Responses) both finished a tool round trip with `E2E-DONE`.
- Same session shape, request build: 368.7 s before, 0.94 s after, same request SHA-256.
- Mod tests: the four new pane cases failed on the old code; 145/145 pass after; `claude plugin validate` passed.
- Python groups on Windows and on Linux passed (`evidence/python-groups.txt`); `ruff check .`,
  `compileall`, `check:docs` and `npm pack --dry-run` passed.
- The first Linux router run failed four tests: the Responses forward always passed a sixth argument.
  It is now passed only when a local client declared tools; the router group then passed.
- Mod validation and test output: `evidence/plugin-test.txt` (claude 2.1.351).
- Live pane (claude 2.1.356 in a real terminal, real launcher, loopback stub, dummy key): the Settings
  tab listed the settings 1.2 s after `/work-mode settings`; 13 s after `r` there was no error text
  or hook-skip notice (`evidence/settings-pane.png`, `evidence/pane-result.json`). The driver uses
  `console_driver.py` (2026-10-10 session-backup-safety) and `shot_title.ps1` (2026-11-18 approval).

# Release

Evidence: `evidence/rollout.json`.

- Published `0.2.51-theta.20261222-215522.1998609` (gitHead `1998609`); every CI job passed.
- Installed on HOME, user npm and Celly. HOME kept its three local overlays; one merged without conflict.
- Each installed copy finished the loopback Chat and Responses tool round trips. The installed HOME copy
  also showed the Settings pane in a real terminal.
- Routers 9524 and 9469 were restarted with the ownership-checked command and report the new version.
- Routers 9465 and 9385 still run `96f62f7`. They run elevated in session 0; the command refused both
  (ownership not verifiable; workspace config access denied). No process was signalled.
- Grant was not installed: its package folder is not readable by this account. Router 8872 runs `96f62f7`.
- Prody was not updated.

# Follow-up: 503 on the released build

Omini ran `1998609` at 16:24. The request now left the router within 2 s, and OpenCode answered 503.

| Observation | Value |
|---|---|
| Request | `deepseek-v4.1-flash`, `/inference/openai/v1/chat/completions`, 974,465 estimated tokens, 3.9 MB |
| Answer | 503 after 61 s (16:24:42 to 16:25:43); the retry at 16:25:47 had no answer when the session closed at 16:26:22 |
| Endpoints without a key | Chat, Responses and Messages each answered 401 "Missing API key."; an unknown path answered 404 |
| Model list | `/inference/v1/models` answered 200 with 146 models; the card names `chat-completions` for this model |

The reason for the 503 is **not known**: the Chat paths did not log the provider's error body. A size or
60-second limit at OpenCode is a guess, not a finding.

- Change: `upstream_retry.py` logs `upstream_stream_http_error` / `upstream_http_error` with the status,
  endpoint, elapsed time and the provider's message (bounded, no headers), as the direct path already did.
- QA: the new test failed on the old code for both Chat paths and passes now. The router group passed on
  Windows and Linux (1,817 tests each); 318 related tests in the unit and runtime groups passed on Windows.

Later on the same day: Omini was started again at 17:11 on `1998609`. By 17:34 its router had answered 32
OpenCode requests with 200 (median 19 s, 1 to 33 s) and one with 502. The first 16 turns were read in the
session file: real tool calls, no error text, about 0.9 M input tokens each. The 502 was a local connection
abort while the body was sent (WinError 10053); the next request, 4 s later, went through. The same request
size that got the 503 now succeeds, so size alone does not explain it. The cause of the 503 stays unknown.

Most of these turns read only about 69 k of 0.9 M input tokens from the provider cache; one read 900 k.

# Limits

- The tests sent no request to the real OpenCode gateway and did not use the user's key. The live turns
  above are the user's own session.
- The predecessor's forks cannot be resumed in the new conversation. Their submitted results are reviewed
  in the earlier conversation.
- The Web and REST takeover paths still match the exact conversation id.
- With an empty model, a direct `claude -p` against a running router still sends `model`; the launcher path
  refuses it.
