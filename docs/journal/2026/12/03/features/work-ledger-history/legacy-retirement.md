---
type: verification
title: Retire the legacy Work JSON ledger
description: Verify deletion of the old ledger file only after SQLite migration and integrity checks.
tags: [work, sqlite, theta]
timestamp: '2026-12-03'
---

- The router's first startup imports `work-parallel.json`. After SQLite commit and `quick_check`, the importer removes only the unchanged source, under the old writer lock. Invalid input is retained; a failed deletion retries on startup without duplicating rows. The SQLite legacy import record retains the validated source data and deferred conflicts.
- Windows and Linux SQLite regression runs passed 14 tests each (the Linux run includes the final `quick_check` change). Two isolated router starts using an Andy copy both returned HTTP 200, with 832 rows at version 11605 and `integrity_check=ok`. The copied JSON disappeared on first startup and stayed absent after restart; the live JSON bytes were unchanged. Evidence: `%LOCALAPPDATA%/Temp/theta-retire-startup-rg_8fhd9/`.
- This is file removal, not secure erasure or a guarantee that pre-theta binaries cannot recreate the file if restarted against the same profile. No change to Prody or Betty was made in this verification.
