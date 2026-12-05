---
type: verification
title: Work Side storage surfaces isolated E2E
description: Five-surface run of the SQLite storage management in an isolated temp profile, with the defects it found and fixed.
timestamp: 2026-12-05T11:40:00Z
tags: [sqlite, work, side, retention, e2e, web, ctl, mcp, menu]
---

# Setup

- Driver: `e2e-source/storage_surfaces.py`, run as `python storage_surfaces.py . evidence`.
- Isolation: every inherited `CIEL_RUNTIME_*` removed; `TEMP`/`TMP` and `CIEL_RUNTIME_CONFIG_DIR` point at one new temp folder; `CIEL_RUNTIME_TEST_ISOLATED=1`. No provider call, no credentials, live runtime untouched.
- Seed: one Work board (P2 goal + child), one Side receipt completed 100 days earlier, one Side receipt still pending, all in legacy JSON first.
- The other-router fence is real: a separate Python process is started and its PID written to `router-instances/other-router/router.pid`.

# Results (27 base facts; 34/34 with the follow-up below)

`evidence/surfaces-result.json` holds every fact with its detail.

| Surface | Verified |
|---|---|
| REST | migration-preview names the live router PID; migration-apply refused with HTTP 422, `migration_blocked:` first line and two `work_storage` recovery tools; no DB created; status reports both DBs in WAL; integrity `ok`; GET of a write action refused naming `POST commands/storage-manage`; unconfirmed write refused with preview-then-confirm text; policy-update stored 14 days; policy 0 refused with its 1–3650 range; maintenance-preview shows 1 candidate and dry_run |
| ctl | unconfirmed `storage-manage checkpoint` exits 3 with `--confirm` guidance; `storage-manage migration-apply --confirm` imports board + Side mailbox; `storage` and `storage integrity` read |
| MCP `work_storage` | status read; unconfirmed reclaim refused with storage-specific reason, recovery and `Recovery tool: work_storage` lines; confirmed reclaim returns reclaim facts |
| Menu | every read and `confirm:` write row present; migration-preview and confirmed checkpoint run through the same application |
| Web (Chromium 1280 and 390 px) | Storage tab: status, integrity, cleanup preview, confirmation dialog, cleanup applied (`side › 1 › archived 1`), backup, backup listing; no horizontal scroll at 390 px |
| Data | the old completed receipt left the mailbox; the pending receipt stayed pending; a replay of the old event is answered `duplicate: true, archived: true`; archive table count 1 |

Screenshots: `evidence/web-desktop-01-status.png` … `07-backups.png`, `evidence/web-390-01-status.png` … `07-backups.png`. Text evidence: `ctl-migration.txt`, `ctl-status.txt`, `rest-status.json`, `mcp-storage.txt`.

# Follow-up: archive browsing and visible refusal guidance (34/34)

Two gaps against the approved plan were closed and the same driver now checks them:

- **Archived history was not readable from any surface.** New read actions `archives` (bounded metadata listing: store, record key, times, reason, body size; no bodies) and `archive-get` (one record with a redacted body: credential-shaped keys/values hidden, Side internal delivery fields `route`/`processing`/`source_context`/`context_preview`/`outbox` omitted). A conversation lists and opens only its own archived records; device-wide history and other conversations are refused with a reason. The local prelaunch menu acts as workspace operator. Surfaces: MCP `work_storage`, REST `GET /storage?action=archives|archive-get&archive_id=N`, ctl `work storage archives|archive-get '{"target":...,"archive_id":N}'`, web Storage tab (Archived records, Open archived record), menu rows (`archives`, `archive-get:workspace|device:ID`).
- **The server's guard diagnostic was dropped by ctl text mode and the web console.** ctl now prints the unchanged first line, then the managed reason, recovery steps and `recovery tool: <tool> <args>` lines. The web console appends the recovery steps to the error message (toast with line breaks, shown 15 s).
- Managed text `guard_storage_recovery` now also covers reads (run `archives`, then `archive-get` with the right target).
- A defect in my own first web edit (a raw line break inside a JS string literal, which would have broken the whole console script) was caught before commit; every rendered `<script>` is now checked with `node --check`.

