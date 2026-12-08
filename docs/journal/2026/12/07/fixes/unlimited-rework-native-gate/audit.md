---
type: audit-tracker
title: Recovery blocker audit inventory
description: Deduplicated source-audit candidates; runtime reproduction is required before declaring defects fixed.
timestamp: 2026-12-07T19:50:00Z
tags: [work, recovery, audit]
---

# Evidence levels

All four audits were source tracing only. The word confirmed in their reports means a traced source path, not an executed reproduction. This inventory deliberately keeps unresolved candidates visible. No deployment is approved by a passing subset of tests.

# Executed regressions and changes

- Legacy max_rework count enforcement: 105 reworks now execute in an isolated ledger with legacy value 2. JSON/SQLite policy values -1/0/2/10/100 remain readable and preserved; changing the retired setting is refused.
- Empty DB after failed initial import: retained JSON is retried before authoritative SQLite reads/writes. Tests cover failed import and a DB containing an unrelated table.
- Native gate: stale accepted/validating row no longer prevents native-zero idle poll. Unknown native status stays unknown. Plugin tests exercise both. Actual Linux native gate spawning/reporting passed; subsequent real parked-worker gate report→main explicit answer→same lease/native fork/worktree resume→submitted passed with one lease. Evidence/linux-parked-gate-resume.json; later MCP recovery-reconcile additions need final-source regression.
- Review projection failure: unavailable now survives REST projection and the web shows an explicit warning, not empty success, with an Inspect storage action. REST regression reproduced RED; REST/web suites70 ran OK (11 browser opt-in skipped). Actual isolated router/browser warning→Inspect storage→Integrity check exercised; evidence/review-unavailable-ui.json and PNG. This is inspection, not corrupt-state repair.

# Unresolved source candidates

## Device and workspace storage

1. Invalid SQLite P0 row escaped the unavailable handler: reproduced RED as HTTP422 P0 state fields; now classified as unavailable503 without disclosing raw data. Classification suite7/7 and P0 events/outcomes/lineage68/68 GREEN. Non-destructive corrupt-state repair remains unimplemented; classification is not full recovery.
2. Finalization row/byte capacity: reproduced and fixed old-finalized history retention with exact archival, scope-accessible replay fences and transactional rollback. All-protected byte cap has tested migration-preview/apply recovery through the application (live writer blocks; after its normal exit, retry succeeds). All-live row cap intentionally preserves pending/uncertain and retains the existing24h finalized replay window; no immediate-admission claim. Latest capacity/final-retention/SQLite37/37 GREEN; see journal-capacity.okf.
3. Stranded fixed2000-row accumulation reproduced for JSON/SQLite. Settled unreferenced terminal-source history now archives exact bodies before eviction; active source, pending/uncertain/references stay protected. Archive failure/replace failure preserve source. Scoped archive-get/replay/purge regressions GREEN; see journal-capacity.okf.
4. Invalid SQLite board metadata/node/raw JSON reproduced with exact source preserved. Stored decode/normalization failures now consistently become WorkStateUnavailable; busy conflicts preserved. Narrow offline repair now corrects invalid document phase only when every root already explicitly plans, preserving exact originals and raising both version floors (JSON/SQLite); actual menu/HTTP preview tested. Invalid nodes/order/raw JSON/executing-root metadata remain open. See storage-recovery-finish.okf.
5. Invalid continuation lineage or two populated boards prevent board access; no explicit recovery operation identified.
6. Invalid operator intent row reproduced. Narrow source-enum-only repair now requires otherwise exact valid current board receipt mirror, digest CAS, offline writer fencing, exact private originals archive and monotonic version. Actual HTTP preview→offline confirmed menu apply succeeds and keeps prepared unknown outcome. Other corrupt fields/missing or mismatched mirror remain open; no effect/replay-state reconstruction. See storage-recovery-finish.okf.
7. Invalid wait-boost state reproduced as a generic request refusal for JSON and SQLite. The existing WaitBoostStateUnavailable now participates in the common unavailable exception contract, and SQLite validation wraps stored-data errors. Focused diagnostics/state/boost suites32/32 GREEN. Projection diagnostics/recovery actions now retained across four surfaces (storage-repair118 tests). Web no longer claims ordinary dispatch on unavailable state; actual corrupt JSON router/API→warning→Inspect storage→Integrity check and screenshots captured; web/storage60 OK (11 skipped). Non-destructive wait-state repair remains open; inspection is not repair.
8. Coordination split import/authority commit reproduced, now rows/audit/authority commit or rollback together; source-change and injected failure retry tested. Already-divergent historical JSON/SQLite still retained with conflict; explicit historical reconciliation remains open.
9. Failed independent store migration no longer aborts later stores; per-store failed/partial results, actual two-mailbox failure/repair/retry via WorkStorageApplication tested.
10. Retired known legacy JSON no longer blocks maintenance after its exact per-store SQLite authority marker. Live references protected; unknown/unmigrated corruption still fail-closed. Storage integration226 tests GREEN (latest extra capacity tests separately37 GREEN). See storage-blockers.okf.
11. Corrupt shared DB blocks stores whose authority checks use that DB; no tool restore identified.
12. Missing assignment key recovered via actual encrypted fixture backup CLI verify→dry-run→restore with default safety snapshot; exact original key restored and P0/wait dependencies ready, different existing key overwrite refused. Managed specific guidance added. Existing invalid/unreadable/ACL-invalid key or no verified original backup remains open; see storage-repair.okf.
13. Useful unavailable cause omission reproduced and fixed with bounded exception-type allowlist (no raw exception/path/secret). Advertised inspection actions executed; storage118 GREEN plus integrated storage107 GREEN. Cause reporting is not corrupt-state repair.

