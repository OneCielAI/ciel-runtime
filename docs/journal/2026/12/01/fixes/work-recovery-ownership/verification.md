---
type: verification
title: Durable parked recovery ownership and stale prepared self-heal
description: Live diagnosis from Andy n3249/n3270/n2923 and isolated verification of host nonce forwarding, dead-owner adoption on reacquire, and stale slotless prepared cleanup.
tags: [work, recovery, reacquire, ownership]
timestamp: 2026-12-01
---

## Observations (Andy 2026-12-01 08:49–09:13Z)

- Andy's `work-parallel-recovery-v1.json` accumulated two stuck `prepared` rows (`n2923` `bf61177c` from 08:06Z, `n3249` `313faa0a` from 08:49Z) and one `uncertain` row (`n3270` `65ba6f9e` from 09:11Z).
- `register.js` passed `{ internal: true }` without `launch_nonce` (`hostProcess($, { internal: true })`) on `recoverySlotFailed`, `recoverySlotAcquired`, `recoverySpawnConsume`, `recoverySpawnRollback`, and `recoveryComplete`. The backend ownership check (`_restart_owner_class`) refused every post-prepare call as `current Work host ownership required`, leaving pre-slot `prepared` rows open forever and blocking retries (`Work recovery already in progress for this lease; reconcile the open attempt`).
- After Andy's launcher restarted (`46028 -> 65764` at 09:05:43Z), `SendMessage` on `n3270` (`65ba6f9e`) reacquired a slot and transitioned to `running`, but `reacquire` kept the dead launcher in `lease["owner"]`. The orphan sweeper immediately released `65ba6f9e` (`09:11:39Z work_orphan_released ... state=running owner=dead`) before deferred `agent.spawn` fired at `09:11:56Z`.

## Fix and Verification

- `register.js`: forward `await hostProcess($, { internal: true })` (including `launch_nonce`) on all five post-prepare recovery events.
- `work_parallel.py` & `work_parallel_mcp.py`: adopt a dead/absent lease `owner` with `_proven_owner(host, identity)` during `reacquire`, and auto-cancel stale slotless `prepared` recovery rows (`state == "prepared"`, `slot == False`, age >= 30s, owned host) on a new `recovery_prepare` while keeping `slot_acquired`/`sending`/`uncertain` fail-closed.
- RED reproduced all three failures directly (`current Work host ownership required`, dead owner kept on reacquire, `already in progress` on aged `prepared` row).
- GREEN verified across isolated Windows, Linux Python 3.10 and 3.11 containers, and native `claude plugin validate` / `claude plugin test` (102 pass / 0 fail).
