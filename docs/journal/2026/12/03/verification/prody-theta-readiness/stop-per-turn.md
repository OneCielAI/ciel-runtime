---
type: verification
title: Prody 턴 종료 모델 알림과 화면 안내 분리
description: 동일한 대기에 대해 새 메인 턴마다 재검토 알림이 전달되는지 검증한다.
tags: [work, prody, stop]
timestamp: '2026-12-03'
---

- Prody `3a8df7f`의 20:48:53, 20:51:10, 20:52:28 현지 시각 트랜스크립트에서 `Work stopped` informational 행을 확인했다. 이는 `$.ui.log` 화면 안내이며 모델 입력이 아니다. 같은 대기 목록을 세션 단위로 중복 제거하는 기존 코드에서는 모델용 재검토가 새 턴에서도 생략된다. 이번 관측은 해당 실행이 어느 시점에 중복 키를 최초 등록했는지까지 입증하지 않는다.
- 즉시 턴별 알림은 폐기했다. 기본 5분의 연속 유휴가 지난 뒤에만 한 번 모델에 재검토를 요청하며, 사람용 회색 대기 안내는 제거했다. 공용 환경설정 키는 `work_idle_reminder_minutes`다.
- 배포 대상 격리본의 실제 Chrome과 Claude Code에서 웹 숫자 설정의 기본 5분을 확인하고 1분으로 변경했다. 두 대화 사이에서는 알림이 없었고 마지막 턴 이후 모델 요청에서 재검토가 확인됐다. 회색 안내 없음, 대기 보존, 신규 리스 없음. 상위 모델은 루프백 스텁이었다. 증거: `D:/Temp/ciel-stop-delayed-release-1203/setting.png`, `delayed.png`, `driver.log`, `result.json`. 모드 시험 112개 통과.
