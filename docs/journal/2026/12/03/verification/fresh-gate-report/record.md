---
type: verification
title: Fresh 대기 점검 및 메인 보고
description: Work의 읽기 전용 대기 점검과 일회성 웹 요청을 검증한다.
tags: [work, gate-check, fresh]
timestamp: '2026-12-03'
---

- 주기 점검의 기존 회전·접수 경로를 재사용하고 게이트 점검만 fresh로 수행한다. fresh 생성 불가 시 메인 대화를 상속하는 fork로 대체하지 않는다. 게이트 응답의 작업 변경, 대기 해제, 포크 답변은 실행하지 않고 메인용 보고만 생성한다.
- 웹 Side 탭의 일회성 검사 요청은 현재 대기 조건을 읽고 선택 프롬프트를 해당 이벤트에만 붙인다. 주기 0이어도 수동 접수가 되며, Work 또는 사이드 인테이크가 꺼져 있으면 거절한다. 접수는 메인 전달이 아님을 표시한다.
- 실제 격리 Claude Code·Windows Terminal·Chrome에서 일회성 프롬프트 입력 → fresh 세션의 모델 요청에 반영 → 메인 모델 요청에 보고 전달 → 대기 원문 유지 확인. 모델 응답은 루프백 스텁이다. 증거: `D:/Temp/ciel-gate-report-1203-final/gate-web.png`, `gate-main.png`, `driver.log`.
- 집중 시험 90개 및 하위 시험 40개, Work 모드 시험 113개 통과. 실제 모델의 프롬프트별 조사 품질 비교와 메인 리마인더 이후 실제 compact 완료는 미검증이다. Prody 설정·세션·원장을 변경하지 않았다.