## Work tools and lifecycle

14. Blind-resend guard retained. Final ordering RED found report-after-prepare/before-consume incorrectly settled delivery; report timestamps are not causal send proof. recovery_reconcile now preserves/refuses unproved outcomes (including later authenticated report, idle/unknown/elapsed). Exact private host recovery_complete(sent)→delivered and main_takeover without resend remain executed recovery paths. See lifecycle-blockers.okf.
15. Reproduced RED for completed/cancelled reopen. Explicit main/operator reopen→proposal_due preserves old authorization/receipts in reopened_cycles, clears active approval, and requires a new proposal version and verified approval. MCP/REST/confirmed ctl/menu recovery executed GREEN. Team-lead also executed actual isolated browser Reopen→confirm→proposal_due/planning with null approval and preserved history; evidence/workflow-reopen-ui.json and screenshots, surfaces59 OK11skip. See lifecycle-blockers.okf.
16. Full unknown-outcome operator receipt history is an intentional duplicate-effect guard with an existing reachable resolution. Tests execute operation-reconcile/release at all128 unknown receipts, via REST and ctl, without rerunning effects. Reconcile/bounds/key-space29/29 GREEN. No cap removal needed; the separate corrupt-intent candidate6 remains open.
17. Classified intentional: PID+creation-identity liveness, not heartbeat age, owns recovery. Both automatic/manual absent refuse another-live owner; exact owner exit then automatic absent→spawn_denied executed GREEN. Older beta mixed-host limitation remains. See lifecycle-blockers.okf.
18. Side-disabled error suggested Work mode switch instead of side-intake switch. Fixed classification and added the actual side-intake settings action with explicit user-authorization guidance. Diagnostic suite 11/11 GREEN and advertised action executed through the settings service.

## Native mod hooks

