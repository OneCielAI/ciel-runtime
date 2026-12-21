---
type: Repair journal
title: Work SOW and fork continuation repair
description: Verify configurable new-item SOW references, worker role continuity, reference changes and recovery of unfinished work.
timestamp: 2026-12-21
tags: [work, sow, schema, skill, recovery, compaction]
---

# Goal

Implement the user's requested creation-time `sow`, later updates, bundled usage hints, running-worker change notices and separate rework SOW addenda. Latest explicit setting request: `work_sow_requirement=optional|required`, default optional; require a reference only for new items when selected. Add worker role guidance, not a blanket nested-agent prohibition. Diagnose and repair failed-fork takeover and reopened-parent starvation, then publish theta and verify installed packages.

# Confirmed defects

- Nested `children[].sow` was not advertised by MCP schema and was silently lost in shared tree creation. Top-level `sow` and later updates already existed.
- n603's native compaction omitted worker-only scope and stop-after-report instructions; its continuation broadened to sibling items. See `docs/journal/2026/12/20/diagnostics/n603-postcompact-role-drift/record.md`. The new managed worker reminder is present at assignment and restored by the companion's compaction hook. It does not refuse Agent calls.
- Barcode n192 and n204 had native failed while ledger state remained running. Diagnosis returned no recovery action. n192's explicit main takeover failed because the generated workspace diff_stat was 4,709 characters while the receipt accepts 2,000. New diagnosis advertises existing main takeover / exact-agent resume options; takeover clips its generated summary before receipt validation.
- After isolated n630 completed, its ancestors auto-completed. Main reopened n604/n569 while their only child was done. The scheduler enumerated structural leaves only, so it reported no work despite unfinished parent status. Shared execution-item enumeration now includes reopened parents with completed children, and feeds continuation, readiness, P0/P1-P5 dispatch, focus, progress and priority diagnosis.
- Local router messages requests injected pending external channel input without inspecting native agent headers. Native subagent/workflow/auxiliary/side_reply requests now skip pending channel injection and cursor commit. This does not strip inherited parent history.

# Behavior

- Setting `work_sow_requirement` is exposed through the shared settings path (menu, slash settings, web/REST, MCP, ctl). Default optional. Required accepts own or nearest inherited nonempty reference; no file existence/format checks, no retroactive execution/update/review gate. Failed creation is atomic.
- SOW revisions stream-hash actual contents and retain reference/provenance/status. Existing 15-second host observation sends the changed reference to its exact running native worker and only acknowledges a delivered message. Missing/unreadable and removal are represented distinctly; unchanged revisions do not repeat.
- Rework API accepts optional `sow_addendum` and keeps original item SOW. Separate digest-keyed attachment sidecars preserve frozen finalization/stranded row compatibility and idempotent decisions.
- The bundled Work skill explains creation, nested children, updates, optional/required behavior, fork references and separate rework addenda.

# QA

- Windows: source regression pass (327 tests); settings/REST/architecture pass (416 tests, 42 skipped).
- Final Linux sweep: 641 tests (47 skipped) and 25 router tests passed; see `evidence/work-final-linux-latest.txt`.
- Real engine plugin validation passed; ciel-work 140/140 and companion 12/12 passed, including running-worker SOW update/refusal retry/removal and role restoration after compact.
- Real `claude.exe` skill invocation against loopback stub advertised the skill and delivered its SOW practice body. The former exact non-gate sentence intentionally changed to describe the operator's required setting.
- Real `ciel_runtime.py serve` + MCP socket driver verified optional default, required atomic refusal, creation/nested references, updates and reopened-parent executable work using temporary state and stub-only credentials.
- Product ruff, diff whitespace and docs metadata checks passed. Raw pytest runs are not used for final verification; grouped runner clears inherited live runtime pointers.

# SSE evidence boundary

Celly image #6 messages 181564/181565 entered main's queue at 01:10:56/01:11:16 UTC, absorbed into main at 01:15:12, and were already in the parent snapshot identified by the 01:16:11 worker's `fork-context-ref`. They do not appear as subsequent input in that worker's own transcript. This case is inherited history, not proof of a new direct SSE delivery. The header-based router repair prevents fresh pending input on identified agent requests; clients omitting native identity remain indistinguishable from main. No guarantee is claimed for stripping inherited history.

# Release status

Source commit `89e2d3a` reached theta, but publish run `50734359115` failed before publication. Three Python-hosted Node harnesses copied a fixed four-file list and omitted newly imported `sow-updates.js`; CI reported `ERR_MODULE_NOT_FOUND`. All three now copy the complete hook JavaScript module directory, retaining the real module import and scenario assertions. The Node harness's fresh-instance reload helper also copies all hook modules. The repaired write-gate/observatory suites passed on Linux (248 tests, 32 skipped, 103.766s) and Windows (248 tests, 32 skipped, 241.794s). Final source rechecks passed 415 unit tests (5 skipped), 10 router tests, 22 packaging/settings/text tests, and six real router/MCP socket checks. Full real-backend scenarios passed (121 tests, 3 skipped, 1104.623s), including the prepared previous-version compatibility source. Combined harness run passed (369 tests, 36 skipped). No blanket child-spawn gate added and no live sandbox ACL changed.

## Published and installed — 2026-12-21

- Release commit: `ebfe0013760e86628cca07bded462945730c30b1` (includes product changes from `89e2d3a`).
- Publish CI [50737633590](https://github.com/OneCielAI/ciel-runtime/actions/runs/50737633590): all ten jobs successful, including Python minimum, three unit shards, real backend, router, channel, runtime, quality and publish. Evidence: `evidence/ci-release.json`.
- npm theta: `0.2.51-theta.20261221-060317.ebfe001`; registry gitHead matches release commit and installer verified tarball SHA-512 integrity. Evidence: `evidence/npm-release.json`.
- HOME, user npm, Celly and Grant package directories all updated with backups. HOME local MCP/stranded overlays were three-way merged; unchanged local parallel overlay retained. No merge conflict or discarded overlay. Evidence: `evidence/installed.json`.
- Each installed package passed six real Work/MCP socket checks plus four real protocol/tool-name roundtrip checks (40 installed socket cases total), with isolated temporary state and stub-only credentials. Bundled skill and both mod files match source. Evidence: `evidence/installed-qa.json` and per-install result files.
- Ownership-checked `restart-router` succeeded for running ports 9466, 9467, 9468 and 9469. Separate final health reads confirmed all four are healthy and report the exact published version. Ports 9465 and 8872 were offline and deliberately not started or signalled. Grant package installation/isolated QA passed, but live Grant adoption is not claimed while offline. Evidence: `evidence/router-adoption.json`, `evidence/router-health-final.json`.

## Completion and remaining evidence boundaries

Theta publication, four local package installations, installed socket QA and adoption by all four observed running local routers are verified. Existing CLI processes' hot-reload adoption of the modified hooks was not measured by these health reads; installed mod files and real engine/source tests are the evidence, not a claim that every existing fork reloaded. No universal automatic failed-fork restart guarantee is asserted: this release repairs diagnosis and the explicit takeover receipt failure. The image #4 worker status identity error remains without a verified causal repair in this change. SSE identity/header limitations are recorded above.
