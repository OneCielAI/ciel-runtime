---
type: evidence
title: Gate checker E2E attempt 1
description: The first real-launcher run stopped at the person turn; its Work leases show dispatch running a pending item that had only a release_hint.
timestamp: 2026-12-09
tags: [work, gate-check, e2e]
---

# What happened

- Driver: `.local/scratch-1209/gate-checker-cli-e2e.py` (worktree scratch). It used an isolated config and a stub upstream on loopback.
- Seed: n1 goal (executing), with n2 (pending, `waiting_on`, release_hint) and n3 (pending, release_hint only).
- `leases.json`: Work dispatch started two worker leases on n3 at launch. One was `running`, the other `unreported`. A pending item with only a release_hint is runnable, so the change that added such items to the gate inventory was reverted.
- The last terminal frame showed fork rows (`p2-[n3] - Work n3 Held until review`) and the router's `[ciel-runtime fork watch] All 2 fork session(s) … have ended their turns` notices. The run timed out waiting for the person turn: the stub never saw the typed text in the last user message. The frame and `result.json` were deleted by mistake before they were copied. `e2e-1.log` is the driver log.
- Guard: `~/.claude/settings.json` was unchanged. `~/.claude.json` changed during the run. Live Claude Code sessions on this machine write that file, and the isolated launch used its own `CLAUDE_CONFIG_DIR`. From attempt 2 on, the driver records each file separately.
