# Log

- **2026-12-05** — Published theta 3d0a76e (CI run 47545435986 all green); installed on Andy/Celly/Prody (666 checked, 11 changed, no restart). Celly notice id18624; Prody router not running (no live channel); Andy session no longer listed.
- **2026-12-05** — Expanded guard diagnostic families (`capacity`, `permission`, `work_mode`, `side`, `WorkPlanConflict`→`version`) with managed Korean recovery texts and registered-tool verification; 463 related tests OK.
- **2026-12-05** — Added archive browsing (`archives`, `archive-get`, own-conversation only, redacted) on MCP/REST/ctl/web/menu, and surfaced guard diagnostics in ctl text mode and web toasts; E2E 34/34; Windows unit shards 5,585 tests OK.
- **2026-12-05** — Published theta 151bfd3 (CI run 47505158726 all green, npm 0.2.51-theta.20261205-095620.151bfd3); installed on Andy, Celly, Prody (666 files hash-checked, 54 changed, no restart); notices sent (Andy msg, Celly id18542, Prody id9337).
- **2026-12-05** — Full Linux 4-group run (8,510 tests) caught two test assertions (`test_work_web_ui`, `test_work_settings_cli`); both updated and verified on Linux and Windows.
- **2026-12-05** — Fixed migration-apply re-run after cutover: authority-marked stores return `already` before comparing preserved legacy JSON; coordination authority now commits atomically with its import.
- **2026-12-05** — Bounded growth measurement caught Python 3.11/SQLite 3.42 `incremental_vacuum` freeing only 1 page under `execute()`; fixed with `executescript()`, reclaimed 1,368,064 / 1,650,688 bytes (82.9%).
- **2026-12-05** — Isolated storage surfaces E2E 27/27 after fixing the web Storage result view, storage-specific refusal guidance, the MCP schema and two import cycles.
- **2026-12-05** — Side/Work SQLite adapters, retention, migration coordinator and management surfaces implemented (not deployed).
- **2026-12-05** — Emergency line-budget patch 3aec6d8 published and installed on Andy, Celly, Prody.
