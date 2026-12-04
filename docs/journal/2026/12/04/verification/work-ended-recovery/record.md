---
type: verification
title: 종료된 Work 포크의 원장 복구
description: 메인이 종료 리스를 인수하고 웹이 원장 변경을 표시하는지 검증한다.
tags: [work, recovery, sqlite]
timestamp: '2026-12-04'
---

- 종료된 미보고 리스의 진단이 복구 동작 및 원장 버전을 반환한다. 복구는 SQLite의 버전 고정 쓰기로 인수를 기록하고 기존 종료 영수증·승인·대기를 보존한다. 다른 대화나 동시 실행 리스로 범위를 확장하지 않는다.
- 격리 MCP 회귀에서 종료 진단, 현재 버전 인수, 오래된 버전과 다른 대화 거부, 재호출 및 저장 원장 재조회 확인. 실제 Chrome과 루프백 Work HTTP에서 `Recover to main` 클릭 후 영구 원장 변경, 보드 노드 불변, `Main takeover active` 표시 확인: `D:/Temp/ciel-ended-recovery-1204/recovered.png`.
- 실제 Prody 원장·대기·승인은 변경하지 않았다. 운영에 반영한 `c13f866`은 빈 우선순위 긴급 수정판이며 이 복구 경로를 포함하지 않는다.