Added facts: web archives list and open (screenshots `web-desktop-08-archives.png`, `web-desktop-09-archive-record.png`), web refusal toast with guidance (`web-desktop-10-refusal-guidance.png`), REST archives without bodies, REST archive-get redacted, REST refusal diagnostic tools, MCP archives, another conversation refused with reason, menu archive-get. New unit tests: `test_archives_are_readable_only_by_their_own_conversation_and_redacted`, `StorageCtl` (ctl guidance lines, JSON options), web strings.

# Follow-up 2: wider guard inventory (no more generic-only refusals)

Inventory of static guard messages in the Work/Side modules (AST scan of `raise WorkPlanError/WorkParallelError/...` and `require(...)`): 1,569 messages, 1,365 shorter than 55 characters. They keep their message string (retry matchers depend on it) and gain a typed diagnostic family instead of the generic `refused` guidance:

| Family | Covers (measured markers) | Recovery tools |
|---|---|---|
| version (retryable) | `WorkParallelConflict`, `WorkPlanConflict`, `changed; reread`, `changed; refresh before retry`, `plan changed`, `changed; diagnose again` | `work_status`, `work_parallel_status` (diagnose call → `work_parallel_event fork_diagnose`) |
| capacity | `byte limit`, `size limit`, `exceeds its limit`, `exceeds parser limit`, `storage bound`, `row bound`, `WorkPlanCapacityError`, `operator_receipts_full` | `work_storage status`, `work_storage maintenance-preview`, `work_status` |
| permission | `coordinator required`, `host-only`, `requires coordinator host`, `is main's`, `invalid or revoked worker capability`, `does not belong to this conversation` | `work_status` |
| work_mode | `Work is off`, `Work must be enabled`, `side processing is disabled` | `work_status`, `work_mode_set` |
| side | `side …`, `handoff …`, `processed side …`, `queue_position applies only …` | `work_status` |
| workspace / migration / storage / unavailable / busy / refused | as before | as before |

Also: MCP `work_side_code_read`/`work_side_code_search` exceptions now carry the formatted diagnostic (previously the bare string), and REST `WorkParallelConflict` (`version_conflict`) responses include `diagnostic` (`WorkPlanConflict` and `WorkOperationReceiptsFull` keep their exact existing shapes for strict caller tests). A test asserts every recovery tool named by any family is in `WORK_TOOL_NAMES` (no invented tools), and family tests check first-line preservation.

# Bounded growth and space reclaim measurement

- Script: `e2e-source/measure_growth.py` → `evidence/growth-measurement.json`.
- Seed: 250 completed Side receipts (~4 KiB each, 60 days old) + 10 open pending receipts in an isolated temp workspace DB (`auto_vacuum=INCREMENTAL`, WAL).
- First run failed (`reclaimed_over_half: false`): `peak_total_bytes = 1,695,744`, `final_total_bytes = 1,687,552` — only 8 KiB (2 pages) returned despite 1,404,928 freelist bytes!
- Root cause (measured on Python 3.11 / SQLite 3.42): `Connection.execute("PRAGMA incremental_vacuum(256)")` steps once and frees a single page; `Connection.executescript("PRAGMA incremental_vacuum(256);")` runs the pragma to completion.
- Fix in `work_sqlite_store.reclaim` + regression test `test_incremental_reclaim_returns_every_free_page_up_to_the_batch` (verified red on old code, green after fix).
- Re-measurement: `peak_total_bytes = 1,650,688` → `final_total_bytes = 282,624` (`1,368,064` bytes reclaimed, 82.9% reduction); 10 pending receipts intact; replayed old event fenced (`duplicate: true, archived: true`); `quick_check` ok; archive maintenance 0.110 s, purge maintenance 0.094 s.

# Defects found by this run and fixed

