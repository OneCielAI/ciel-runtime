---
type: verification
title: Prody 미결정 검수 스냅샷 재게시 반영
description: Prody가 운영에서 직접 검증한 검수 교착 수정의 차이와 저장소 회귀를 기록한다.
tags: [work, review, recovery, prody]
timestamp: '2026-12-04'
---

# 출처와 차이

사용자 제공 보고 170616과 원격 설치 파일을 직접 대조했다. 설치 SHA256은 work_parallel_mcp.py 74732b44160a56e348013dc4525c31146652e2fdfa0e4a9bd993c9fbc067bccd, work_parallel_finalization.py 3ec51f1a2d18cec97dc428bc4d338e9f4c23045454b8aeab6f7f74f55c0af9e6. 원격 파일은 scratch에만 저장했으며 실행하지 않았다.

- finalization.refresh_workspace: pending이며 decision=None인 행만 기존 CAS와 pin으로 갱신. 12개 결과 식별 사실과 repo/path/branch가 같아야 한다. snapshot만 바꾸며 자동 승인하지 않는다.
- _revalidate_review: snapshot 불일치 시 새 사실을 검증하여 갱신한 다음 conflict로 새 pin 재조회를 요구한다. 이전 pin 승인은 거부한다.
- 운영 보드 readback에서 n1594 done 및 승인 finalization 2464, n1602 done/자체 설치 보고를 확인했다. 프로젝트 보고서의 내용 자체를 이 런타임 감사에서 승인한 것은 아니다.

# 저장소 검증

원격 패치의 동작을 그대로 반영하고 MCP 파일 4999줄 예산을 유지하도록 주석/함수 사이 여백만 줄였다. 기존 검수 pin 테스트를 재게시→이전 pin 거부→새 pin 승인으로 확장하고 결과 식별 변경·binding 변경·무변경 no-op·기결정 거부를 추가했다. Windows pin 회귀 17 passed, 3 subtests. Linux pin 및 전체 finalization 회귀 136 passed, 8 skipped, 130 subtests. 기존 head/tree 변경 테스트 두 사례는 영구 stale 거부 대신 재게시 conflict 및 이전 version 거부를 기대하도록 갱신했고, 미결정 행 유지·완료 미표시 검증은 유지했다. Ruff 통과. 운영 검증은 Prody 보드의 n1594 done·새 pin 승인 readback으로 확인했으며 npm 게시 성공은 별도 확인한다.

# Celly 별도 장애 관측

20:10 이후 board/parallel/side 각각 90초 timeout. 이후 /health·runtime·receipt 전용도 12초 timeout. 20:21 UTC 프로세스 70788 존재, 스레드 40개 대기, TCP CLOSE_WAIT 5개/LISTEN 1개. router.log 최종 갱신 20:09:59 UTC. 이는 연결 클라이언트만의 문제로 한정되지 않으며 원인 스택 미확보다. 재연결 응답 패치가 이 정지 원인을 해결했다고 주장하지 않는다. `.resume-scratch/celly-hang-capture.txt`에 증거 보존.
