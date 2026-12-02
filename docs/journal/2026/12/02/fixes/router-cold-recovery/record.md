---
type: fix
title: Cold workspace router recovery
description: Start a missing router without relaxing ownership checks for a running listener.
timestamp: "2026-12-02"
tags: [router, recovery, cli]
---

## Evidence

Poseidon's existing `restart-router` returned exit 1, `managed router ownership could not be verified`. The host's TCP listeners did not include the target router port. The old command required a live recorded PID, a matching listener and a registered launcher before it could do anything. This establishes why recovery was refused, not why the router initially stopped.

## Change

The command can spawn a router without signalling any process when listener, health and live recorded PID are absent. It checks the child PID against the port listener, PID file and workspace health before returning `started: true`. Existing warm ownership checks remain. Failed server binds do not overwrite the existing PID record. The child does not treat the short-lived command as a permanent launcher; normal idle shutdown still applies.

## Verification

Windows and Linux Python 3.11: 153 router tests each. The isolated CLI returned `started: true` on Windows (PID 61156, port 52028) and Linux (PID 154223, port 56647). Six seconds after ctl exited, `/health` and the PID file both reported the returned PID; the idle watchdog subsequently removed the record on both platforms. Live rollout and the original shutdown cause are not established by this test.
