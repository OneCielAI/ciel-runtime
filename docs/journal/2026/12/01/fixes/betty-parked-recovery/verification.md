---
type: verification
title: Betty n1929 parked lease recovery
description: Parked lease recovery command implementation and isolated verification; production use remains unverified.
tags: [work, recovery, parked-lease]
timestamp: 2026-12-01
---

# Evidence

- Betty lease `d8ef419a66ee403f816de38ffa950b03` remained `waiting_input` with `slot=false` and coordination `waiting`.
- The current session was `claude:26697479-95e8-4c8b-af3a-368d2cc617d4`, matching the lease scope.
- The installed `WorkParallelStore.reacquire()` advanced the ledger to version 2020 and set `slot=true`.
- No P0 parent intent was bound, so the legacy reacquire path produced no durable native spawn authorization.
- The official `wait()` operation restored the same lease to `waiting_input/slot=false` at version 2021.

# Recovery command implementation

- Added main-only `work_parallel_event(event="recover_parked_worker", lease_id, generation, detail_digest, evidence)` in the owning Claude host. It reuses `parallelResumeParked()`; no new native Agent is launched.
- Revalidates exact agent, current question receipt, generation, policy, board approval and board wait twice before reacquisition. Main's answer is required unless an existing recorded wait was verified cleared.
- Delivery evidence is tracked separately from pump outcomes: another in-flight resume is not reported as delivered. Returns `activity_verified=false`; callers must observe subsequent tool activity or reports.
- Uses backend admission checks for slots. Failed sends return their slot through the existing `wait` operation. Does not fabricate completion or approve the task.
- Feature HEAD `9bfd005` isolated regression: before implementation, positive command and four denial cases failed; after implementation all new scenarios passed, including capacity and failed-send rollback.
- Windows: 208 tests, 176 passed and 32 skipped. Linux existing py311 container: same result. Initial seven subtest failures were caused by CRLF source bytes in the transferred hook; restoring repository LF yielded full success.
- Native plugin validation passed. Native plugin suite including `main recovers one exact parked worker through the native host without spawning a replacement`: 101 pass / 0 fail. The engine executes the new recovery tool hook, observes one native session send, verifies `running/slot=true`, and sees no replacement Agent call.

# Unverified

- The original Betty denial took 40.365 seconds, not 160 seconds. The 160-second delayed engine-origin scenario demonstrates an expiry edge case, not the measured cause of Betty's failure. No TTL change is included.
- No new durable recovery-authorization store was added. This command uses existing native host send and reacquisition mechanisms; it must not be described as solving every deferred-spawn failure.
- The missing fixed-name `ciel-runtime-test-py310` container was restored from the existing Python 3.10 image (not a per-case container). Python 3.10.22 full regression: 208 tests, 176 passed / 32 skipped. Final input-bound changes passed the three recovery tests again on Windows, Linux 3.10 and Linux 3.11.
- Published npm `0.2.51-beta.20261201-021756.6c9484d` with matching `gitHead`. Overlay installed and SHA-256 verified at seven approved roots.
- Official managed routers restarted with same session on Andy, KOBE, Prody and Betty. Celly was not restarted because managed-router ownership verification refused it.
- A live successful invocation of this new command remains unverified. Installed bytes and router restart do not alone prove the already-running Claude process loaded the changed hook.
