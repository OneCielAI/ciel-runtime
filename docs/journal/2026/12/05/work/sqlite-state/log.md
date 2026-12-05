# Log

- **2026-12-05** — Full Linux 4-group run (8,510 tests) caught two test assertions (`test_work_web_ui`, `test_work_settings_cli`); both updated and verified on Linux and Windows.
- **2026-12-05** — Fixed migration-apply re-run after cutover: authority-marked stores return `already` before comparing preserved legacy JSON; coordination authority now commits atomically with its import.
- **2026-12-05** — Bounded growth measurement caught Python 3.11/SQLite 3.42 `incremental_vacuum` freeing only 1 page under `execute()`; fixed with `executescript()`, reclaimed 1,368,064 / 1,650,688 bytes (82.9%).
- **2026-12-05** — Isolated storage surfaces E2E 27/27 after fixing the web Storage result view, storage-specific refusal guidance, the MCP schema and two import cycles.
- **2026-12-05** — Side/Work SQLite adapters, retention, migration coordinator and management surfaces implemented (not deployed).
- **2026-12-05** — Emergency line-budget patch 3aec6d8 published and installed on Andy, Celly, Prody.
