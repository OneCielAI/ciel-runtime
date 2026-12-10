---
type: work-record
title: The Work board records each fork's dispatch, due and real start time
description: Every Work item keeps fork_starts records (dispatched, start delay, due, started or released) written by the router at reserve, bind and release
tags: [work, parallel, dispatch, start-delay, board]
timestamp: 2026-12-10T22:00:00Z
---

# Goal

User order, 2026-12-10: "포크가 디스패치되서 처음 시작시간적용이되면.. 실제
시작시간이 언제인지 워크보드에 업데이트해놔서 나중에 쉽게 참조 추적할수있도록추가".
Once a dispatched fork's priority start delay applies, the Work board keeps the
time the fork really started, so it can be looked up and traced later.

# Change

- New `ciel_runtime_support/work_fork_start_trace.py`. Each Work item node keeps
  its newest 8 records in `fork_starts`, one per lease:
  `dispatched_at`, `start_delay_seconds`, `scheduled_at` (due), `started_at`
  (the native fork launched and bound) or `released_at` (the reservation went
  back before any fork started), with `lease_id`, `priority` (P0 for an
  effective-P0 launch) and `role`.
- The router writes them: `_dispatched()` on every reservation result
  (reserve, reserve_next, the P0 launch shape, rework_dispatch), right after the
  ledger bind commits (`store.bind`, the one bind every host launch path uses:
  worker, P0, rework, recovery), and at the release of an unbound reservation.
  A bind replay writes nothing.
- `WorkPlanStore.transaction(host_fact=True)`: may change only nodes'
  `fork_starts` and keeps the board version and `updated_at`. A start record is
  not a plan change, so main's next `expected_version` and every approval stay
  valid. The approval fingerprint covers only id, parent, title, note and ref.
- `work_plan_tree` normalization keeps well-formed records and drops malformed
  ones instead of refusing the board.
- A record never blocks the dispatch, launch or release it describes; a failure
  is logged as `work_fork_start_trace_failed`.
- Shown on: the web Work console node panel ("Fork starts"), REST
  `/ca/work/api/v1/board` nodes, `ciel-runtimectl work item ITEM --json`
  (`node.fork_starts`, noted in `docs/CLI-Reference.md`), and the
  `work_status` JSON/detail nodes main reads.

# QA

- Unit `tests/test_work_fork_start_trace.py` (7): real board store records
  dispatch/start/release without a version change; replayed dispatch and second
  start do not rewrite; newest 8 kept, malformed dropped; a host-fact
  transaction refuses any other change; a failing board never blocks; the
  router records reserve → bind (P1 60 s) and reserve → release.
- `tests/test_work_web_ui.py`: the node panel renders the records.
- First Linux run (unit group, 5925 tests) found 9 failures from this change,
  all fixed:
  - import cycle `work_plan_tree → work_fork_start_trace → work_plan_tree`
    (`resolve_item_id`): the trace now matches the lease's exact item id.
  - a bind replay changed the board (`[['board']]` in two real-backend rework
    tests, and the durable-bytes check of three idle-observation subtests): the
    start was recorded after both bind branches, so a replay after a bind whose
    later steps failed wrote `started_at`. It is now recorded once, right after
    the ledger bind commits.
  - `test_question_wait_is_not_faked_from_missing_or_malformed_detail` (3
    cases) read the board before its fixture reserved and bound a lease, so the
    new records showed up as a board change. The test now reads the board after
    the fixture and still proves the report itself writes nothing.
- Real-launcher E2E (isolated config, loopback stub, real router + Claude Code +
  ciel-work; [driver](evidence/fork-start-trace-cli-e2e.py)):
  - Run 1 ([evidence](evidence/cli-e2e-run1-defect/)) found a defect the unit
    tests missed: the router hands `run()` the per-session `WorkSessionStore`,
    whose `transaction` did not pass `host_fact` on. The record failed with a
    TypeError, was swallowed by design, and the board stayed empty (the driver
    timed out waiting for `fork_starts`). Fixed in `work_session_lineage.py`;
    `test_the_session_board_store_the_router_uses_takes_host_facts` covers it.
  - Run 2 ([result](evidence/cli-e2e/result.json), `ok: true`): P3 delay 20 s;
    lease `98d945d4…` reserved; REST board node n3
    ([node](evidence/cli-e2e/board-node-n3.json)) recorded dispatched 0.33 s
    after the reservation was seen, due exactly 20.0 s later, started 20.3 s
    after dispatch; the fork's first model request reached the stub 1.16 s
    after `started_at`; board version stayed 1; `ciel-runtimectl work item n3
    --json` ([output](evidence/cli-e2e/ctl-work-item-n3.json)) equals REST.
  - Web console on the live session: the n3 panel shows "Fork starts (1) …
    Started 4:01:14 PM (20 s after dispatch)" at 1280 px and 390 px
    ([desktop](evidence/cli-e2e/web-desktop-fork-starts.png),
    [phone](evidence/cli-e2e/web-phone-fork-starts.png),
    [box](evidence/cli-e2e/web-fork-starts-box.png)).
  - Run 3 on the final code (start recorded at the ledger bind commit)
    ([result](evidence/cli-e2e-final/result.json), `ok: true`): due exactly
    20.0 s after dispatch, started 21.35 s after dispatch, the fork's first
    model request 0.21 s after `started_at`, board version 1, ctl equals REST,
    and both live `~/.claude` files unchanged.
  - Run 2 guard: `~/.claude/settings.json` unchanged. `~/.claude.json` changed during
    the run (mtime 16:01:33 local); it holds no entry for this run's workspace,
    the run's own isolated `.claude.json` was written at 16:01:31, and the live
    operator session also writes that file, so the hash check cannot attribute
    the change to the run.
