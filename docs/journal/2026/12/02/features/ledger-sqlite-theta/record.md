---
type: feature
title: Theta Work execution ledger
description: SQLite cutover and main-session recovery verification.
tags: [work, sqlite, migration, theta]
timestamp: '2026-12-02'
---

# Scope

The execution lease ledger moves to `work-parallel.db`; Work board items and coordination sidecars remain JSON. The first router startup imports the legacy ledger in a transaction. The original JSON remains byte-for-byte unchanged; it is not a current copy after cutover. Do not run pre-theta writers against that profile after cutover: they do not know about the SQLite database.

The authenticated main session can diagnose a specific fork without waking it (`fork_diagnose`) or release an exact unbound reservation in its own conversation (`ledger_takeover`). The latter is reservation repair, not an ownership transfer to a different main session. Native agent observations remain process-local evidence, not proof of another process's fork having stopped.

# Evidence

- Isolated Windows router PID 58624 on port 52249: `serve` imported 832 leases at version 11605 to WAL SQLite. The explicit CLI returned `already`; the source bytes matched before and after.
- Windows and Linux fixtures exercised 20 concurrent sessions on the same database. The workload used distinct scope IDs, checked reserve/bind/completion, and retried CAS conflicts rather than ignoring other errors. This does not establish 20 live Claude processes or a latency guarantee.
- Periodic expiration protects live, recent, referenced and active takeover leases. Older `done` rows without a recorded completion time are conservatively preserved by the ledger sweep.
- Linux Work/CLI regression: 656 passed, 53 skipped; after the final reservation-recovery change, the targeted Linux replay reported 94 passed. Windows targeted regression reported 49 MCP, 11 SQLite, and 6 CLI-lease tests passed.
- The Windows CLI returned `created` then `already` on an empty isolated profile, with `leases: 0`, `version: 0`, and a 20,480-byte `work-parallel.db`. The migration command does not claim a router launch lease.

# Open

- Same-conversation recovery uses the authenticated session ID instead of the previous process identity for parked-worker recovery. `ledger_takeover` does not assign an existing ledger to a different main session. It cannot release a P0 intent that has already entered `spawning`.
- Native resume deduplication checks the local process's agent list and concurrent resume calls; `bind` rejects an already-bound native ID in the shared ledger. Cross-process pre-launch deduplication is not established.
- Main can use native `SendMessage` for a locally visible running fork without the board dispatch gate. A live transport across independent CLI processes is not implemented.
- The theta npm publication and installed fleet migration are not verified. No production ledger was migrated. The Work board and coordination sidecars remain JSON.
