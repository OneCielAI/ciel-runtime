---
type: Diagnostic journal
title: Test1 current Work usage
description: Verify whether Test1 is using Work and distinguish planning from a spawn failure.
timestamp: 2026-12-17
tags: [test1, work, dispatch]
---

## 목표

현재 세션의 Work 설정, 후보 상태와 실제 디스패치 증거를 확인한다. 세션 설정과 작업 트리는 변경하지 않는다.

## 확인 및 QA

- 현재 Test1 세션은 `ea91d74c…`, 루프백 라우터 `9468`의 실행 버전은 `0.2.51-hotfix.e3a2d55`다. 이전 세션 ID는 이 라우터의 Work 조회에서 422였다.
- 전사에서 `work_plan_set`으로 목표 `n150`을 등록했고, `work_execute` 두 번(20:36:25Z, 20:41:20Z)이 최소 계획 깊이 조건으로 거절됐다. 20:41:32Z에 `n159`를 추가했다.
- 20:43:56Z 읽기 전용 REST: 보드 v152, Work 활성, 자동 승인, `planning`, `ready=true`. P3 미완료 8개는 계획 단계로 분류돼 실행 후보에 없고, 해당 슬롯 1개와 전체 슬롯 2개는 비어 있다. 예약 및 확인된 실행 포크 모두 0, 종료된 포크 2개. 최근 메인 전사에는 Edit/Bash 직접 실행이 있다. 이 시점의 원인은 예약 후 native spawn 실패가 아니라 목표가 실행 단계에 진입하지 않은 것이다.
- 20:44:31Z 보드 v153 `executing`, 20:44:41Z `n159` P3 예약 1개를 확인했다. 해당 시점에 새 native 시작 확인은 0이다. 위의 읽기 전용 확인 중 목표가 실행 단계로 전환됐다.
- 사용자 화면 #101: `처리중`, `FORKS 0 running`, P3 슬롯 점유, 하단 native 포크 없음. `n159` 예약 20:44:35 → 메인의 완료 20:44:52 → 예정 20:49:35 → 미발사 해제 20:49:37. `n158` 예약 20:49:44 → 완료 20:51:10 → 예정 20:54:44 → 미발사 해제 20:54:51. 두 `started_at` 모두 null이고 해당 구간 세션의 새 native agent 전사도 없다. 이 두 건은 화면 표시 누락이 아니라 실제 미발사다. 20:55:38 재조회 시 예약 0, 확인된 포크 0.
- 사용자 화면 #102의 Kimbop은 별개다. 하단 `n259`/`n260` native 포크가 표시되고 `n259`의 native 전사에서 과거 Bash/Edit와 20:46:37Z `Request timed out`을 확인했다. 20:47:43Z에 재시도 메시지 수신. 20:55:38Z `n259`는 오류 복구 대기, 오류 이후 새 실행 진전은 미확인. 같은 시간대 Kimbop 라우터의 SGLang 요청에서 600초 504 다수, SGLang 서버에서 20:55:30Z 대기 7개·pending token 약 457만 확인. 개별 504와 `n259`의 1:1 연결은 미확인.
- 이 조사에서 설정 변경, 승인, 재시작 또는 프로젝트 소스 수정 없음.
