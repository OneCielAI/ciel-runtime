---
type: verification
title: Work 주기 검사와 수동 검사 분리
description: 일반 SSE 사이드 접수를 끈 상태에서 게이트 보고가 독립적으로 동작하는지 검증한다.
tags: [work, gate-check, fresh]
timestamp: '2026-12-03'
---

- 이전 버전 `3a8df7f`의 Prody 수동 요청은 일반 사이드 접수가 꺼져 HTTP 422였다. 이번 변경은 `work_gate_check_enabled`로 주기 검사를 제어하며, `work_gate_check_minutes=0`은 주기 검사만 끈다. 운영자 수동 요청은 Work 모드와 해당 세션 검증을 유지하되 다른 플래그나 주기를 요구하지 않는다.
- 격리 Chrome에서 두 플래그를 끄고 간격 0으로 서로 다른 프롬프트를 연달아 제출했다. 두 개의 접수 ID와 두 fresh 요청을 확인했고, 메인 모델 요청에 두 보고가 전달됐다. 동일 대기 문구가 유지됐고 일반 SSE 접수는 미처리였으며 게이트 ACK 오류가 없었다.
- 증거: `D:/Temp/ciel-gate-independent-final-1203/`의 `gate-web-A11.png`, `gate-web-B22.png`, `gate-main.png`, `result.json`, `driver.log`. 실제 Claude Code 2.1.335와 Chrome을 썼지만 상위 모델은 루프백 스텁이므로 외부 근거 조사 품질을 입증하지 않는다.
- 일반 SSE 접수 끔, 주기 검사 켬, 간격 1분인 별도 격리 실기동에서도 수동 제출 없이 fresh 요청과 메인 보고, 대기 원문 및 일반 SSE 미처리를 확인했다. 증거: `D:/Temp/ciel-gate-scheduled-1203/`의 `gate-main.png`, `result.json`, `driver.log`.
- Linux 관련 회귀 556개 통과(54개 건너뜀, 하위 시험 927개 통과). 마지막 모드 ACK 변경을 포함한 Claude 플러그인 시험은 112개 통과했다.
