# Deployment log

## 2026-12-01

- Commit `e235313efc9f02f295dadad487d154ce63430051` pushed to `beta`. Actions run `46741441038` succeeded; public npm `0.2.51-beta.20261201-204635.e235313` verified with matching full `gitHead`, tarball SHA-512 integrity, and byte-equal Git blobs.
- Live Andy pilot observed: Andy's hot-reloaded `ciel-work` hook delivered the `instructions_required` prompt (`20:48:00Z`), and Andy Main called `work_side_investigation` to persist 16 per-item investigation instructions (`turn-investigation.json` `version: 2`, `instructions_count: 16`). First actual read-only investigator report round has not yet completed and remains tracked separately.
- Linux py311 and py310 affected regression suites: 256 run each, 0 failures, 0 errors, 1 skipped; follow-up same-workspace `scope_disabled` isolation rechecked on Windows, Linux py311, and Linux py310 (35 run each, 0 failures, 0 errors, 0 skipped). Ruff clean on all changed Python files.
- Hash-checked overlay `e235313` installed on all 7 approved roots (4 local, KOBE u24, Prody u41, Betty u42); preflight matched `a939e43` base + absent `work_turn_investigation.py`, and post-write SHA-256 matched on all 12 files (`work_turn_investigation.py:fb0f7425795f`, `work_mcp_tools.py:c7f5d7f2134c`, `side_intake_mcp.py:457bb3ca1b20`, `ciel-work/register.js:63b9690df817`, `ciel-work/side-intake.js:296febf1884c`, `ciel-work-gate/register.js:ba049370f4f9`, etc.). Local installed `claude plugin validate` passed on both `ciel-work` and `ciel-work-gate`.
- Andy router (`g:\ciel-walkie`, port 9515) restarted via official `ciel_runtime.py restart-router`: PID `50408` → `48276`, `/health ok=True`, `active_client_pids: [52220]` (side effect: brief MCP/HTTP reconnect).
- Official REST CAS `settings-update` on Andy (`9515`): `work_turn_investigation_scopes = ["claude:feeac3ad-b623-4b36-abfe-a3dd7b678c20"]`, `work_gate_check_minutes = 10`, read back verbatim (`work_side_intake_enabled: True` unchanged).
- Confirmed disabled on every other host/session (no changes or restarts on them):
  - Celly (`9385`): `work_gate_check_minutes: 0`, `work_side_intake_enabled: False`
  - KOBE (`9779`): `work_gate_check_minutes: 0`, `work_side_intake_enabled: False`
  - Prody (`9592`): `work_gate_check_minutes: 0`, `work_side_intake_enabled: False`
  - Betty (`9564`): `work_gate_check_minutes: 0`, `work_side_intake_enabled: False`
  - This session (`bd5f642b3583`): `work_gate_check: null`, `work_turn_investigation: absent` (default off)
- Unverified live effects (reported separately):
  - `e235313` public npm tarball verification is still running (`46741441038`).
  - Andy's already-running Claude CLI process may still hold the pre-edit JS hooks (`register.js`, `side-intake.js`, `ciel-work-gate/register.js`) until its next reload/resume; an actual live Andy instruction submission + read-only investigator report round has not yet been observed.
