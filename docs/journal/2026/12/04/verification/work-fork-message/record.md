---
type: verification
title: Work 포크의 메인 메시지 복원
description: 일반 메시지와 원장 보고를 분리하고 나머지 Work 제한을 분류한다.
tags: [work, fork, theta]
timestamp: '2026-12-04'
---

- `f75637a3`에서 일반 `SendMessage`가 차단됐다. 질문 대기나 결과를 원장에 기록하는 `work_parallel_report`는 유지하고, Work 포크가 `SendMessage(to=main)`로 질문 원문과 진행 상황을 전달할 수 있도록 수정했다. 다른 포크 대상과 사이드 조사자의 규칙은 변경하지 않았다.
- 격리 Claude Code에서 포크의 실제 도구 호출과 동일한 메시지 표식이 메인 모델 요청에 들어간 것을 확인했다. 모델은 루프백 스텁. 증거: `D:/Temp/ciel-fork-main-1204/fork-to-main.png`, `driver.log`, `result.json`. 이 시험은 포크의 작업 재개나 완료를 증명하지 않는다.
- 추가 검토: 승인·작업트리 경계·중복 실행 방지와 일반 상태 충돌은 구분해야 한다. 특히 파일 쓰기의 메인 보드 단계 재조회, 실행 중인 포크에 대한 통신과 재기동이 동일 경로를 쓰는 부분, 검수·버전 충돌이 `deny`로 전달되는 부분은 별도 재현 대상이다. 해당 제한을 이 패치로 제거하거나 검증한 것은 아니다.
