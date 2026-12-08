---
type: implementation-journal
title: Unlimited rework and native-fork idle gate
description: Remove rework count enforcement, keep legacy ledger compatibility, and make the idle gate use the native fork list.
timestamp: 2026-12-07T19:35:00Z
tags: [work, rework, gate-check, native-forks, blockers]
---

# Request

- Remove `max_rework` from configuration and all runtime use. Main reviews and reworks until it approves the quality.
- Re-check blockers that refuse unconditionally without an agent-reachable recovery.
- Make the Celly gate checker count real native forks and periodically reconcile Work fork evidence with the native list.

# Evidence before the change

- Grant: one stored policy value outside the old `max_rework` range made the whole ledger unreadable.
- Celly public parallel view showed `confirmed_count=0`, four parked forks and one `validating` accepted result (`n425`, native idle).
- `n425` approval was blocked because child `n446` is still pending. That ledger state is not native execution.
- The mod's idle gate rejected that validating row before using the native list, so the unified idle clock was reset.

# Current changes

- Ledger policy keeps legacy `max_rework` values only for compatibility with strict older readers. New code does not use them.
- Rework admission and resume transitions no longer refuse by rework count.
- Workflow review no longer escalates or grants extra reworks by count. Existing escalated rows remain reviewable.
- Settings menus, live settings, public policy, review rows, web and mod displays no longer expose a rework limit.
- The idle gate uses one native `$.agent.list()` snapshot. The same snapshot is sent through the existing native observation path.

# Verification so far

- Windows ledger/SQLite/workflow: 68 tests passed. Legacy finite policy is inert; ledger transition exercised 105 reworks. Strengthened actual approval workflow fixture now executes 105 complete report→main rework→replacement dispatch/bind cycles, then main approval finalizes the goal; 6/6 suite GREEN (364.972s). Fixture clock advances61s per iteration to respect the real rolling launch-rate guard, which remains unchanged. Evidence/workflow-105-reworks.txt. A final focused rerun keeping approval inside the same advanced fixture clock passed1/1 (397.261s); evidence/workflow-105-reworks-final.txt.
- Windows settings/MCP/REST/web/live refresh: 182 tests ran, OK with 11 skipped.
- Windows finalization/worktree: 211 tests passed after historical fixtures explicitly preserved their legacy wire value. Current six-file finalization/worktree/receipts/offline/restart/57dbfb3 compatibility suite279/279 GREEN (878.126s); evidence/rework-worktree-finalization-regression.txt. Partial malformed native batch preserves good rows and withholds completeness; another live/unknown host is never marked missing. Added boundaries44/44 GREEN on Windows and Linux3.11/3.10.
- Latest integrated Linux checkpoint: 11-file unit209 OK (11 skipped on3.11;13 skipped on3.10), router4-file62 OK. The router command also named config_repository/configuration_cli, but those belong to unit and were not counted; separate exact-group rerun passed unit27, channel67 and corrupt-side9. Current Windows mod/board/MCP358 OK32skip, settings/display101 OK, storage/web96 OK11skip. The long backend checkpoint ran225 with one gate setUpClass error because texts.generated.js was absent when loaded; current generated-file gate/board/mod358 rerun passed, but do not label the failed combined run GREEN.
- Linux Python3.11 and3.10: refreshed13-file earlier snapshot240 tests passed on each (34.193s/36.267s); legacy runtime, gate, native, migration, journal capacity and config cases included. Initial docker -w calls failed before tests due MSYS path conversion; corrected with MSYS_NO_PATHCONV=1.
- ciel-work plugin suite: latest completed checkpoint 126 passed (zero failed), including specialist spawn and unsupported native-state observations. Busy-main observation-outage regression reproduced RED (observation count stayed 1 after recovery), then GREEN after retaining the 15-second observation timer on failure/unknown.
- Config unknown-provider blocker: RED reproduced then 13 tests GREEN; unknown entry preserved and unrelated errors still propagate.
- SQLite finalization row cap: RED reproduced then retention suite 8/8 GREEN; pending/recent rows preserved.
- Parked recovery diagnosis uses the existing exact open_for_lease lookup, not the truncated eight-row status view. MCP suite 52/52 GREEN; the suggested main_takeover action executed and preserved the pending recovery journal (no blind resend).
- Real backend mod suite: 120 ran, one failed and three skipped. The failing historical-reader scenario needed its finite compatibility wire value and the existing 30-second exit-contract grace; its obsolete pre-supersession Stop expectation was updated to the current bounded main-review gate contract. Focused rerun 1/1 GREEN. After the fixture correction (fixtures last written 14:32–14:35), the isolated five-file real-backend plus tree/MCP/fork/display run completed: 267 tests in 1807.846s, OK with 3 skipped, ending 15:22. register.js was edited again at 15:05 while that run was in progress, so the run does not cover the final mod source; a final full regression is still required.
- Side-disabled recovery names the separate side-intake switch and requires the user's enable request. Diagnostic suite 11/11 GREEN, including execution of the advertised key/value through the settings service.
- Isolated real router + browser: migrated legacy max_rework=100 remains readable and preserved. Settings/parallel APIs and actual Settings controls omit the retired limit. Browser changed gate interval 10→11, clicked Apply, and reread value 11 from REST. Screenshot captured and Read returned a textual settings-panel description (no independent pixel-level inspection claimed): evidence/settings-live-save.png; scoped results: evidence/router-ui-smoke.json. This is not native actor-spawn proof.
- Gate malformed rows: four inputs reproduced AttributeError/TypeError RED; policy/cycle suite 19/19 GREEN with unknown-state handling. Later seven-file native/gate/ledger/MCP suite198/198 GREEN (28.936s), integrated storage eight-file suite107/107 GREEN (37.826s). New isolated runner wrapper validates exact file existence and group selection to prevent silent --only omission.
- Current ciel-work module checkpoint copied to isolated Linux engine: plugin126 pass/0 fail and plugin validate exit0. Validate emitted ICON_MISSING and explicitly notes it does not validate portal code-module acceptance; real CLI E2E separately proves runtime loading.
- Windows P0 events/outcomes/lineage68 GREEN; diagnostics/state/boost32 GREEN; receipt recovery29 GREEN. Review REST/web70 ran OK with11 opt-in skips; actual browser warning→Inspect storage→Integrity check executed (evidence/review-unavailable-ui.json).
- Mod source harness nonce extraction failed on CRLF (7192 CRLF lines; matcher required LF). Normalizing line endings in test-only source extraction produced209 ran OK with32 opt-in skips; product nonce behavior unchanged.
- Actual isolated Linux CLI2.1.337 + real runtime launcher + both packaged mods + loopback stub: returned ISOLATED-MOD-LOAD-OK, debug confirmed tool.call/check, classic.Stop and turn.complete hook settlement. Evidence/linux-native-mod-load.json. Plugin tests on that actual Linux engine126 GREEN. This establishes real compiler/load/hook acceptance, not idle gate spawning or rework completion.
- Actual Linux native gate E2E (non-root, isolated HOME/config, loopback stub): first run reproduced no trigger when the fixture idle proof was only 65s against the enforced 10-minute minimum; no product change. With the idle proof aged to 610s, the mod's native 15-second poll queued the round, the engine spawned ciel-work:gate-checker-fresh, it called page/report/finish through ciel-work-gate, completed in 873ms, report finished with item n2 and the wait remained unchanged. Evidence/linux-native-gate-e2e.json.
- Real Linux parked-worker E2E passed: worker question released its slot, native gate reported fixture CI success, main diagnosed and explicitly answered/cleared that exact wait, original lease/native fork/worktree resumed and submitted completion; exactly one lease remained. Evidence/linux-parked-gate-resume.json; strengthened rerun additionally executed a real read-only GET to the loopback CI fixture through the checker Bash tool and again resumed the identical lease/fork/worktree (evidence/linux-parked-gate-resume-readonly-ci.json). First driver run lacked the required goal→phase→task hierarchy and was correctly refused; second aged idle proof before a final activity epoch and did not trigger; corrected fixture waits for stable inactivity before aging proof. No product guard was relaxed. Hook modules/gate policy/cycle match current source byte-for-byte; later recovery_reconcile additions in MCP are outside this checkpoint and require final regression.
- Real Linux failed-CI negative E2E passed: checker performed a real read-only GET, reported status=failed, main refused recovery, recorded wait remained exact and the original single lease stayed waiting_input without a slot. No CI failure was treated as approval/success. Evidence/linux-parked-gate-failed-ci.json.
- Final integrated Linux real CLI rerun on /tmp/unlimited-final-20261207 passed both CI-success same-fork resume and CI-failed exact wait retention. All10 checked source files (both hooks, generated gate texts, MCP, gate cycle/policy, provider, presets, context setup, storage recovery) are byte-identical to current worktree. Evidence/linux-final-parked-gate-resume.json, linux-final-parked-gate-failed-ci.json and final-source-checkpoint.json supersede the earlier MCP-checkpoint limitation for these E2Es.
- Windows FileIO attribution preflight was denied with AccessDenied; no elevation attempted, no new Windows native CLI run. Strengthened CLI-free path guard passed, but historical writer remains unknown. Existing Linux container used as OS-isolated alternative (no host home mounted).
- Real CLI restart: same lease/host/worktree resumed and submitted in all recorded runs, but overall E2E failed because real-user `.claude.json` changed. Names-only comparison identified `promptQueueUseCount` and `projects`; writer attribution remains unknown. Do not count this E2E as passed, and do not rerun it until isolation/writer attribution is established.

