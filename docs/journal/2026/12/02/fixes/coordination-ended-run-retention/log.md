# Deployment log

## 2026-12-02

- Suites before commit (temp config, inherited `CIEL_RUNTIME_*` removed, stub/temp state only):
  - Windows, each `tests/test_work_parallel*.py` + `test_work_http_parallel_gaps.py` + `test_work_mod_write_gate.py`
    file in its own process (`run_counted.py`): failures 0, errors 0.
  - Linux Python 3.11 container (`ciel-runtime-test-py311`), the same 34 Work-parallel files: failures 0, errors 0.
  - Mutation checks and the Celly temp-copy replay: see [record](record.md).