19. Ordinary non-fork engine specialist agents were forced through Work dispatch: RED then GREEN. Work reserved names/descriptions and pending dispatch checks remain. Plugin126 GREEN, including actual Linux engine plugin test.
20. Active-goal planning incorrectly blocked independently approved executing work: RED then exact bound goal phase/root response checks implemented. New regressions and scoped151-test harness GREEN; real native CLI integration still pending. See ../mod-scope-20-21-26/verification.okf.
21. Stop selected already-assigned candidates: RED then fresh lease assignment filtering with independent candidate selection GREEN. Existing review/question guards preserved. Same scoped evidence; long backend suite pending.
22. Managed guidance now names work_status, storage integrity/status and verified restore/reload. Same-session version50→restored2 refuses; fresh packaged-module reload for the same session→verified2 succeeds. Stale-version guard unchanged; real backup repair is separate storage work. See lifecycle-blockers.okf.
23. Fork whitelist rejected ToolSearch needed to load deferred work_parallel_report: isolated gate harness RED then GREEN after allowing discovery as read-only. Existing unknown orchestration/mutation guards retained. Gate suite42/42 GREEN and plugin validate passed.
24. Intentional lease/worktree confinement retained. Artifact-free worker takeover→release→new reservation executed; wrong native cwd refuses, correctly bound new fork admits. Managed instruction names exact fork_diagnose and takeover/release, never edits the old cwd/path. See lifecycle-blockers.okf.
25. Isolated parent result reproduced RED: approve persisted accepted then unfinished child left deciding. Parent artifact finalization now skips premature parent board completion; exact accepted saga replay→finalized preserves assigned child/open statuses and sibling reserve succeeds. Celly n425 itself was not contacted or claimed repaired. See lifecycle-blockers.okf.
26. Display omitted delegation/side/discovery fields: RED then restored shared redacted lightweight projections and explicit takeover evidence lookup. Scoped151-test harness GREEN. discovery_hint still reads ledger policy internally; do not claim completely ledger-free display. Actual native-load/integration pending.
27. Managed catch/revival recovery names exact fork_diagnose, review recovery/review tools and no-blind-resend constraints. Authenticated narrow host projection delivers the edited instruction; actual engine gate4 and main126 GREEN. See lifecycle-blockers.okf.

## Router, launch, configuration and external delivery

28. Unknown provider entry with models breaks all config loads via adapter normalization: reproduced RED in test_config_repository.py, then fixed by preserving the unknown entry and continuing normalization of unrelated providers. Unrelated KeyError still propagates. Config regression 13/13 GREEN. Router-wide live execution not tested.
29. Unknown current_provider SystemExit reproduced and changed to a request-scoped typed error. Actual isolated router keeps health200 liveness/identity with ready=false; model POST503 configuration_error. Actual ciel-runtime provider list/select restored the same router. Evidence/config-real-cli-smoke.json. Recovery hint corrected from nonexistent ciel-runtimectl provider to the actually executed ciel-runtime provider command.
30. Intentional marker fail-closed boundary retained. Actual scoped injection200 leaves other sessions blocked; existing confirmed ctl reset exits0 and restores marker readability. See router-blockers.okf.
31. Intentional TLS startup guard retained: actual invalid certificate/ACME exits1, no HTTP downgrade. Existing secure certificate alternative repaired through settings; verified HTTPS health200. External CA issuance untested.
32. Known PID birth mismatch now reclaims stale registry lock; actual child serve health200 while referenced unrelated process stays alive. Unknown/legacy-live PID still intentionally protected; unit preserves bytes.
33. Corrupt JSON/SQLite now supports explicit corrupt_state archive+permanent replay fence. Four extra RED failures (committed-area omission/optional-index replay) fixed. Actual REST, ctl, menu authority and Edge error→isolate→valid row recovery verified; exact originals retained, no unknown replay. JSON→SQLite fence and failure rollback tests GREEN.
34. Corrupt config default replacement/save overwrite reproduced RED. Strict load/read/save now preserve original bytes and report repair/restore instructions; actual CLI refuses with original unchanged, then works after fixture JSON repair. Router startup stays fail-closed while corrupt; no automatic destructive reset. Evidence/config-real-cli-smoke.json.
35. Managed timeout hint no longer diagnoses a bad URL; actual loopback probe timeout→same URL latency repair→reachable and existing bounded retry suites GREEN. No external-provider root cause claimed.
36. Exact workspace/fingerprint/confirmation release now exposed through ctl, existing authenticated management REST, Web backend menu and Work Runtime UI. Actual REST200/409/200, ctl0/1/0 and browser release verified. Live/unknown owners/listeners still refused.
37. Existing transient resend/terminal-failure guards executed GREEN. Same failed ID cannot requeue; actual existing REST readmission creates a new queued ID200 while original remains failed. Channel harness delivers only the new ID once. Real native CLI delivery not exercised; no failed-ID requeue API added. See router-blockers.okf for precise limit.

# Completion criterion

For every candidate: reproduce in an isolated fixture, identify intended guard versus defect, implement a non-destructive recovery path if needed, execute that path, and record the result. No candidate above has been waived.
