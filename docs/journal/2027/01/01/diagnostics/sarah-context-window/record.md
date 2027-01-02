---
type: diagnosis
title: Sarah 샌드박스의 컨텍스트 크기가 1,000,000으로 남는 원인
description: 게이트웨이를 872,000으로 바꿔도 실행 중 세션과 재시작에 반영되지 않는 이유
status: completed
timestamp: 2027-01-01T00:00:00Z
tags: [context-window, cielairouter, model-catalog]
---

## 관측 (운영 AAP, aap-pool-5c2d9059, 읽기 전용)

| 항목 | 값 |
|---|---|
| 실행 중 Claude (20:39 시작) | `--model ...[1m]`, `CLAUDE_CODE_MAX_CONTEXT_TOKENS=1000000`, 자동 압축 840000 |
| 20:39에 받은 카탈로그 | `_Walkie_Main_OneCiel` 1,000,000, `_Walkie_Main_Session` 872,000 |
| 21:18 게이트웨이 조회 | 두 모델 모두 872,000 |
| 작업공간 config.json | context_window 1,000,000 |
| 루트 config.json (11-24) | context_window 872,000. 이 작업공간의 라우터는 읽지 않는 값 |

## 원인

1. `cielairouter.catalog_model_configuration`이 실행할 때마다 `context_window`를 카탈로그의 `max_model_len`으로 덮어쓴다. 샌드박스 설정에 적은 값은 남지 않는다.
2. `ModelCacheLifecycleService._hydrate`는 `model-registry.json`을 나이 제한 없이(`max_age 0`) 받아들인다. 재시작해도 게이트웨이에서 다시 받지 않는다.
3. 실행 중인 Claude의 `[1m]`과 환경변수는 프로세스가 끝날 때까지 그대로다.

## 재현 (`evidence/restart_probe.py`, 격리 상태와 스텁 게이트웨이)

설정 872,000 → 첫 실행에서 1,000,000으로 덮임. 스텁을 872,000으로 바꾼 뒤 5분 안, 1시간 뒤 재시작 모두 1,000,000. 모델 목록을 강제 새로고침하면 872,000.

## 후속

코드는 [모델 한도 수정](../../fixes/model-limits/record.md)에서 고쳤다. 실행 중인 세션에는 적용되지 않는다.