1. Web Storage tab hid every nested result inside collapsed `<details>`: a status or cleanup result showed only `0 (full)` rows. The renderer now flattens every result to visible `path › key / value` rows (with a data-key for each), keeps one Full JSON expander, and loads `target=all` on open.
2. Storage refusals (unconfirmed write, bad option) got the generic `work_status`/`fork_diagnose` guidance, which cannot fix a storage request. New `StorageRequestError` → diagnostic family `storage` with managed texts `guard_storage_reason` / `guard_storage_recovery` and `work_storage` status / maintenance-preview tools; first message line unchanged. Invalid policy/checkpoint options raised as `WorkParallelError` are mapped to the same family; busy/unavailable keep their own families.
3. MCP `work_storage` schema did not list `migration-preview`/`migration-apply` although the application supported them; schema and description updated.

# Regression found while verifying and fixed

- Re-running `migration-apply` after the cutover could fail. Legacy JSON is kept as import evidence; once SQLite had newer writes, the importers compared that stale JSON with the live DB and raised `migration_blocked: existing SQLite state differs from legacy source`. This hit the keyed/document importers (board, finalization, stranded, failures, ...) and coordination. Fix: when a store's authority marker already exists, every importer returns `already` before it reads the legacy file. Coordination now also commits its authority, source-byte recheck and `quick_check` in the same transaction as its import. Covered by an extended `test_current_router_and_dead_routers_do_not_block_full_cutover`: the board, failure log and coordination are changed after cutover, and the next migration-apply reports `already` and keeps the new data. The test failed on the old code and passes on the new code.

- Architecture contract `test_support_module_import_graph_is_acyclic` failed on two new cycles: `work_plan_store ↔ work_session_lineage` and `side_intake_inbox → side_notice → side_forward → side_sqlite_repository → side_intake_inbox` (+ `side_reply_outbox`). Fix: lineage reads board existence through the SQLite authority/document check directly; row validation, source priority, owed-reply state and the forward field moved to the leaf module `side_receipt_rules.py` (re-exported by the old modules for existing callers). The SCC scan over all support modules now finds zero cycles; architecture + diagnostics + texts + Side SQLite + migration: 248 passed, 42 skipped, 775 subtests.
- Earlier bundled regression (`sqlite-regression-3`): 233 passed, 1 failed — `test_twice_reworked_item_projects_only_its_latest_live_generation` with `git rev-parse ... timed out after 226 s` (a git subprocess timeout under load). The same test alone passed (1 passed, 55 s). Cause of the slow git call not established.
- Pre-existing, not caused by this change: `test_superseded_stranded_row_is_an_ended_audit_row_after_a_real_beta_redispatch` fails on Windows local runs with `policy rate/rework` (the extracted beta `57dbfb3` validates `max_rework` 0..10, while the current default is `-1` since `4f260fe`). Measured on a clean worktree at the pre-change commit `3aec6d8`: the same failure. It does not fail in CI because the shallow checkout cannot `git archive` the old beta commit, so the test skips (CI real-backend job: `skipped=4`; local: `skipped=3`). A local harness patch forcing `max_rework=2` let the beta process validate but the scenario then produced no stranded row; not pursued, and the patch was reverted. This drift needs its own fix (pin a beta commit that accepts the current default, or seed the old value only for the beta read).
- Full Linux CI-equivalent 4 groups in `ciel-runtime-test-py311`: `router` 1,697 OK (2 skipped), `channel` 648 OK (81 skipped), `runtime` 460 OK (19 skipped), `unit` 5,705 ran — 2 failures on first pass: `test_work_web_ui.test_auxiliary_tabs_load_their_public_rest_projections` (expected the old `/+name` loader snippet before the Storage tab loaded `target=all`) and `test_work_settings_cli.test_every_menu_and_supported_setting_is_listed` (expected every menu row except `back`/`__info__` to be a setting key, before the `__storage__` action row). After fixing `work_web_ui.py` + `test_work_web_ui.py`, full Linux `unit` re-ran all 5,705 tests with only `test_work_settings_cli` failing; after updating `test_work_settings_cli.py` (requiring `__storage__` explicitly as an action row), both files passed on Linux (49 tests OK) and Windows. Full Windows `router` (1,697), `channel` (648) and `runtime` (460) also passed; Windows `unit` is still running.
