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
- GitHub run 47039652327 on `b12694b` failed the lint and channel-test jobs: three lint errors in existing tests and a publish-workflow assertion that excluded theta. Local follow-up changes passed lint, docs checks and 28 targeted tests. CI also reported two side queue starvation tests and architecture line-budget failures. The parent commit `4a60c59` already counted 5,020 lines in `ciel_runtime.py` (budget 4,980) and 5,732 in `work_parallel_mcp.py` (budget 4,999); the theta commit increased them to 5,064 and 5,762. Both side-queue failures and four of the mod harness failures reproduced on the parent commit in isolation. Two theta-introduced Work spawn regressions were fixed: manual forks still bypass automatic dispatch, but Work-labelled requests retain the original checks. The SQLite backend now receives its legacy loader and validator from the caller, removing the import cycle. A bounded retry covers the SQLite WAL initialization race. Windows SQLite, MCP and architecture-contract checks reported 279 passed and 42 skipped; the Linux replay on the final backend reported 361 passed and 42 skipped; the two targeted spawn regressions also passed. No release gate was relaxed.
- The `b12694b` commit message overstates rollback protection: the new code rechecks for SQLite before writing legacy JSON; an actual pre-theta binary does not have that check.
- The follow-up commit records the Windows CLI cutover (`migrated` then `already`, version 23, source SHA-256 unchanged), 111 mod tests and the Linux replay. It does not run a 20-process live router or publish theta to npm.
- The side-spawn harness now checks that an unrelated manual fork remains allowed with parallel on, off, or unavailable, while the reserved side spawn still fails proof before reading the ledger. Three targeted tests passed, including all three policy subtests.
- Follow-up GitHub Actions run `47041852267` (`3e28cfd`) finished with publish skipped. In addition to the line-budget and side-queue checks, the four previously reproduced mod-harness failures remained and the real-backend job failed three stranded-fork cases (broken worktree, rework at the limit, and closing after main completed the item). All three real-backend failures also reproduced on parent commit `4a60c59`. They passed after the fixture advanced the mod clock through the existing 30-second exit grace. The side queue suite passed 16 tests after aligning assertions with the already shipped arrival-order policy (`a193117`) and investigator prompt selector (`e235313`). Five targeted mod tests passed with the fixture returning a real no-candidate response and sending an explicitly side-labelled foreign resume. Windows retention passed 21 tests. No runtime policy or publish gate changed.
- The architecture line budgets were then met by extraction, not by raising them: MCP tool contracts to `work_parallel_schemas.py`, ledger projections to `work_parallel_projection.py` (the coordinator passes its adapter functions in), verified worktree removal to `work_parallel_workspace_cleanup.py`, Grok launch to `grok_launch.py`, and Work ledger CLI/startup/expiry to `work_ledger_runtime.py`. `ciel_runtime.py` is now 4,978 lines and `work_parallel_mcp.py` 4,975. A real isolated CLI still returned `created` then `already`, the dependency-cycle and file-path tests passed, Linux focused replay reported 313 passed / 42 skipped, and the npm tarball listing includes all six new modules.
