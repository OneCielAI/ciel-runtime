---
type: verification
title: Fork tools race the host lease binding
description: Betty n1944 timestamps, delayed binding reproduction and bounded gate change.
tags: [work, fork, gate, race]
timestamp: 2026-12-01T19:16:00Z
---

# Observed failure

Betty generation 2 lease `0c0a50e88ce01ad1774b55bd118852a0` used agent `afdd443c7a648291e`. Its transcript records the Bash pre-bind denial at `2026-12-01T18:58:37.575Z`. The coordination record has the same agent and `bound_at=1796151518.2894604` (`18:58:38.289460Z`), 714 ms later. The main status response at `18:59:26.693Z` contains that exact binding. At inspection the lease was `waiting_input`, slot false, and workspace ready. This is not evidence that the binding remained missing. Neither ready workspace nor native absence grants execution authority.

# Reproduction and change

Before the change, a deterministic 714-ms binding test fails with the exact pre-bind denial and zero elapsed wait. The gate performed two immediate reads. It now preserves those reads and, only while the exact agent has no lease, sleeps 250 ms and reads again, at most eight times. A matching bound lease is still required; an existing terminal lease, another agent's binding, missing binding and router failure do not pass. No lease, scope, slot or authorization is manufactured. The two seconds bound sleep time, not total MCP I/O duration. Delays exceeding that window remain a refusal; this patch does not claim unbounded startup recovery.

# Verification

- Windows: 39 gate regression tests, no failures or skips.
- Existing Linux Python 3.10 and 3.11 containers: 39 tests each, no failures or skips.
- Native `claude plugin validate` accepted the changed module, including `$.clock.sleep`; existing icon warning only.
- Added real engine plugin tests: delayed exact binding executes the tool once at 750 ms; a different agent never executes and stops after 2000 ms. 2 passed.
- Existing ciel-work native plugin suite: 102 passed, 0 failed.
- The first native gate test invocation found no test files; it was not a pass. Native tests were then added and executed successfully.

# Operational boundary

Read-only remote transcript and ledger inspection only. No operational state edit, new fork, worker answer, process restart or review approval was performed during diagnosis. Installation and actual live worker resumption are separate evidence and must be recorded separately.
