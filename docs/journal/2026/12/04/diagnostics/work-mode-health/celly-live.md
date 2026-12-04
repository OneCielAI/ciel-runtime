---
type: observation
title: Celly MCP reconnect and real pane verification
description: Confirmed live pane recovery and remaining availability patch verification.
tags: [work-mode, mcp, celly, verification]
timestamp: 2026-12-04T22:09:00Z
---

# Confirmed

- User reported Celly CLI disconnected from ciel-runtime and could not open Work board.
- Read-only HTTP probes returned health 200 in 0.42 s and runtime 200 in 0.52 s. Board returned enabled=true, version=1434. These did not prove CLI availability.
- Native transcript system row at 2026-12-04T21:00:41.450Z: Work auto-continue could not read Work status.
- Person-issued MCP reconnect recorded at 21:26:56.127Z; native Work recovered notice at 21:26:59.040Z. A further router reconnect was recorded at 21:46:28.509Z.
- Direct browser console interaction typed only `/work-mode`. Native Work & SSE pane opened with the Work inspector visible; captured `.resume-scratch/celly-work-open-confirmed.png`.
- No Celly restart, task mutation or code edit was performed in this check.

# Unknown

The root cause of recurring MCP disconnects is not established. Router log SSE receiver EOF lines describe the external SSE receiver and must not be treated as evidence of the CLI MCP connection failing.

# Availability patch verification in progress

- Engine plugin suite: 115 passed, 0 failed after keeping startup observation nonblocking.
- HEAD-based scoped availability snapshot write-gate: 173 passed, 32 skipped, 71 subtests passed.
- Real isolated launcher + native CLI + loopback stub: snapshot success, actual pane placement true, local observation persisted; live Claude profile hashes unchanged.
- Native disconnect/recovery E2E: actual launcher + claude.exe with isolated TEMP profile and loopback-only upstream. Suspended only the isolated router; local observation became router-timeout. The actual `ciel_runtime.py work mode-health --session ... --json` returned unavailable with process_identity_verified=true while router was suspended. After resume REST returned available; prior failure remained in history. Live profile hashes unchanged.
- E2E caught an offline projection defect: importing runtime_paths during attachment validation attempted port selection against the hung router. Removed that import and derive the attachment sidecar from the supplied state root; rerun passed.
- Native engine test of the scoped release: 114 passed, 0 failed (the working tree's extra queue-recovery test is unrelated and excluded).
- Linux mode/paging/write-gate suite: 331 passed, 32 skipped, 160 subtests. Earlier HTTP/tools/settings suite: 141 passed, 96 subtests. Final offline path update rerun in progress.
- Windows final observation/REST/ctl suite: 110 passed.
- Browser Runtime tab showed available, snapshot=true, pane=true, process=true for the isolated native host; screenshot `.resume-scratch/mode-native-web-evidence/runtime-available.png`.
- Not yet released: full real-backend regression is still running. Release/install is gated on its result.
