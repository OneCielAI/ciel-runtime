---
type: implementation-journal
title: Celly n284 direct resume refusal and recovery install
description: A person's message to a parked Work fork was refused with a dispatch hint that cannot resume it; the refusal now names the exact recovery call. The recovery-state fix was installed on Andy, Celly and Prody.
timestamp: 2026-12-07T00:50:00Z
tags: [work, recovery, celly, fork, deploy]
---

# Report

User 2026-12-06 (screenshot from Celly): a Work fork is open in the Celly session, nothing progresses, and typing into it to move it on fails with

> couldn't resume the subagent: a plugin declined the resume: Work parallel dispatch denied: no persisted Work recovery authorization matches resumed agent a690f32e4689d0dfd. For approved Work, call work_parallel_run …

# Evidence (read-only)

- Celly device ledger (`work-parallel.db`, read-only copy): lease `4e16e9f1e0ae40d89174f171be55de83`, item n284, agent `a690f32e4689d0dfd`, state `waiting_input`, slot released. The fork's own transcript ends at 16:36Z with `work_parallel_report event=question` ("parks while the single heavy inline build runs").
- Celly main transcript: `recover_parked_worker` for n284 at 17:18Z and 17:19Z returned `not_confirmed … Parallel read failed: Work state unreadable`; the same error refused n86, n193, n210, n392. That is the recovery-state size defect fixed in [fix.md](fix.md) (commit a23bfcf).
- The refusal in the screenshot comes from `parallelDeny` (`register.js`): a resume spawn of a fork whose lease has no slot and no recovery authorization. A parked fork gets its slot back only through `recover_parked_worker` (or main's SendMessage resume path), so the hint "call work_parallel_run" could not help.

# Change

- New managed text `mod_resume_parked_denied` (`work_texts.py`, generated into `texts.generated.js`). For a resume of an agent the host ledger knows, the refusal names the agent, item, lease, state and slot, and the exact `recover_parked_worker` call with the current `generation` and `detail_digest` from the host's coordination run, plus `fork_diagnose` and the storage/version checks for "Work state unreadable".
- `parallelDeny` uses it before the generic dispatch reasons; other refusals are unchanged.
- Native mod test: a resume spawn of a parked lease is refused, the text holds `recover_parked_worker`, the lease id, generation 3 and the digest, and no longer says `work_parallel_run`; the lease stays `waiting_input`.

# Install of a23bfcf (no restart)

| Install | Version line | Files changed | Hash check |
|---|---|---|---|
| Andy (registered HOME) | 0.2.51-theta.20261206-232156.a23bfcf | 5 | all 666 match |
| Celly (`G:\ciel-bridge-service\.npm-global`) | same | 5 | all 666 match |
| Prody (u41 sandbox over ssh) | same | 4, then version line stamped | all 666 match; 3 key files equal git a23bfcf |

The first two Prody attempts did not run remotely (command line too long; stdin and sftp transfers hung) and changed nothing; the third used the earlier working script. Celly's state copy read with the installed code: recovery journal version 376, `work_storage` status and integrity answer with a session id. The running Celly router (started 10:30) and CLI still hold the old modules until restarted; the user restarts them.

# Verification of the refusal text

`claude plugin test` ciel-work: 119 passed, 0 failed. ciel-work-gate: 3 passed. `claude plugin validate` passed.
