---
type: task
title: 포크 하위 에이전트·보조 요청 모델 유지 및 재개 포크 도구 누락 방어
description: Work 포크가 띄운 하위 에이전트와 보조(auxiliary) 요청이 메인 모델로 빠지던 누락 2건과, 메인 컴팩션 후 재개된 포크의 첫 턴에 도구 목록이 잘려 올라오던 문제를 수정.
tags: [ciel-work, ciel-work-gate, claude-router, fork, auxiliary, resume, tools]
timestamp: 2026-12-26T15:00:00Z
---

# 목표

1. Work 포크가 내부에서 띄운 하위 에이전트(depth-2 child)가 메인 모델로 떨어지지 않고 부모 포크의 우선순위 모델(P0–P5)을 유지한다.
2. 포크 에이전트에서 발생하는 보조(`auxiliary`)·컴팩션 요청이 메인 모델이 아닌 해당 에이전트의 포크 모델로 라우팅된다.
3. 메인 세션 컴팩션 등으로 `fork-context-ref`의 `parentLastUuid`를 해석할 수 없는 상태에서 재개된 Work 포크가 첫 턴에 잘린 도구 목록(`Agent`, `Read` 등 2개, `work_parallel_report`·`ToolSearch` 부재)으로 업스트림 모델에 전송되지 않도록 방어한다.

# 관측

격리 E2E([aux_e2e.py](evidence/aux_e2e.py))로 수정 전 동작을 재현했다([e2e-before.json](evidence/e2e-before.json), [e2e-before-unresolvable.json](evidence/e2e-before-unresolvable.json)):

- **누락 1 (하위 에이전트 모델)**: P3 포크(`stub-fork-p3`)가 띄운 depth-2 child 에이전트 요청이 `model=stub-model`(메인 모델)로 전송됐다. `ciel-work-gate`가 `parentId` 체인을 따라 부모 Work 포크의 모델을 상속하지 않았기 때문이다.
- **누락 2 (보조 요청 모델)**: P3 포크(`x-claude-code-agent-id` 동일)의 `request_class=auxiliary` 요청이 `model=stub-model`로 전송됐다. `turn.step` 모델 오버라이드가 `auxiliary` 요청에는 적용되지 않았고, 라우터도 에이전트별 최근 포크 모델을 기억해 적용하지 않았다.
- **재개 포크 첫 턴 도구 누락**: `fork-context-ref`의 `parentLastUuid`가 해석 불가할 때 재개된 포크의 Phase 2 첫 `subagent` 요청이 `tools_count=2`(`Agent`, `Read`)만으로 업스트림에 전송됐다. 이어진 exit-contract 재촉 턴에서는 전체 도구(`tools_count=83`)가 복구됐다.

# 수정

- `ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js`:
  - `classify()`와 모델 해석에서 depth-2 하위 에이전트가 부모 Work 포크의 소유 및 우선순위 모델을 상속하도록 보완.
- `ciel_runtime_support/agent_request_routing.py`, `ciel_runtime_support/claude_router.py`:
  - 라우터 프로세스 단위로 `(session_id, agent_id)`별 마지막 포크/서브에이전트 모델을 기록하고, 같은 에이전트의 `auxiliary`/`compaction` 요청이 메인 모델로 들어오면 기록된 에이전트 모델로 치환.
  - 활성 Work 포크의 `subagent` 요청에 `work_parallel_report`와 `ToolSearch`가 모두 없고 도구 목록이 비정상적으로 적을 때(재개 첫 턴 도구 미로드 상태), 업스트림 호출을 건너뛰고 관리 텍스트(`TOOLS_NOT_LOADED_TEXT`)로 1회 로컬 응답(JSON 및 SSE)을 반환해 다음 턴에서 전체 도구가 로드되도록 유도.
- `ciel_runtime_support/work_texts.py`:
  - 재개 포크 도구 미로드 안내 문구(`TOOLS_NOT_LOADED_TEXT`)를 관리 텍스트로 등록(오버라이드 가능).
