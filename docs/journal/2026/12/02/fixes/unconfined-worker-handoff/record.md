---
type: fix
title: Permit a worker assigned no Git worktree to return a zero-write handoff
timestamp: "2026-12-02T16:40:00Z"
description: Betty's workspace-null lease could ask a question but could not hand off because the receipt validator required a workspace object. The report boundary now validates against the actual lease binding.
---

# Evidence

- Betty n1970 lease `1845da2e77774254b6c75375c91cd4af`: ledger v2280 `waiting_input`, slot false, workspace null; exact fork `a400893c3d9462ffb`, generation 1.
- Board v6311 records a self-blocking runtime wait `n1970 exact lease workspace assignment ready`; ancestors n1943/n1936 carry no waits. Main cleared it at v6312, native running was observed at 16:27:45Z; a new question at 16:28:13Z parked it again. A delivered message was not recovery success.
- RED: new `test_unconfined_worker_can_handoff_without_a_workspace` raises `workspace fields: workspace must be an object ... (got NoneType)` in `_validate_detail`. `host_salvage` accepted null; `handoff` did not, despite unconfined assignments being supported.
- Prody n1537 exact lease `7a7596c993664a68a4f59fb811aac419`: waiting_input, slot false, workspace null, question `235788d2…`; board v8373 runtime wait requests the host resume/submission path. This is a separate actual report, not evidence that Prody already attempted the null handoff.

# Fix

Commit `00b03681bc3ec8897b0a103626475aa0453ea671`:
- Receipt validation accepts null workspace for handoff as well as host salvage.
- Worker report boundary requires null for an unconfined lease and a workspace object for a worktree-bound lease. It does not fabricate a path or weaken worktree write confinement.
- Windows and Linux Python 3.11: each 75 tests, failures/errors 0.

# Emergency application

- Betty two changed Python files installed against verified base hashes; new hashes mcp `27dbe8a6662e`, receipts `5722341520c9`.
- Betty official router restart PID 8996 → 5400. Main channel request 8760 acknowledged/replied; actual handoff/replacement execution still being checked.
- Prody same two files hash checked and installed; official router restart PID 10504 → 12320. Main recovery request 9093 queued at 16:39:25Z (queue admission alone is NOT effect).
- Push reached beta, but no push-triggered Actions run appeared. Official workflow_dispatch requested, run 46927729262. Public npm validation pending.
- Operational state JSON was not manually edited. No TEST/LIVE execution authorization added; PR518/Q19 failure waits retained.

# Remaining work

User requires autonomous queue repair and replacement, not another abstract refusal: expose a cleanup-only retirement/requeue operation independent of execution admission, preserve outputs and business waits, make retries idempotent and surface the exact blockers/actions. Emergency recovery must be verified before closing this task. Review checks must correlate tool refusal + board wait + ledger/native timestamps + receipts + actual new work; health/ping/queue ACK are not success evidence.
