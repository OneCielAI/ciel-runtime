---
type: Record
title: Work parallel tool schemas — per-tool arguments and the worker report contract
description: What changed, the evidence (tests, real-CLI E2E against base and new, screenshots) and the QA verdict for the 2026-12-09 schema cleanup.
tags: [work, work-parallel, mcp-tools, schema, qa]
timestamp: 2026-12-09T07:30:00Z
---

# Change

Branch `fix/gate-checker-cleanup` (tracks `origin/theta`), base `68cd2d5`.

- `ciel_runtime_support/work_parallel_schemas.py`
  - `FIELDS`: one definition per argument. `TOOL_FIELDS`: the arguments each tool's model call uses.
    - `work_parallel_status`: none (host reads add `projection`, `host_id`, `models_only`, `for_model` outside the schema).
    - `work_parallel_configure`: `changes`, `expected_version`.
    - `work_parallel_run`: `item_id`, `priority`, `role`, `expected_version`.
    - `work_parallel_event`: main's events (fork_diagnose, recover_parked_worker, recovery_reconcile, ledger_takeover, main_takeover*, recover_ended_fork, prepare_parked_workspace, worktree_refs_update, cleanup/done): `event`, `lease_id`, `expected_version`, `reason`, `evidence`, `generation`, `detail_digest`, `recovery_request_id`, `clear_wait`, `expected_board_version`, `add_refs`, `remove_refs`, `workspace`, `remote_ref`, `cleanup_proof`, `plan_version`, `artifact`.
    - `work_parallel_report`: `lease_id`, `worker_token`, `event`, `evidence`, `artifact`, `detail`, `detail_digest`.
    - `work_parallel_item_review`: `lease_id`, `decision`, `decision_id`, `evidence`, `expected_finalization_version`, `expected_review_pin`, `findings`, `rework_instructions`, plus `qa_verdicts`, `evidence_checked`, `rework`. `work_workflow.review` reads these three and the `main_review` text names them, but the old schema did not declare them.
  - `TOOL_OVERRIDES["work_parallel_report"]`: `event` enum `question|completion|handoff`; `artifact` pattern `^[0-9a-f]{64}$` with a description; `detail` lists each kind's fields from `work_parallel_receipts._validate_detail`.
  - Removed from every model schema: `projection`, `host_id`, `models_only`, `for_model`, `attempt_id`, `dispatch_name`, `agent_id`, `state`, `proof`, `names`, `ids`, `rows`, `complete`, `recovery_outcome`, `recovery_ledger_after_version`, `attempt_receipt`, `recovery_kind`, `message_text`, `native_name`, `rollback_receipt_digest`, `operation_digest`, `related_lease_id`, `expected_evidence_version`, `source`, `scope`, `results`, `operation`, `preview_digest`, `observation`.
- `ciel_runtime_support/work_parallel_mcp.py`: a non-digest completion artifact is refused with "completion artifact must be only the 64-character lowercase SHA-256 hex digest of the result; put file paths in evidence".
- The tool descriptions and this error are code literals, as the other Work tool descriptions in this file already are. They are not in the managed prompt registry.
- Tests: `tests/test_work_parallel_mcp.py` (per-tool sets, host-only keys absent, size bound, report contract, path artifact refused then a digest accepted), `tests/test_work_parallel_legacy_reviewer.py` and `tests/test_work_parallel_rework_worktree.py` (assertions on the removed shared keys updated).

# Why host calls still work

The ciel-work host has always sent arguments that no schema declared: `_host`, `session_id`, and the reserve request's `item_title`, `item_ref`, `item_note`, `goal_title`, `item_path`. Real claude.exe passes them through `$.mcp.call`. The router's tool guard keeps unknown fields (`tool_schema._validate_and_fix_tool_input`). The E2E below shows the host's reserve, bind and `native_observation` (`rows`, `complete`, `expected_evidence_version`) working with the new schemas: `native_evidence_version` 2.

# Evidence

## Tests

| Run | Result |
| --- | --- |
| Windows, schema/MCP/launch/channel files (first pass) | 589 OK |
| Windows, after the report contract | 376 OK (11 files incl. parked bound/resume) |
| Linux py311 container, focused (first pass) | 589 OK |
| Linux npm test groups (first pass) | router 1751 OK, channel 649 OK, runtime 460 OK. Unit: 5860 run, 1 fail + 4 errors. All 5 needed `docs/journal` evidence files that the copied tree lacked; with `docs` added, those 2 files ran 5/5 OK. |
| Linux, every `tests/test_work_parallel*.py` + MCP/launch/channel/kobe/discovery, final files (sha256 matched) | 801 OK |
| `uvx ruff@0.15.22 check` on changed files, `npm run check:docs` | pass |

## Real launcher + claude.exe + both mods + router (loopback stub, isolated config)

Driver: [work-schema-cli-e2e.py](evidence/work-schema-cli-e2e.py). Results under `../../diagnostics/sandbox-gate-and-tools/evidence/schema-e2e*`.

