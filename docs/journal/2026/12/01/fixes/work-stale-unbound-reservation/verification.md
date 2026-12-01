---
type: verification
title: Release stale unbound workspace-less reservations after router crash
description: Release worker reservations left reserved+slot=True with host_id=None and workspace=None after a mid-prepare router crash (Andy n3281).
timestamp: 2026-12-01T16:28:00Z
tags: [work, parallel, reservation, slot-leak, andy]
---

# Problem Observed (Andy `n3281`, 2026-12-01)

Andy_Main reported lease `a44832cd4f4f46a2ada3d3ef8d9e55a1` (`n3281`, P3,
`work-auto-mx4u6lgm-zanupm0nvjq`) wedged in `state=reserved`, `slot=true`,
`host_id=null`, `workspace=null` since `15:07:00Z` (coordination `15:13:09Z`),
blocking P3 slot `1/1`.

Observed root cause:

1. During `work_parallel_workspace.prepare` on `a44832cd4f4f46a2ada3d3ef8d9e55a1`
   (`status="preparing"`, `git_dir=null`), the router process PID `76492`
   crashed at `15:14:37Z` (`0xc0000005` in `python314.dll+0x48bd5`), so neither
   `store.attach_workspace` nor the `except` rollback ran.
2. The owning Claude session PID `29800` stayed alive, so orphan reconciliation
   did not reclaim the lease.
3. `releaseLostReserves` in `ciel-work/hooks/register.js:4238` required
   `typeof lease.workspace_path === 'string' && lease.workspace_path`, skipping
   every `workspace_path === null` reservation indefinitely.

Separate finding on `n3059` (`ac09f0789ba74fcdf`):
- `tool_exposure_policy.py` on the router only filtered
  `EnterWorktree, ExitWorktree, PushNotification, ScheduleWakeup, WaitForMcpServers`
  (never `Write`/`Edit`/`Read`/`Glob`/`Grep`/`Bash`/`ToolSearch`).
- The subagent's own `prompt_snapshot` recorded by Claude Code at `15:32:54Z`
  already contained only 6 declared tools (`Agent`, `PowerShell`,
  `work_parallel_report`, `walkie_*`), while sibling fork `aeae471d18b4e153e`
  on the same models had `Write`/`Edit`/`Read`. This is a Claude Code
  per-subagent tool declaration state (likely across the `15:32:36Z` reload/resume
  boundary), not a router tool filter.

# Code Changes

- `ciel_runtime_support/work_parallel_mcp.py`: add
  `_release_stale_unbound_reservations(store, identity, host, observed_names)`
  called on complete `native_observe` batches. Releases `reserved` + `slot=True`
  worker leases with `host_id=None`, `workspace=None`, no matching live native
  agent name, non-foreign owner, and age >= 15 minutes (`900s`), cancelling the
  matching coordination run and closing P0 intents.
- `ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`: allow
  `releaseLostReserves` to also track and release own-process unbound
  `workspace_path === null` reservations after `UNBOUND_RESERVE_MS` when no
  reserve call is in flight and no native agent of that name exists.

# Verification

- RED before fix: `test_stale_unbound_reservation_without_workspace_is_released_on_observe`
  failed (stale workspace-less reservation remained `reserved+slot=True`).
- `ruff check`, `git diff --check`, `claude plugin validate ciel-work`,
  `claude plugin test ciel-work` (`102/102` pass): all green.
- Isolated Windows 7 suites: `409` run, `0` failures, `0` errors, `32` skipped.
- Existing Linux `py310` and `py311` containers (same 7 suites): both `409` run,
  `0` failures, `0` errors, `37` skipped.
