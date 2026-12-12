---
type: diagnosis
title: Poseidon P3 "capacity" after a takeover release
description: The released n301 lease held no slot; the host had already auto-assigned n301 to a new lease, and main's explicit dispatch was refused as capacity.
tags: [work, poseidon, dispatch, capacity]
timestamp: 2026-12-11T22:30:00Z
---

# Measured (Poseidon router 9467, read 21:48–21:50Z, `0.2.51-theta.20261209-232057.6785b35`)

| Time (UTC) | Observation |
|---|---|
| 20:59:00 | auto dispatch name `work-auto-mxjgxwn1…` (lease `5a8fb616…`) for n301 |
| 21:05:25 | that fork: transient_api_error; fork_diagnose 21:14 showed `native_status=failed` |
| 21:17:08 | main_takeover: `takeover active`, version 2873 |
| 21:20:28 | auto dispatch name `work-auto-mxjhpibb…` (lease `b305a2fb…`) — encoded in the dispatch name |
| 21:20:53 | main_takeover_release of `5a8fb616…`: `released`, version 2874 |
| 21:21:12 | main's explicit `work_parallel_run(n301,P3)` sent |
| 21:22:47 | refused: `active slot capacity reached for P3 (1/1)` |
| 21:48 | `/parallel`: `5a8fb616…` unreported, `slot:false`, terminal `main_takeover_released`; `b305a2fb…` running, `slot:true`, native running since 21:23:45 |

The P3 slot belonged to the new n301 fork, not to the released predecessor. The
21:20:28 name time precedes the 21:20:53 release reply by 25 s; the host pump
acting on the returned item between the release transaction and its reply is a
consistent reading, but the pump's exact trigger is not recorded.

Main then wrote a wait (an owner decision plus "P3 slot") onto n301 while its
new fork was running, and asked the owner to change fork models. No model was
changed by this investigation.

The P2/P3 upstream errors (504, transport_interrupted, transient_api_error) are
real and recorded in the router's fork_api_errors; several retries recovered
(n276 21:13:22, 21:24:51, 21:49:15; n301 lease b305 21:32:02). Their upstream
cause is not established here.

# Change

When an explicit dispatch's reserve is refused with capacity or no eligible
candidate, the host rereads its own status. If a slot-holding reserved/running
lease exists for that exact item, the call returns `dispatch: already_assigned`
with the lease id, state, native observation and a managed instruction
(`mod_dispatch_existing`). Otherwise the original refusal is returned unchanged.

# Verification

Real launcher, isolated config under TEMP, loopback stub, P3 start delay 120 s:
the host reserved the leaf first, then main called `work_parallel_run` for it.

- Pre-fix HEAD archive: tool error `active slot capacity reached for P3 (1/1)` —
  [result](evidence/dispatch-race/head-result.json), [screen](evidence/dispatch-race/head-screen-result.txt).
- Fixed tree: `already_assigned` naming the same lease, one slot lease —
  [result](evidence/dispatch-race/fixed-result.json), [screen](evidence/dispatch-race/fixed-screen-result.txt).
- The HEAD run's `guard_unchanged` was false (a live settings file changed during
  that window; the writer was not identified). The fixed run's guard was unchanged.
