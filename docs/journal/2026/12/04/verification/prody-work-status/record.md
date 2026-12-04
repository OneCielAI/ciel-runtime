---
type: verification
title: Prody Work 목록과 상세 조회 오류
description: 빈 선택 인수가 목록 조회를 가로막는 문제를 검증한다.
timestamp: '2026-12-04'
---

- Prody 트랜스크립트에서 `all_goals=true`, `format=text`, `projection=phase`, `item_id=""`, `root_id=""`인 실패 요청을 확인했다. 빈 ID를 단건 선택으로 해석하면서 `unknown Work item`을 반환했다.
- 빈 선택 인수를 생략과 동일하게 처리한다. 격리 MCP 회귀에서 전체 목록, 유효한 목표의 하위 목록, 실제 미등록 ID 오류를 확인했다. 37개 및 하위 시험 50개 통과.
- `n1570`의 작업폴더 미할당과 입력 대기는 별개다. 이 변경은 포크의 작업폴더를 할당하거나 대기를 해제하지 않는다.