- `tests/work_fork_gate_harness.mjs`, `tests/test_work_fork_gate.py`, `tests/test_agent_request_routing.py`:
  - depth-2 child 모델 상속, `auxiliary` 요청 에이전트 모델 유지, 재개 포크 도구 미로드 1회 로컬 응답(JSON/SSE) 및 관리 텍스트 오버라이드 회귀 테스트 추가.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 격리 E2E 일반 재개 (수정 전/후) | [aux_e2e.py](evidence/aux_e2e.py) (`before` / `after`) | 수정 전: child `stub-model`, aux `stub-model` ([before](evidence/e2e-before.json)). 수정 후: child `stub-fork-p3`, aux `stub-fork-p3`, Phase 2 `stub-fork-p3`, lease `submitted`, errors 0 ([after](evidence/e2e-after.json)) |
| 격리 E2E `parentLastUuid` 해석 불가 (수정 전/후) | [aux_e2e.py](evidence/aux_e2e.py) (`before-unresolvable` / `after-unresolvable`) | 수정 전: child·aux `stub-model`, Phase 2 첫 턴 `tools=2` 업스트림 전송 ([before-unresolvable](evidence/e2e-before-unresolvable.json)). 수정 후: child·aux 모두 `stub-fork-p3`, Phase 2 잘린 첫 턴은 라우터 로컬 응답으로 차단 후 다음 턴 `tools=83`으로 `work_parallel_report` 호출·lease `submitted`, router ERROR 0 ([after-unresolvable](evidence/e2e-after-unresolvable.json)) |
| 라우터·게이트 시험 (Windows) | `pytest` (11개 파일) | 116 passed, 20 subtests passed |
| 라우터·게이트·Work 시험 (Linux, py311) | Docker `ciel-runtime-test-py311` `pytest` (14개 파일) | 156 passed, 29 subtests passed |
| mod 시험·검증 | `claude plugin validate` / `test` (`ciel-work-gate`, `ciel-work`) | `ciel-work-gate` 14 pass, `ciel-work` 149 pass, validate 통과 |
| 정적 검사 | `ruff check`, `compileall`, `npm run check:docs`, `npm pack --dry-run` | 모두 통과 |

# 한계

- 라우터 프로세스가 재시작되면 메모리 내 `(session_id, agent_id) -> model` 기록은 비워지므로, 재시작 뒤 그 에이전트의 턴 요청이 한 번도 지나기 전에 도착한 `auxiliary`·`compaction` 요청은 요청에 적힌 모델 그대로 나간다. 이번 E2E에서는 그런 순서가 관측되지 않았다.
- 재개 포크 도구 미로드 로컬 응답은 무한 루프를 막기 위해 에이전트당 1회만 동작하며, 두 번째 요청부터는 업스트림으로 통과시킨다.

# 배포

- theta `0.2.51-theta.20261226-211520.aabfcbb`: run `52007607116`, 모든 게이트 통과 및 npm `theta` 발행.
- 로컬 HOME, npm 전역, Celly 3곳에 설치. 세 곳 모두 `ciel-work-gate` `claude plugin validate` 통과.
- 설치본(HOME)으로 같은 격리 E2E 2종을 실행해 모두 통과 확인:
  - 일반 재개([installed-e2e.json](evidence/installed-e2e.json)): child·aux·Phase 2 모두 `stub-fork-p3`, lease `submitted`, errors 0, router ERROR 0.
  - `parentLastUuid` 해석 불가([installed-e2e-unresolvable.json](evidence/installed-e2e-unresolvable.json)): child·aux `stub-fork-p3`, Phase 2 잘린 첫 턴 로컬 차단 후 다음 턴 `tools=86`으로 `work_parallel_report` 호출·lease `submitted`, errors 0, router ERROR 0.
- 라우터 재시작: 유휴 상태였던 9467(`ciel-barcode`), 9469(`e:\test1`), 9524(`ciel-runtime`) 재시작 완료(`0.2.51-theta.20261226-211520.aabfcbb` 확인). 9385(Celly)·9465(Walkie)는 모델 요청 처리 중이라 건너뛰었고, 9468은 이전 rollout과 같이 유지. 게이트는 claude가 시작할 때 불러오므로 실행 중인 세션은 다음 세션 재시작 때 적용된다.
