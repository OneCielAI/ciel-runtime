---
type: task
title: 리워크 표시의 우선순위와 가득 찬 슬롯의 오류 표시
description: Prody 화면에서 리워크 줄·끝난 리워크 포크 행의 P4가 사라지고, work_parallel_run의 슬롯 가득참이 permission denied로 보이던 문제.
tags: [ciel-work, parallel, rework, display, prody]
timestamp: 2026-12-23T00:00:00Z
---

# 목표

1. 리워크가 디스패치돼도 우선순위가 보인다.
2. 슬롯이 가득 찬 것은 오류(permission denied)가 아니라 안내 결과로 돌아온다. 차단은 새로 넣지 않는다.

# 관측 (Prody, 읽기 전용)

| 시각 (UTC) | 사실 |
| --- | --- |
| 08:29:57 | n2120 리워크(resume) 예약, P4 슬롯 점유, 시작 지연 420초 (보드 `fork_starts`) |
| 08:31:58 | 메인이 `work_parallel_run {}` 호출 |
| 08:32:22 | `active slot capacity reached for P4 (1/1)`가 `tool_use_error`로 반환. 슬롯 소유자는 메인 자신의 리워크 예약 |
| 08:37:15 | 리워크 포크 시작 (예약 예정 08:36:57 + 18초) |

약 7분 뒤 시작은 설정값 `work_parallel_start_delay_p4=420` 그대로이며 결함이 아니다.

# 원인

- 패널의 `◆` 검수·리워크 줄에 우선순위를 넘기지 않았다(`graphicProps.reviews`).
- 에이전트 목록 행은 열린 리스만 보고 이름을 바꿔서, 끝난 포크는 원래 실행 이름(`work-rework-…`)으로 돌아갔다.
- `work_parallel_run`의 거절은 모두 `deny`로 반환돼 화면에 "permission denied"로 표시됐다.

# 수정

- 검수·리워크 줄: `상태 · P4 · n2120 · 제목`.
- 에이전트 행: 바인딩된 포크의 항목·우선순위를 메모리에 유지해 리스가 끝난 뒤에도 `p4-[n2120, 162844] - …`.
- 가득 찬 슬롯(또는 인자 없는 호출의 후보 없음): `dispatch:'not_started'` 결과에 슬롯 보유 리스와 예정 시작 시각(`start_at`), 안내 문구(`mod_dispatch_not_started`). 다른 거절은 그대로.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 수정 전 실패 확인 | `claude plugin test` (ciel-work) | 4 fail (새 시험 3 + 바뀐 기대 1) |
| ciel-work mod 시험 | `claude plugin test` | 148 pass, 0 fail |
| ciel-work-gate mod 시험 | `claude plugin test` | 14 pass, 0 fail |
| mod 검증 | `claude plugin validate` 2건 | 통과 |
| 문구 의존 Python 시험 (Linux, py311) | pytest 22개 파일 | 290 passed, 3 skipped |
| 1차 theta CI (run 51294734289) | unit 2/3 | 실패 1건: 용량 거절을 `deny`로 기대하던 시험. 기대값 갱신 |
| 전체 Python 시험 (Linux, py311) | unit / router / channel / runtime | 6159 / 1817 / 649 / 483 OK |

# 한계

- 실제 리워크가 일어난 라이브 세션에서는 아직 보지 않았다. 표시 검증은 엔진 마운트 시험이다.
- 모듈이 다시 로드되기 전에 끝난 포크는 기억이 없어 원래 이름으로 남는다.

# 배포

- theta `0.2.51-theta.20261223-101600.5558617` (run 51303618951, 성공).
- 로컬 HOME, npm 전역, Celly에 설치. 세 곳 모두 `claude plugin validate` 통과.
- 설치본을 실제 Claude Code 2.1.357 터미널에서 열어 Work 패널 확인: [화면](evidence/installed-work-pane.png).
- 라우터 코드 변경은 없어(문구 키 1개) 실행 중인 라우터는 재시작하지 않았다. mod 변경은 새 세션부터 확실히 적용된다.
- Prody에는 설치하지 않았다.