- The stub plays main (plan → execute → status → item_review → event fork_diagnose) and the fork (report completion with `plan_version`, which the report schema no longer lists).
- `schema-e2e-final` (final code, `--bad-artifact-first --fork-delay=2`): `ok: true`.
  - The model request carried exactly `TOOL_FIELDS` per tool (plus the router's `session_id`).
  - The fork's first report sent `artifact: "mockups/fixture.html"`. claude.exe passed it through, and the router answered with the new format message. The fork's digest report was accepted. Main approved (`finalized`), leaf `done`, `fork_diagnose` answered, and every tool call got a result.
- Size in the router `tools/list`, base `b36c11e` vs final: the seven Work parallel tools went from 23,903 to 9,802 bytes, and the whole list from 77,167 to 63,066. The model request's seven tools went from 24,092 to 9,991 bytes.
- Base vs new, same driver without delay:
  - base `b36c11e`: 3 runs, all `ok`, 0 refused reports.
  - new: 4 runs. `new-3` and `new-4` were all `ok`; the first run (before a driver fix) completed the whole flow. Run `schema-e2e` (2nd) had refused reports (below).
- Screenshots (run `schema-e2e`, after main's review): [web-01](../../diagnostics/sandbox-gate-and-tools/evidence/schema-e2e/web-01-parallel-after-review.png) Parallel tab, "Main review (0)". [web-02](../../diagnostics/sandbox-gate-and-tools/evidence/schema-e2e/web-02-item-done-review-evidence.png) item `n3` done with main's approve evidence and the artifact digest.

## Observed, not caused by this change, not fixed

- In run `schema-e2e`, the stub fork's first report came 1.4 s after `work_execute` and was refused "worker lease is not active". A later fork's report came 0.1 s after its spawn and was also refused. The host re-dispatched, a third fork's report was accepted at 192 s, and main approved.
- `register.js` `parallelDirectSpawn` binds the lease (`event: bind`) only after `$.agent.spawn` returns. The fork can make its first model request before that. A report that arrives before the bind finds the lease `reserved`. This change does not touch `register.js` or the report state check.
- The race showed in 1 of 7 runs, all with an instant stub. Its real-model frequency is not measured.

## Field data behind the report contract

ciel-kimbob (`H:\ciel-kimbob`, theta `b36c11e`), all fork transcripts: 211 `work_parallel_report` calls.
- 154 refused "completion artifact SHA256 required". The forks sent a path, "path (SHA256: …)", "path sha256:…", or an extra `artifact_sha256` field.
- 22 refused "worker may only report question, completion or handoff" because they sent event `complete`.
- 4 other handoff refusals.
- 179 of the 211 artifacts were not a 64-hex digest.

# QA

| Done-when item | Result |
| --- | --- |
| Each tool lists only its model call's arguments | Done. Unit test plus the real request (`schemas_match_tool_fields: true`) |
| Host calls work with arguments outside the schema | Done. Real CLI: reserve, bind, native_observation, review roll-forward |
| Tests (Windows, Linux, CI ruff, npm groups) | Done. Unit group's 5 tree-copy failures re-run green with `docs` |
| Real CLI: dispatch, report, item_review, event, no drop, screenshot | Done (`schema-e2e-final`, web-01/02) |
| theta published and installed, installed smoke | Done (Release below) |

# Release

- Pushed `b9ad7ab` to theta. Publish run [48250190727](https://github.com/OneCielAI/ciel-runtime/actions/runs/48250190727).
  - Attempt 1: `test (unit, 3/3)` failed on `test_side_real_backend.test_a_lost_prompt_lease_call_never_lets_two_processes_submit`: `afterFirst` wake prompts were (1, 0), expected (1, 1).
  - That test drives `side-intake.js` against the side backend. This change touches neither. The same file ran 8 times in a row on the Linux container and all passed.
  - The failed job was re-run (attempt 2): every job passed, including publish.
- npm `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261209-073629.b9ad7ab`, gitHead `b9ad7ab6896bc84d7ef327ad5df9440b88e63ffd`, dist-tag `theta`. beta, nightly and latest are unchanged. The sha512 integrity was checked against the tarball before install ([published-theta.json](evidence/release/published-theta.json)).
- Hash-checked install, no restart:

| Target | Version | Checked | Changed | Smoke |
| --- | --- | --- | --- | --- |
| `C:\Users\djlov\.local\share\ciel-runtime-4448e093…` (CIEL_RUNTIME_HOME) | b9ad7ab | 664 | written on attempt 1 | per-tool fields, 8,662 bytes, report contract: pass |
| `C:\Users\djlov\AppData\Roaming\npm\node_modules\@one-ciel-ai\ciel-runtime` | b9ad7ab | 664 | written on attempt 1 | pass |
| `G:\ciel-bridge-service\.npm-global\…\ciel-runtime` (Celly) | b9ad7ab | 664 | written on attempt 1 | pass |
| Prody u41 `.npm-global\…\ciel-runtime` | b9ad7ab | 664 | 5 | pass (2nd SSH attempt) |

- The deploy script's first run wrote the three local installs and then stopped on a Prody SSH timeout. Its re-runs found them current (`changed: 0`). Smoke evidence: [installed-local-smoke.json](evidence/release/installed-local-smoke.json), [installed-prody-smoke.json](evidence/release/installed-prody-smoke.json).
- Running routers keep the code they started with, so the change applies only after each router restarts. At 07:5xZ kimbob 9466 was on `b36c11e`, and local 9465/9524 on `c0b7406`. None were restarted.
