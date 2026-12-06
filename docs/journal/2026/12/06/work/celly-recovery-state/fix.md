---
type: implementation-journal
title: Celly parked fork recovery blocked by recovery state size
description: Recovery journal bound checked the compact encoding while the file was written with spaces; work_storage lacked the conversation identity.
timestamp: 2026-12-06T17:30:00
tags: [work, recovery, celly, storage]
---

# Report

Celly message #171946 (2026-12-06), from 12:49Z on:
- Both paths that answer a Work fork waiting on a question (`recover_parked_worker` and `SendMessage`) were refused with `Parallel read failed: Work state unreadable`.
- `work_storage status/integrity` returned `conversation identity is unavailable`.

The user asked whether the latest version fixes this, and to fix it if not.

# Cause (reproduced on a copy of Celly's files, read-only)

1. **Recovery journal size.**
   - `work_parallel_recovery.py` checked `MAX_BYTES` (262,144) against the compact JSON encoding on save. `durable_json_file.save` then wrote `json.dumps` with spaces.
   - Celly's `work-parallel-recovery-v1.json`: 112 attempts, compact 259,347 bytes, 263,945 bytes on disk.
   - `_read_unlocked` checks the on-disk bytes and raised `Work recovery state exceeds its limit; left unchanged`. Every read, write and SQLite migration of the journal failed.
   - On the copy, Celly's installed code (`0.2.51-theta.20261204-094340.30f347a`) returned `Work state unreadable …` for the host event `recovery_status`. `recover_parked_worker` and `SendMessage` both call `recovery_prepare`, which reads the same journal.
   - The latest theta `1c4a3f5` has the same code (`git show HEAD:` diff empty), so the defect was **not** fixed in the latest version.
2. **`work_storage` identity.** The ciel-work host attaches `session_id` only to tools in its `WORK` set. `work_storage` was missing from that set, though it is in the router's `WORK_TOOL_NAMES`. The router answered `conversation identity is unavailable`. The latest theta was the same.

# Fix

- `work_parallel_recovery.py`:
  - **Writes.** `_save` writes the exact compact bytes it checked (`durable_json_file.write_bytes`).
  - **Size bound.** A write that would exceed `MAX_BYTES` first drops the oldest delivered/rolled-back attempts down to 3/4 of the limit. It never drops open attempts or rows touched by this write. This is the bounded-history rule of the receipts and finalization stores, and it applies to the JSON and SQLite paths alike.
  - **Reads.** Reads accept files up to `MAX_FILE_BYTES` = 2 × `MAX_BYTES` on disk and in compact form, so records an older build wrote with spaces are read and rewritten compact.
- `durable_json_file.write_bytes(path, raw)`: the atomic replace used by `save`, taking pre-encoded bytes. `save` keeps its format.
- ciel-work mod: `work_storage` added to `WORK`, so the host attaches the conversation identity.

# Verification

- Regression tests (failed before the fix with Celly's error, pass after):
  - `test_record_written_with_spaces_over_compact_limit_is_still_readable` (a compact-under, spaced-over file reads; the next write fits);
  - `test_write_over_limit_trims_oldest_finished_history_and_keeps_open_attempts`;
  - mod test `work_storage carries the conversation identity like every other Work tool`.
- Copy of Celly's real file with the fixed code:
  - The read returned version 376 (112 attempts, 6 open).
  - A new `prepare` wrote version 377 at 260,154 bytes on disk, with all open attempts kept.
  - SQLite migration: `migrated`.
- MCP dispatch on a copy of Celly's state, installed code vs fix:
  - `recovery_status`: `Work state unreadable` vs `{"version": 376, …}`.
  - Host status: `recovery_attempts_error` present vs absent.
  - `work_storage status/integrity` with a session id succeeds; without one it fails, which is why the mod change is needed.
- Windows:
  - recovery, MCP, parked-resume, SQLite and storage-migration tests: 109 passed;
  - other `durable_json_file` users: 272 passed, 32 skipped;
  - ciel-work mod suite: 118 pass, 0 fail.
- Linux container `ciel-runtime-test-py311`: 174 passed, 1 skipped.

# Not verified here

Celly's live router keeps the old modules in memory. Installing does not activate the fix until Celly's router and CLI restart, which is not done here. The live retry of the parked forks (n284, n86/n108, n365/n367/n368) is Celly's to confirm after that restart.
