---
type: task
title: 재개된 포크의 모델 유지 — spawnedBy 누락 보완
description: 세션 재시작 후 재개된 포크에서 claude가 spawnedBy를 비워 보내 ciel-work-gate가 Work 포크로 분류하지 못하던 문제. spawn 기록과 Work lease host_id로 소유를 판별해 P3 포크 모델을 유지.
tags: [ciel-work, ciel-work-gate, fork, resume, model]
timestamp: 2026-12-26T00:00:00Z
---

# 목표

세션 재시작 후 재개된 Work 포크가 메인 모델로 떨어지지 않고 설정된 포크 모델(P3)을 유지한다.

# 관측

- `test1` 재개 세션에서 재시작 전에는 포크가 P3 모델로 실행됐으나, 재시작 직후 재개된 포크는 메인 모델로 실행됐다.
- 진단 로그([gate-diagnostics.txt](evidence/gate-diagnostics.txt))에서 `claude 2.1.358`의 `agent.list` 응답 비교:
  - 재시작 전: `{"spawnedBy":"ciel-work","type":"fork","name":"work-auto-...","kind":"local_agent","taskStatus":"running"}`
  - 재시작 후: `{"type":"fork","name":"work-auto-...","kind":"local_agent","taskStatus":"running"}` (`spawnedBy` 필드 없음)
- `ciel-work-gate`의 `classify()`는 `row`가 존재할 때 `row.spawnedBy === 'ciel-work'`만 검사했기 때문에, 재개된 포크를 `other`로 분류하고 `turn.step`의 포크 모델 오버라이드를 적용하지 않았다.
- 언제부터: 수정 전 코드로 같은 E2E를 claude 2.1.351·2.1.356·2.1.357에서도 돌렸고 모두 재시작 후 메인 모델로 떨어졌다([2.1.351](evidence/e2e-before-claude-2.1.351.json), [2.1.356](evidence/e2e-before-claude-2.1.356.json), [2.1.357](evidence/e2e-before-claude-2.1.357.json)). 이 PC에 있는 가장 오래된 claude가 2.1.351이라 그 이전은 확인하지 못했다. 게이트의 `spawnedBy === 'ciel-work'` 규칙과 우선순위별 포크 모델은 2026-11-14(`d69ca83`, `f045f24`)에 들어왔다.
- 함께 제보된 보고 도구(`work_parallel_report`) 문제는 런타임 결함이 아니라, 재시작 전에 이미 로드된 도구를 모델이 없다고 잘못 판단한 경우였다.

# 수정

- `ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js`:
  - `classify()`에서 `row`가 있고 타입이 Work 소유 타입(`fork`, `FRESH_SIDE_TYPE`, `FRESH_CHECKER_TYPE`)일 때, `row.spawnedBy`가 비어 있으면 다음 두 가지 엔진 ID 기반 근거로 소유를 판별한다(모델이 임의로 정한 이름은 사용하지 않음):
    1. 같은 프로세스 내 `ciel-work`가 스폰한 `spawns` 기록(`agentId` 일치)
    2. 라우터 `work_parallel_status` (`projection: 'gate'`, `host_id: agentId`)의 활성 lease 중 `lease.host_id === agentId` 일치 (`boundToLease()`, 30초 TTL 캐시)
  - `row.spawnedBy`가 다른 값으로 명시된 에이전트는 여전히 `other`로 분류한다.
- `tests/work_fork_gate_harness.mjs`, `tests/test_work_fork_gate.py`:
  - `spawnedBy` 없이 `agent.list`에 올라온 재개 포크가 `host_id` lease 일치 시 포크 모델을 적용받고, lease가 없거나 다른 spawner가 명시된 경우에는 적용받지 않는 회귀 테스트 추가.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 재시작 전후 모델 재현 (수정 전) | [restart-fork-model-e2e.py](evidence/restart-fork-model-e2e.py) (실제 런처 + claude.exe + stub) | 재시작 전 `stub-fork-p3`, 재시작 후 `stub-model`로 하락 ([e2e-before.json](evidence/e2e-before.json)) |
| 재시작 전후 모델 검증 (수정 후) | 같은 E2E 스크립트 | 재시작 전후 모두 `stub-fork-p3`, 동일 lease `submitted` 완료 ([e2e-after.json](evidence/e2e-after.json)) |
| 회귀 시험이 수정 전 코드에서 실패하는지 | 수정 전 `register.js`로 `pytest -k resumed` | 실패 (`'model-p2' != 'ciel-runtime-p-main'`), 수정 후 통과 |
| 게이트·포크 모델 시험 (Windows) | `test_work_fork_gate.py`, `test_work_fork_models.py` | 58 passed |
| Work 시험 전체 (Linux, py311) | `tests/test_work_*.py`, `test_side_work_decision.py` | 2102 passed, 125 skipped (첫 실행 4개는 복사에서 뺀 시험 자료 때문에 실패, 자료를 넣고 4 passed) |
| 게이트 시험 (Linux, py311) | 위 두 파일 + `test_work_parallel_gate_presence.py` | 70 passed |
| mod 시험·검증 | `claude plugin test` (`ciel-work-gate` / `ciel-work`), `validate` | 14 pass, 149 pass, 통과 |
| 정적 검사 | `ruff check`, `compileall`, `check:docs`, `npm pack --dry-run` | 통과 |

증거: [수정 전 E2E](evidence/e2e-before.json), [수정 후 E2E](evidence/e2e-after.json), [진단 로그](evidence/gate-diagnostics.txt), [E2E 스크립트](evidence/restart-fork-model-e2e.py).

# 한계

- `boundToLease()` 조회 시 라우터에 일시적으로 접근할 수 없으면 30초 동안 `false`로 캐시된다.
- 재개된 포크가 Work lease에 바인딩되어 있지 않고 `spawns` 기록도 없는 경우(`spawnedBy` 누락)에는 보수적으로 `other`로 분류한다.

# 배포

- theta `0.2.51-theta.20261226-080024.3d1b165`: run 51917012273, 모든 게이트 통과. 80eb6e3 대비 제품 코드 변경은 `ciel-work-gate/hooks/register.js` 하나.
- 로컬 HOME, npm 전역, Celly에 설치. 세 곳 모두 `claude plugin validate` 통과.
- 설치본(HOME)으로 같은 재시작 E2E를 돌려 재시작 전후 모두 `stub-fork-p3` 확인: [결과](evidence/installed-e2e.json).
- `E:/test1`(9469)은 설치 후 02:11에 새로 시작돼 새 게이트를 HOME 설치본 경로에서 불러옴.
- 재시작: 9524(이 작업공간). 9385(Celly)·9465(Walkie)는 모델 요청 처리 중, 9468은 이전 rollout과 같이 건드리지 않음. 게이트는 claude가 시작할 때 불러오므로 실행 중인 세션은 다음 세션 재시작 때 적용된다.
