---
type: Repair journal
title: Kimbob fork retry diagnosis
description: Reproduce duplicate retry callbacks and investigate the observed fork API timeout before local and theta deployment.
timestamp: 2026-12-17
tags: [work, retry, timeout, kimbob]
---

# Goal

User requested analysis and repair of screenshot 88, followed by local installation and theta publication. Preserve active sessions and native permissions. Distinguish upstream/client timeout from duplicate retry scheduling and avoid claiming recovery based only on a log line.

# Initial observations

The n256 fork ad6036162949ab3ed transcript records server_error / Request timed out at 2026-12-17T07:39:17Z. Later assistant/tool records show work resumed, not that the original timeout cause was cured. Screenshot contains duplicate retry sequence numbers and two recovered counts for the same fork.

# Investigation and QA

Confirmed code defect, reproduced before the change: a retry callback clears chain.timer before awaiting hostStatus. A concurrent host observation sees timer=null and rearms another callback. The exact isolated regression failed with rearmedDuringRead=1. The callback also logged the mutable attempt counter after awaiting native send.

The fix gives each scheduled callback a ticket, holds an inFlight marker through status lookup and native delivery, prevents observers from rearming/settling the in-flight chain, rejects cancelled callbacks and captures the attempt number before delivery. Existing retry cadence and 20-attempt behavior are unchanged. No timeout, concurrency setting or native permission was changed.

Verification: Windows three focused retry scenarios passed (including slow status, slow send, cancelled callback, awaiting and silent windows). Linux same scenarios plus transcript error detection: 8 passed, 15 subtests passed. Actual engine plugin tests: 136 passed, 0 failures. Real Claude loaded both modules and completed Write against loopback fixture upstream; marker/tool-result verified, evidence TEMP/hotfix-real-mod-yvmpt7ky. Ruff and diff checks passed.

# Timeout provenance and uncertainty

Workspace 7999f7d25fa1, instance 9466-7999f7d25fa1 uses sglang / RadixArk/Qwen4-35B-A3B-NVFP4 at loopback port 30000. Router logs contain upstream SSE timeout before any message_start/text and one measured 600.01-second transport timeout/504. The fork's 07:39:17Z synthetic timeout cannot be matched one-to-one to those requests by available identifiers. SGLang's internal latency cause is not established; increasing a timeout would be speculative and was not done.

The original main transcript contains two scheduling notices 11.330 seconds apart and two retry 1/20 notices. No incident-time debug/module-load/host PID trace is available. The reproduced timer race is a real defect, but the observed duplicate chains are not proven to originate from that same interleaving or from multiple hosts. Do not claim every source of duplicate logging or upstream latency is eliminated.

# Deployment

Commit, local four-path install, installed smoke and theta publication pending.
