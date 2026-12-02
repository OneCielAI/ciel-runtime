# Deployment log

## 2026-12-02

- Suites before commit (temp config, inherited `CIEL_RUNTIME_*` removed, stub/temp state only):
  - Windows, each `tests/test_work_parallel*.py` + `test_work_http_parallel_gaps.py` + `test_work_mod_write_gate.py`
    file in its own process (`run_counted.py`): failures 0, errors 0.
  - Linux Python 3.11 container (`ciel-runtime-test-py311`), the same 34 Work-parallel files: failures 0, errors 0.
  - Mutation checks and the Celly temp-copy replay: see [record](record.md).
- Release: `02df54a6974896dee332205ff6e5e8b352af1665`, npm beta `0.2.51-beta.20261202-143941.02df54a`, Actions 46905148516 success. Tarball SHA-512 `A0Ayvcs8gJtviUpHLqPpGTzpJKK7occh+cpepObOClwGid1DJ7MNfYtuiM1t+ENngr67dBUq0BhcJ9ZYrtEMXQ==`; all five changed runtime files matched Git bytes.
- Installed/hash-checked on four local roots (including Celly) and KOBE. Prody/Betty .12 installation failed twice before SSH banner exchange; not installed there in this attempt.
- Celly official `restart-router` failed at workspace config stat: WinError 5, `G:\ciel-bridge-service\AppData\Roaming\ciel-runtime\workspaces\52ea0f8a2296\config.json`. No ownership/ACL workaround used. Health still PID 67268, old fingerprint d6e81ab61372b9eb. File installation is NOT live activation.
- Later read: coordination 2,096,221 bytes, v17204. This alone was not evidence that the new cleanup ran.
- 15:41Z Celly router restarted under its owner account: 67268 → 72028 (router log `router_recovery_ready`).
- 16:07:36Z actual next worker question report (`n281`, lease `364b39ae…`) stored successfully; 16:07:37Z coordination v17230: 1,571,737 B, 443 runs, archive_dropped 2906 (before 2,096,794 B, 636 runs, archive_dropped 2711). This confirms live retention and a real question report, NOT a completion report. Later writes also succeeded (1,573,421 B observed). No live state JSON was edited by this session.
- Correction: ping to .12 had 100% packet loss while SSH later succeeded. Ping silence does not establish host/network outage; earlier messages calling .12 disconnected were too strong.
- Windows finalization rerun 123 passed +135 subtests; rework-worktree rerun 82 passed +54 subtests. Linux real-backend 120 ran /3 failures /4 skips; the same three fail on baseline 11b2608 and fixed 02df54a (3/3 comparison), so no newly introduced failure was established. Baseline defects remain open.
- Verification correction: shell test runners masked timeout exits through pipelines. Windows broad run completed only 33 files with counted success; finalization/rework-worktree timed out. Linux mod real-backend run also timed out without a counted summary. Do not treat those three incomplete runs as passing. Earlier Linux Work-parallel 34-file run did return counted success for every file.
