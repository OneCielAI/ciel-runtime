---
type: implementation-journal
title: Work Side SQLite migration and guard diagnostics
description: User-approved whole Work/Side state migration with bounded history, management parity, and actionable guard diagnostics.
timestamp: 2026-12-05T05:45:00Z
tags: [sqlite, work, side, retention, diagnostics]
---

# Scope

User selected Andy/Celly/Prody theta only. Work/Side authoritative state migrates to SQLite; channel runtime-input JSONL and external-mail spool are out of scope. Completed history uses age and count retention with active/reference/uncertain-delivery protections. Every maintenance feature must have MCP, CLI, REST/web and menu exposure. Guard refusals must explain preconditions and real recovery actions, not just booleans or terse strings. Internal predicate/caller contracts and security/ownership/CAS remain intact.

# Emergency patch completed

- Commit `3aec6d86fa6fb223351a2f80d43b00dc11db3901`: Python line budgets doubled 4999→9998 and main 4980→9960 by user instruction.
- CI `47483019141`: all jobs and publish success. npm theta `0.2.51-theta.20261205-053638.3aec6d8`.
- Andy, Celly, Prody source-copy installations: 653 files verified per target; no live restart, configuration/channel unchanged. Installed code includes Celly path/short-SHA review fix.
- Notifications: Andy_Main session message submitted; Celly local runtime notify returned ok=true/id18504; Prody local runtime notify returned ok=true/id9313 (port9592/pid5536). These are submission acknowledgements, not proof agents read them.

# Measured and verified storage boundaries

- Existing WorkParallelStore already uses work-parallel.db; coordination/finalization and many other journals remain JSON.
- Existing SQLite archive and legacy_import have no app retention/space-reclaim policy. Existing reconciliation backups keep latest10 but copy JSON only, omitting the DB.
- side-contexts large actor JSONs are legacy residue: production use removed in commit34966b6. Do not silently import them as active state.
- Work native prune() existing definition is not evidence it is scheduled; follow callers.

# Implementation status (not deployed)

- New `work_sqlite_store.py`: shared WAL/FULL transaction core, versioned document and indexed record adapters, integrity, checkpoint/reclaim, SQLite backup, migration scaffolding. Draft, not yet production activated.
- `work_guard_diagnostics.py`: diagnostic dataclass scaffold only; recovery wording will use managed registry, no invented tool references.
- Explicit SQLite adapters added to finalization and stranded; no startup auto-migration yet. Existing JSON behavior remains until explicit migration. Cross-store reference reader consults migrated SQLite instead of mistaking absent JSON for absent references.
- `tests/test_work_sqlite_store.py`: 6 isolated tests pass for read-only no-create, CAS/noop/rollback, scope/record query, quiescence-required import/source retention, finalization+stranded explicit migration and DB-authoritative reads, consistent backup/reclaim.
- Related finalization retention + architecture tests: 13 passed before sixth test added; ruff passed.

# 2026-12-05 Side and auxiliary state progress (not deployed)

- `side_sqlite_repository.py`: workspace `work-state.db` stores Side receipts/pending/auxiliary rows with indexed area, stage, priority, source kind, quarantine and owed-reply fields. Migration imports exact legacy bytes in one transaction, rechecks sources, runs quick_check, and flips authority atomically. Legacy JSON is preserved and is no longer read after activation.
- Side consumers changed from hidden glob/stat/exists/unlink paths to repository calls: claim/pending, receipt pages/summaries, ack markers, priority markers, forward backfill, reply outbox, fallback recovery, discard-failed workspace discovery, and ctl session discovery.
- `side_request_outcome.py`: migration validates every source and is all-or-nothing; consumption deletes inside the same write transaction (concurrent take test: exactly one consumer).
- `work_state_documents.py` added for small document stores. Gate-check round records, workflow notice/check/body state (actual evidence copies excluded), lineage mappings, and device workspace ownership/content-baseline records have explicit SQLite adapters.
- `work_storage_application.py` provides read-only status/integrity/policy/backups through REST `/ca/work/api/v1/storage`, ctl `work storage`, and MCP `work_storage`. Write maintenance actions exist in the service but are not exposed as REST/ctl/MCP/menu commands yet.
- SQLite backup now stages snapshots, checks each copy, atomically publishes only complete `work-sqlite-*` folders, and prune ignores user/foreign folders and symlinks.
- Evidence: legacy-mode Side regression 514 passed, 19 skipped, 234 subtests in 521.79s. New Side SQLite tests 7 passed. Approval workflow regressions 51 passed with 25 subtests. Gate/lineage document tests 53 passed with 4 subtests. Combined SQLite core/document/Side tests 19 passed before latest backup/storage-app tests were added.

# 2026-12-05 later progress (not deployed)

- Retention: completed SQLite Side receipts leave the live table by age OR count (`completed_max_age_days`, `completed_max_count_per_store`). Open reply/source/understanding outboxes, main notices, main fallback, pending side reviews, active checker lanes and handoff sources are protected and rechecked inside the archive transaction. Archived receipt bodies go to `work_archives`; a compact dedupe fence stays in `side_tombstones` so a replayed source event is answered as a duplicate. Tombstones are reported but never purged, because no source replay frontier is proven yet.
- Coordination SQLite path now applies the existing history trim rule instead of growing without the JSON file ceiling; pre-trim snapshots go to `work_archives`.
- Management service `work_storage_application.py`: reads status/integrity/policy/backups/maintenance-preview/migration-preview; confirmed writes maintenance-apply/policy-update/checkpoint/reclaim/backup/migration-apply. Surfaces: MCP `work_storage`, REST GET `/storage` + POST `commands/storage-manage`, ctl `work storage` / `work storage-manage ... --confirm`, web Storage tab with confirmation dialogs, and prelaunch menu Work settings rows.
- Hourly `WorkRetentionService` runs storage maintenance only when a workspace DB exists and its policy has `auto_maintenance_enabled`; full VACUUM is never automatic (reported as `full_vacuum_required`).
- Migration coordinator `work_storage_migration.py` imports every device and workspace store. It refuses while any other router instance process is live or unknown (current router excluded), and refuses unresolvable side folders. Each store import is idempotent and keeps source JSON.
- 503 state-unavailable responses keep the fixed message and add a managed diagnostic with `work_storage` integrity/status recovery calls; MCP refusals keep their original first line and append reason, recovery and tool lines. `migration_blocked` has its own managed guidance.
- Reverted my own unsupported content-baseline filename change: no collision was evidenced and it would hide existing records.
- Evidence so far: Side legacy regression 514 passed/19 skipped; workspace/finalization 178 passed/157 subtests; web/menu/controller 77 passed/11 skipped; MCP+diagnostics 50 passed/59 subtests; SQLite Side 9 passed; migration coordinator 2 passed.

# Unfinished

- Verified in isolation: all five management surfaces, bounded growth with real space reclaim, migration fence, post-cutover idempotent re-migration, and full Linux 4-group CI-equivalent run (8,510 tests) ([storage-surfaces-e2e.md](storage-surfaces-e2e.md)).
- Proceeding to scoped commit, theta push, GitHub CI/npm verification, three-host source install (Andy/Celly/Prody, backup + hash, no restart), and agent notices.
- Live activation is a separate operator step: installing this build changes no live data until someone runs `migration-apply`, and that step is refused while any other router process on the device is live. Running it needs every other router stopped, which this work does not do without explicit authorization.
- Tombstone purge stays report-only until a source replay frontier is proven.
