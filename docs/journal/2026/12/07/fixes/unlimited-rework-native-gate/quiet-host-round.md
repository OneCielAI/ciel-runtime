---
type: fix-journal
title: Silent host rounds without gate items
description: Suppress the recurring host-round message when no current waiting or blocked Work items exist.
timestamp: 2026-12-07
tags: [work, gate, terminal, noise]
---

# Request

The user explicitly requested no message when the Work board has no waiting/blocked items. Image14 shows repeated Work gate check (host round): re-pumped lines.

# Evidence and change

- gateHostRound logged after every host round regardless of gate targets.
- Current callers use maintenance_only=true, whose response previously omitted the gate list. Checking only check.gates would incorrectly silence populated boards too.
- Maintenance response now provides gate_item_count using existing gates(doc), which counts only unfinished recorded waits/blocks/release-hints.
- The mod logs the existing message only when gate_item_count>0, with legacy gates-array fallback. Empty/ordinary runnable boards produce no recurring host-round message. Periodic dispatch, deterministic approval maintenance and durable host report remain unchanged.
- No message saying there is nothing to do is substituted. Startup/mode change notices and actual failures are separate and were not globally suppressed.

# Verification

- RED: new no-waits harness scenario emitted three repeated host-round lines and failed its expected-empty-log assertion.
- Windows one-file GREEN:211 tests OK (32 skipped). Windows gate count/check32 GREEN. Linux combined gate count/check/mod243 OK (32 skipped). Tests exercise count-only zero/positive as well as legacy arrays.
- Actual isolated engine plugin127 pass/0 fail and validate exit0 (ICON_MISSING warning). First plugin run had a timer-cadence assertion receive3 versus expected4 in an unchanged workflow test; unchanged-source rerun127 GREEN. New quiet-host regression passed in both.
- Actual non-root CLI with both mods, empty board, loopback stub and isolated HOME/config observed80s: host maintenance record present, recurring terminal message list empty. Evidence/quiet-host-real-cli.json. No live process restarted.
- MCP regression covers empty maintenance count0 and a fixture with ordinary runnable, waiting, blocked and done nodes counting only2.

# Scope

This follow-up changes the message condition only; it does not claim the previously observed empty AI-checker round behavior has been removed. No operating session is restarted. Publication/install outcome belongs in release.md.
