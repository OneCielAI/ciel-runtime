---
type: observation
title: Andy priority slots versus visible native agents
description: Read-only comparison of the two P3 agents visible in Andy's native list against the device work-parallel.db ledger.
timestamp: 2026-12-05T07:10:00Z
tags: [andy, priority, ledger, observation]
---

# Read-only observation

User Image192 shows P3 n3338/n3340 and P1 n3061 in the native agent list. Queried the device work-parallel.db with SQLite mode=ro; no settings or processes changed.

- policy.priority_limits: P1=3, P2=1, P3=1, P4=1, P5=1. The user's P1=1 setting does not match this device ledger observation; its source has not been established.
- n3338 / dc649e6c83a2432ea0dfced1978a1a49: P3, running, slot=true.
- n3340 / cc30d0226a1d4bc1ac8c29ddeeee41ca: P3, waiting_input, slot=false.
- n3061 / 4f73bf74204c4ff0af19d0b016331d9f: P1, submitted, slot=false.
- n3343 / a044b55ef1a14bff81042d20194eeb75: P1, running, slot=true.
- All above scope: claude:feeac3ad-b623-4b36-abfe-a3dd7b678c20.

# Interpretation boundaries

work_parallel.py:39-45 explicitly exempts parked waiting_input/submitted leases from execution slot counts. work_parallel.py:665-694 admits per-priority slots independently. Therefore this ledger counts one P3 execution slot, not two. Native list visibility and its activity label do not prove contemporaneous model execution. Native execution state is not yet independently verified. Asked Andy_Main (3) for read-only correlation; delivery submitted, no answer at observation time.
