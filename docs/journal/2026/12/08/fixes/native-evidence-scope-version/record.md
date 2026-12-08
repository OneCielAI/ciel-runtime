---
type: fix-journal
title: Native fork evidence version scoped to the observing conversation
description: Another conversation's native observations no longer refuse this conversation's observation; a change to its own evidence still does.
timestamp: 2026-12-08
tags: [work, parallel, forks, native-evidence, concurrency]
---

# Goal

Andy (G:/ciel-Walkie, router 9515) must record native fork observations while
another Work conversation on the same config directory (H:/ciel-kimbob) writes
its own, so stopped forks are confirmed, retried and settled automatically.

# Evidence (observed)

- `work-parallel-native.json` scans: Andy `claude:feeac3ad…` last 00:02:42 local;
  kimbob `claude:1dd8131f…` updated every 18–20 s (watched 09:49:54–09:52:08:
  versions 30800→30807, Andy unchanged) while Andy's host kept calling
  `work_parallel_event`.
- Andy status: both running leases (n3582 P1 `aa5c057e…`, n3562 P3 `a0fa48d8…`)
  classified `uncertain`, `confirmed_count 0`, native `last_seen_at` 00:02:42.
- Both forks were resumed at the 09:02 relaunch (transcript records from 09:03),
  stopped together with main at 09:09:47 on an upstream ConnectionResetError, and
  received no `mod_fork_api_retry`; main resumed them by SendMessage 09:34–09:38.
  The host's fork API retry runs only after a successful native observation.
- Code: `NativeForkEvidence._change` refused any write whose expected version
  differed from the single file-wide version. Andy's host status is 874 KB, read in
  8,000-character pages before the observation is sent.
- Not observed directly: the refusal response itself (the router does not log MCP
  tool errors). The link from the refusals to these leases is inferred from the
  stuck scan time and the code path.

# Change

- `work_parallel_native`: every read served to a conversation records that
  conversation's evidence digest at the returned version (process-local, bounded).
  An observation at an older version is accepted only when the conversation's own
  records and scan stamp are unchanged since that version; otherwise it is refused
  as before. `prune` keeps the strict check. No file schema change.
- `work_parallel_projection`: the status read registers the served version for its
  conversation.

# Verification

- `tests/test_work_parallel_native_scope_version.py` (new, 6 tests): the
  cross-conversation case failed on the base code with "native evidence changed;
  reread" and passes after the change. Own-evidence changes, unserved versions,
  other stores and `prune` still refuse. SQLite storage follows the same rule.
- Full groups on Windows and Linux: see
  [stream-first-byte-timeout record](/fixes/stream-first-byte-timeout/record.md)
  (same tree, same runs).

# QA

- Goal met in code and tests. Andy's router keeps the old code until its session
  restarts; that is not done here.
