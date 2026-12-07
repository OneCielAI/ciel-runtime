# Change history

## 2026-12-07

- Fixed the sweep on SQLite ledgers (archive read raised TypeError) and reported unreadable archives; added SQLite-ledger regression tests.
- Verified the settings row, preview, apply and the router's automatic pass on an isolated real router; web screenshots added.
- Maintenance-apply wording on web, MCP and menu now names worktree removal.

## 2026-12-06

- Added `work_worktree_retention_days` (default 7, 0 = off) and the completed-worktree sweep, run hourly by the router and on demand through storage maintenance preview/apply.
- Added per-sweep check limit and a 24-hour recheck cache for retained worktrees.
- Local tests and related regression groups passed; no release yet.
