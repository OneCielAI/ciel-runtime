---
type: verification
title: Preserve P0 authority for a bound rework fork
description: Betty n1944 recovery selected the non-P0 durable path because host projection omitted its P0 identity.
tags: [work, p0, recovery, rework]
timestamp: 2026-12-01T19:38:00Z
---

# Evidence

Betty original replacement lease `0c0a50e88ce01ad1774b55bd118852a0` remains waiting_input with original agent `afdd443c7a648291e`, generation 2 and ready workspace. P0 sidecar has exact bound rework intent `1af5b5243c1c4a16adb1b927b6f1c2f5`, root n1936 and item n1944. Intent dispatch name is work-p0-<intent>; actual lease/native dispatch name is work-rework-<lease>-a1. The host projection required equality to the intent name and omitted effective_priority. Both recover_parked_worker and SendMessage then attempted the generic durable recovery that the backend correctly refuses for a P0 lease. Restarting the session does not fix that deterministic mismatch. The previous pre-bind race fix addresses a separate earlier refusal.

# Change

Share native-binding matching across full host and minimal gate projections. Preserve existing exact dispatch behavior; additionally recognize a bound rework intent with nonempty bound host and native name matching its exact replacement lease id and positive attempt number. Existing scope, exact item/root generation and active-marker checks remain. No automatic priority promotion, wait clearing, new worker or approval is introduced. Existing main-callable recover_parked_worker now receives the P0 projection needed to choose the existing P0 child reacquire path.

# Tests

RED exact production boundary reproduction: expected P0, got None. GREEN initial Windows P0 lifecycle 50 tests; existing Linux Python 3.10 and 3.11 each 50 tests passed. Additional negative checks cover different lease/name, missing host, unbound intent and gate projection. Broader regression and installation evidence recorded separately when observed.

# Recovery boundary

Operator sent supported submit_input over Betty router session_socket to request preservation of original fork and current approval/wait recheck (message8669). Router accepted submission; this is not proof of receipt or recovery. No operational JSON edits, duplicated forks, PR merge or TEST-LIVE execution were performed. Actual same-worker post-resume activity is required before recovery is declared.
