---
type: implementation-journal
title: Independent Work checker lanes
description: Gate checker, turn investigator, and external SSE side no longer share one execution slot.
tags: [work, side-intake, gate-check, turn-investigation, lanes]
timestamp: 2026-12-05T03:50:00Z
---

# Request

User request (2026-12-04): give the turn investigator, the gate checker, and later the external side SSE handler their own independent execution slots.
Follow-up: the user said they had never seen the investigator run.

# Verified cause

- Before this change, `side_intake_processing.claim` stored one shared `checker-active.json` holder for both `gate_check` and `turn_investigation`.
- In a small isolated inbox reproduction, an expired investigation holder that was ineligible while SSE side intake was off still occupied the only lane, so a newly queued manual gate check could not be claimed.
- `work_side_gate_check` returned early in the investigator branch, so an enabled investigator scope replaced the periodic gate round. With SSE side intake off, it also returned before an investigation could be queued.
- Live Andy investigation store showed 16 appended investigator reports (latest 2026-12-04 14:39 local), so the investigator had run. Its later pending receipt held the shared slot after a failed fork-type spawn (`ciel-work:side-fresh not found`).

# Change

- `side_intake_processing.py`: one-at-a-time single-flight per role through `gate_check-active.json` and `turn_investigation-active.json`. A legacy `checker-active.json` holder is adopted only into its own role lane. External SSE events use neither lane.
- `side_intake_mcp.py`: with external SSE side intake off, claim/understanding/resolve/renew/fail/wake still admit gate receipts and enabled-scope investigation receipts (`background_receipt`). Gate report handling still matches exact gate receipts only.
- `work_mcp_tools.py`: the investigator and periodic gate check are scheduled in the same tick as separate lanes (`investigation_lane`, `gate_lane`); neither replaces the other, and SSE intake off no longer blocks the investigator.
- `side-intake.js`: separate fresh agent types `gate-checker-fresh`, `investigator-fresh`, `side-fresh`; no fork fallback for the two background roles. No external reply recovery or source ACK for investigation receipts.
- `register.js` / `ciel-work-gate/register.js`: UI and ownership labels recognize `investigator`; the two-call gate tick keeps the first call's investigator queue result.
- `side_reply_outbox.py`, `side_intake_inbox.py`: investigation receipts are report-only background rows: no outbound source reply, P0 claim index like gate checks. Existing investigation failure forwarding is preserved; failures must not silently disappear.

# Verification

- Windows targeted Python suites (side intake inbox and work side intake included): 239 passed, 1 skipped, 89 subtests; ruff clean.
- Linux reuse container `ciel-runtime-test-py311`: the same suites, 239 passed, 1 skipped.
- New tests: independent lane claims, expired investigation never blocks a gate, legacy holder isolation, same-tick dual queue with SSE off and external SSE left unclaimed, investigator report with SSE side on and off, engine-level dispatch of the three registered agent types.
- Isolated real launcher + `claude.exe` with a loopback stub (no real credentials), run v3 after the reply-outbox fix:
  - The three role requests overlapped at the stub (`overlap_all_three=true`): gate 1796442359.99, investigation 1796442360.16, SSE side 1796442360.30.
  - All three receipts reached `processed`; investigation report `delivery=appended`; Pending reviews 0 (the earlier run showed a spurious `no reply route` review for the investigation, fixed).
  - Evidence: [native run](evidence/native-triple-lanes.json), [Side tab screenshot](evidence/side-tab-triple-roles-clean.png).
- Native plugin engine suite (`claude plugin test ciel_runtime_support/claude_mods/ciel-work`): 115 pass, 0 fail. `claude plugin validate` passed for `ciel-work` and `ciel-work-gate`.
- The `guard_unchanged` field reads false because `~/.claude.json` was rewritten during the run window; its contents carry no trace of the isolated run directory, and other live sessions write that file. This is recorded as not proven either way.

# Open items

- Release to theta, CI/npm verification, and three-host install are next.
- Andy manual gate receipt `d832...` stays queued behind the old shared slot until this build is installed and loaded by Andy's live processes; whether the gate checker then leads to wait release is a main decision (checker is report-only).
