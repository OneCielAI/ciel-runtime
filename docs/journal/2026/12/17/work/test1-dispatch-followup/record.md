---
type: Diagnostic journal
title: Test1 post-release dispatch observations
description: Distinguish premature main takeover, prerequisite cancellation and an actual missed native fork after the installed fix.
timestamp: 2026-12-17
tags: [test1, work, dispatch, evidence]
---

# Goal

User reports test1 still cannot spawn/dispatch after e3a2d55. Inspect the actual current session and native effects; do not explain it away with fixture test success.

# Verified observations (UTC)

Router instance 9468-3872555c92df restarted at 14:34:31 with version 0.2.51-hotfix.e3a2d55. Work host start notice at 14:34:45. Session claude:54110a9d-efb0-480e-b96f-8a4c58a984ba.

- n104 reservation 866e0c71521c4113b3eff5e08415c651 dispatched 14:34:44, scheduled 14:39:44. Main called ledger_takeover at 14:35:56, before deadline. The older n104 reservation at 14:27:32 belongs to the previous launcher and is a separate observation.
- n105 reservation b3ab5d1171f94000ac183f8fc9dbf2d4 dispatched 14:36:17, scheduled 14:41:17. Main called ledger_takeover at 14:39:11 and released its takeover at 14:39:17, before deadline.
- n107 reservation 0c958f6cfefd4453bb99f9cf7ba85a90 dispatched 14:39:26, scheduled 14:44:26. Board acquired an external prerequisite wait for R2 activation. Reservation was actually released at 14:44:27.744; no native start claimed.
- n108 reservation 94dce0ac7d914dbd8a86fd9d3baac506 dispatched 14:44:31.373, scheduled 14:49:31.373, no recorded wait in the inspected board. Read-only bounded observation is armed until 14:50:05 to capture actual host binding or missed deadline.

The first two new reservations were taken over before their configured 300-second delay expired. This is evidence against calling them post-deadline spawn failures. It does not establish that every possible spawn path is correct. No concurrency, start-delay, approval, source project or live reservation was modified by this follow-up. The peer was informed of exact timestamps and asked not to substitute main implementation for unobserved fork execution.

# QA status

The first n108 reservation was released at 14:49:34.355 with coordination archive outcome native launch never started, then re-reserved at 14:49:35.713 for 14:54:35.713. Its exact native denial was not retained in router evidence; it existed only in the plugin's in-memory Recent parallel failures pane. The model could not read that pane, and requests for its raw error did not produce it.

Actual second n108 lease 6ab77d27e6ae4baaa29990fdac576943 bound at 14:54:41.415 to native agent a21bcb7c4619ab390. It submitted a question identifying the external R2 prerequisite and released its slot. Thus the current host can actually spawn a fork; do not call every reserved lease a native failure or claim the first denial's cause is known. Main later took over and initially described D1 as replacement completion; the peer was told to preserve the unfulfilled R2 requirement rather than silently cut scope.

# Improvement

Confirmed observability defect: automatic delayed native-spawn denial was only written to an in-memory pane and its async return was not delivered to main. Added a managed host notice with exact item/lease/native denial, once per item/cause; a changed cause is reported again and successful spawn clears the notice fingerprint. Native permissions and Stop remain authoritative. No new spawn veto, concurrency setting, or forced restart.

QA: exact native-denial fixture delivers one main notice across repeated attempts and still releases the unbound reservation. Windows focused 2 passed; text suite 12 passed; actual engine plugin suite 136/136 passed. Linux focused/text suite 15 passed plus 36 subtests after correcting the container's stale test/generated-text copies. Actual Claude module load and fixture Write succeeded (TEMP/hotfix-real-mod-ahvanlk9). Initial incomplete-container run failed on stale bundled-text assertions; not a product pass. Deployment pending. The original first native denial cause remains unconfirmed until surfaced; this improvement does not claim that every refusal is fixed.
