---
type: verification
title: Task notices must not cancel API failure recovery before admission
description: Celly Image124 timeline, reproduced recovery cancellation, and upstream control-plane isolation evidence.
tags: [recovery, api, celly, isolation]
timestamp: 2026-12-01T19:53:00Z
---

# Observed timeline

Celly router local time13:27:27 (UTC19:27:27) recorded upstream ConnectionAbortedError errno10053 after363.18s, returning HTTP502. At the same second and afterward it served Work status, delivered transcript deltas, emitted agent.turn_ended, and delivered the runtime event at19:27:29. Thus the available evidence does not show the router dying at that API failure. At19:39:22 the Claude child exited0 while router health was still ok, then the lifetime path stopped the router at19:39:27 for claude_exit. Why the child exited is not established; do not infer a gateway-caused crash.

At19:27:28 the automatic main resend was scheduled, then cancelled with queued_input. The source transcript has queue enqueue at19:27:27.947 containing task-notification for a147760b7b075078e. At19:27:27.975 the Work hook dropped the prompt as an owned notification. Queue admission therefore cancelled error recovery without any replacement main input actually being admitted. Image124's prompt-dropped lines reflect that separate notification-consumption path, not proof of MCP disconnection.

# Fix

Recognize the bounded native task-notification envelope at queue enqueue. Both typed-turn and partial-stream recovery retain their candidate until a real main user record is admitted. A task notice admitted as input then cancels the typed resend. Actual human enqueue, interrupts, compaction, new user inputs and session guards retain prior behavior. No Work permission or notification-routing policy changes; no broader upstream retry budget change.

# Verification

- RED: queued task-notice + dropped prompt leaves resend.status=None on previous code.
- GREEN Windows and fixed Linux Python3.10/3.11:67 affected tests each, no failures or skips. Tests cover dropped task notice retaining API resend, admitted task notice cancelling resend, and partial-stream candidate surviving queue-only notice.
- Real isolated router process with temp config, no real credentials and loopback stub: two concurrent upstream502 responses plus one forcibly closed upstream socket all return502. Eight concurrent health probes preserve same PID16312,0–16ms; eight work_status MCP calls returnHTTP200/result. Router alive throughout. This exercises the tested error shapes, not a proof against every possible long-duration resource exhaustion or OS failure.
- Local command/API evidence: .resume-scratch/upstream-isolation-wire.txt and celly-isolation-tests.txt (not packaged).

# Remaining live evidence

Launcher recovery modules require activation in the owning launcher; file installation alone is not proof of live effect. Do not trigger a real provider error for verification. No ownership override or unsupported state edit is authorized by this finding.
