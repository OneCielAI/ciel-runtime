---
type: verification
title: 질문 대기 포크의 동일 리스 재개
description: 개별 목표의 승인 상태로 재개를 판단하고 다음 조치를 진단에서 제공한다.
timestamp: '2026-12-04'
---

- 명시적 `recover_parked_worker` 경로에서 현재 활성 목표의 전역 단계 검사를 제거했다. 서버의 대상 목표 승인·대기·슬롯 검사는 그대로다. `fork_diagnose`는 질문 영수증 정보와 기록된 대기를 반환하며, 검증이 필요한 자체 대기는 정확한 해제 호출을 안내한다. 실제 대기는 진단만으로 해제하지 않는다.
- 서버 시험 53개와 분리본 모드 시험 113개 통과. 격리 실제 Claude Code·루프백 모델에서 메인이 복구 도구로 답변한 뒤 같은 리스와 같은 네이티브 포크가 `waiting_input`에서 `submitted`로 전이했다. 증거: `D:/Temp/ciel-parked-recover-1204/same-fork.png`, `result.json`, `stub-requests.json`.
- Prody의 `workspace=null` 복구는 이 변경에 포함되지 않는다. 운영 대기와 보드는 수정하지 않았다.