# Final grouped regression checkpoint

Frozen changed-test run completed exit0: unit1045 OK (43 skipped), router45 OK, channel67 OK;1157 total,1114 executed,43 skipped. No failed group. All115 files in the frozen source/test hash manifest remain unchanged. Evidence/frozen-changed-tests-1157.txt and frozen-changed-tests-result.json. The separately launched final real-backend suite completed exit0:120 tests in1707.656s,117 executed passed and3 skipped; all115 frozen source/test files remain unchanged. Evidence/frozen-real-backend-120.txt and frozen-real-backend-result.json. Combined disjoint final runs:1277 total,1231 executed passed,46 skipped. The separate105-rework workflow evidence is not added to this total.

# Status

Implementation is in progress. Lifecycle and router recovery changes have executed tests and real fixture evidence; workflow reopen now also has a real browser confirmation/planning/no-approval result. The CielAiRouter output-preset and context-setup fixes preserve catalog/user output without false explicit provenance, with real CLI/server projection evidence. Narrow offline board-phase/operator-source repairs preserve originals and unknown outcomes; broader corruption families remain unresolved with exact required evidence in storage-recovery-finish.okf. Real Linux native gate-trigger, read-only CI success→same-fork/worktree resume and failed-CI→keep-wait E2E passed. StorageRequestError was moved to a shared leaf to remove an import cycle; architecture/guard/storage285 OK (42 skipped). Final frozen changed-file regression and real-backend run passed; this is not a claim that every repository test ran. Windows user-config writer attribution, the broad corrupt-state recovery gaps named above and deployment are incomplete. Nothing has been committed or deployed.
