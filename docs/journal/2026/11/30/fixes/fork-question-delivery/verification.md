---
type: verification
title: Work 포크 질문 전달
description: 유휴 메인 질문 전달 결함과 검증 기록
tags: [work, fork, verification]
timestamp: "2026-11-30"
---

# 확인된 결함

KOBE n294는 질문 영수증이 있고 슬롯을 반환했지만, 유휴 메인에 질문을 넣거나 메인 턴을 시작하는 훅이 없었다. `Ciel Work stopped`는 화면 알림이지 모델 호출이 아니다. n331의 `not a slot-released wait`는 별도 오류이며 호출 경위는 확인하지 못했다.

# 패치와 검증

- 대기 중인 리스, 포크, 실행 세대, 영수증 digest가 일치할 때만 질문을 전달한다. 유휴 경로는 본문 append와 본문 없는 wake를 분리한다. 바쁜 턴과 append 거절은 Stop 경로에서 처리한다.
- 패치 전 유휴 재현은 append 0, wake 0이었다. 핫 리로드와 append 거절 시 Stop 복귀를 포함한 Windows 영향 검사 349건 중 317건 통과, 32건 건너뜀. Linux 3.10 첫 영향 검사도 통과했다. Linux 3.11에서 실패한 검수 이력 경계 fixture는 변경 전 beta `e8f9e05`에서도 재현했으며, 삽입이 항상 바이트 경계를 넘도록 테스트만 수정했다.
- 격리 ConPTY의 실제 Claude Code 2.1.332는 `hooks module ciel-work@inline loaded`를 기록했고, `/work-mode help`를 입력하자 `/work-mode parallel` 및 `/work-mode status` 도움말을 표시했다. 실제 운영 세션에서 질문 전달 또는 동일 리스 재개를 본 것은 아니다.

# 배포 전 비교 표본: 2026-11-30 06:42 UTC

| 호스트 | 확인된 상태 |
|---|---|
| Andy | MCP 응답; 제출 20, 대기 19, 실행 슬롯 0 |
| Celly | MCP 응답; 제출 4, 대기 8, 실행 슬롯 1 |
| KOBE | MCP 응답; 대기 2, 실행 슬롯 1. n351 미게시 검수 finding이 사라짐 |
| Prody | MCP 응답; 06:07 실행 슬롯 1 → 열린 리스 없음. 완료 증거는 아님 |
| Betty | MCP 응답; 제출 6, 승인 기록 1, 실행 슬롯 1. n1861 미완료 자식, n1879 P3 용량 가드 |

이 표본은 패치 배포나 같은 리스 재개를 입증하지 않는다.
