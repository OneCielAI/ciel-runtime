---
type: fix
title: Show fork API response failures to main and the public Work status
timestamp: "2026-12-02T17:00:00Z"
description: Expose permanent errors as well as retryable errors, with numeric codes, timestamps and alternatives; notify main once per progress/cause instead of logging only.
---

# Evidence

Prody P0 fork a4d302c4c4c5149ec repeatedly recorded 502 no upstream connection succeeded at 16:41–16:48Z and 402 upstream Payment Required at 16:46:20Z. Live P0 model setting is _Walkie_S_Tier_Only(active); main P1 requests returned HTTP200. The failing requests' actual outbound model was not captured; neither a model change during recovery nor insufficient balance is established by these observations.

# Change

- `work_fork_api_retry.py`: status readers retain permanent typed API errors via opt-in include_nonretryable; existing retry-only consumer default is unchanged. Emit numeric status, safe fixed reason, last normal progress time and supported diagnostic alternatives. No provider raw message or credential enters projections. A retry user message does not count as recovery.
- `work_parallel_mcp.py:public_projection`: Work REST status exposes a bounded field allowlist per failed lease, including item ID and alternatives; no internal UUID or transcript text.
- `register.js`: first error or cause change is appended to main's conversation via existing hostNoticeToMain and managed text. Repeated same-cause polls do not repeat it; failed append can retry. Existing retry chain remains unchanged. This does not auto-change models or approve work.
- `work_texts.py`: managed notice explains the error, response state and next actions, requesting explicit board progress rather than silent running.

# Verification

- Baseline 00b0368 classifier returns None for a permanent402; new test retains it and checks no secret text.
- Native plugin tests 107 pass, 0 fail, including main-notice content/status, dedup and cause change.
- Windows targeted suites: 62 pass before public-projection additions, then API+HTTP20 pass; Linux3.11 combined API/MCP/text/HTTP77 ran, 0 failure/error, 2 skips.
- Autonomous queue retirement/replacement and corrected workspace selection are still separate unfinished requirements. Visibility alone is not emergency recovery.
