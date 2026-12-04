---
type: verification
title: 확인한 대기 해제와 동일 Work 포크 재개
description: 대기 해제와 응답 전달을 따로 보고하고 다른 목표의 계획 상태로 재개를 막지 않는다.
timestamp: '2026-12-04'
---

- 메인의 명시적 복구는 리스·포크·질문 세대 및 다이제스트 확인 후, 지정한 보드 버전으로 해당 항목의 `waiting_on`만 해제한다. 이후 재개가 실패해도 성공한 해제는 `wait_cleared`로 별도 반환한다. 승인이나 상위 항목 대기는 해제하지 않는다.
- 일반 `SendMessage`로 질문 대기 포크에 답변할 때 현재 활성 목표의 전역 단계 검사를 적용하지 않는다. 슬롯 재획득과 재개는 서버가 대상 목표의 승인으로 판단한다. 별도의 실행 상태와 네이티브 중복 판단은 유지한다.
- 분리본 모드 시험 114개 통과. 실제 격리 Claude Code와 루프백 스텁에서 보드 대기 해제 후 같은 리스 `a74662f66e5b4edc80d03d1cf4d9d329`와 같은 포크 `aefe3855a13f69893`가 `waiting_input`에서 `submitted`로 전이했다. `D:/Temp/ciel-parked-clear-final-1204/result.json`, `driver.log`, `same-fork.png`.
- Prody u41의 `6bbe72c` 설치본에 검증한 세 파일을 먼저 적용했다. 교체 후 세 SHA-256이 격리 검증본과 일치했다. 서버나 세션을 시작·재시작하지 않았으며 기존 파일은 `prody-parked-c31d37c38c`에 백업했다.
- 이 검증은 운영 Prody의 실제 실행 재개나 Work 차단 전수 감사의 완료를 의미하지 않는다.
