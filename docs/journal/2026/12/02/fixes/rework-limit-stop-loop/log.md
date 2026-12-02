# Deployment log

## 2026-12-02

- Commit `11b260824608d4eee5370d4f5ec45185f620c963` (`fix(work): do not loop Stop or wakes on rework-limit-exhausted pending reviews`).
- Public npm `beta`: [Actions run 46809074788](https://github.com/OneCielAI/ciel-runtime/actions/runs/46809074788) succeeded; version `0.2.51-beta.20261202-042016.11b2608`, matching `gitHead` and tarball `sha512-YRvw62ZdjCJD52DuiDhrSDqhdMSDqtGCFznjVZn0hAExAA/VLSweX8B7QB5iMREiwcpFxMR02egYv5UakQCexw==`; all 3 changed runtime files matched their Git blobs byte-for-byte.
- RED:
  - Isolated `origin/feature/priority-models` (`d2112e4`): `test_pending_review_projection_marks_rework_limit_reached_and_clears_when_raised` failed with `AssertionError: None is not true`.
  - Native plugin test (`ciel-work`): `rework-limit-exhausted pending review does not loop Stop across turns or version bumps` failed with `Expected: [] Received: ["353d1ea71a275a9bd22d77398f4a60a1"]`.
- GREEN:
  - `ruff check` clean; `git diff --check` clean.
  - Native `claude plugin validate` + `claude plugin test ciel-work`: 105 pass, 0 fail.
  - Windows isolated suite (`test_work_parallel_mcp.py`, `test_work_http_parallel_gaps.py`, `test_work_mod_write_gate.py`): 263 ran, 0 fail, 0 error, 32 retired skips.
  - Linux Python 3.11 container (`test_work_parallel_mcp.py`, `test_work_http_parallel_gaps.py`, `test_work_parallel_native.py`, `test_work_parallel_finalization.py`): 204 ran, 0 fail, 0 error, 7 skips.
- Installation (hash-checked across 8 roots: 4 local, KOBE, Prody, Betty, Poseidon `CraftAnything/.npm-global`): all 3 files matched `c175d67` base before apply and verified post-apply (`register.js:d975e8f6b556`, `work_http_controller.py:fcd840590d5e`, `work_parallel_mcp.py:e2b4f7936ab8`).
- Official `restart-router` live activation (brief HTTP/MCP reconnect; no operational state files edited):
  - Andy: PID `72528` → `71260`, `/health ok=True`; live `/ca/work/api/v1/parallel` verified `n3244` now projects `rework_limit_reached: True`, `state: 'pending'`, `decision: None`, same `review_pin`.
  - KOBE: PID `5980` → `11384`, `/health ok=True`
  - Prody: PID `9532` → `3188`, `/health ok=True`
  - Betty: PID `8668` → `10924`, `/health ok=True`
  - Poseidon: PID `9780` → `20476`, `/health ok=True`
  - Celly: PID `67268` not restarted (cross-account ownership boundary; files installed on disk only).
- Note: `register.js` Stop-hook change activates in each `claude.exe` on CLI reload/restart; Andy's currently running `claude.exe` (PID `52220`) requires a session restart to load the new hook.
