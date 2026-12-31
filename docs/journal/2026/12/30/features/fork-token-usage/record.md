---
type: Journal
title: 포크 종료 보고 토큰 통계
description: 포크 종료 보고 시 모델별 관측 토큰 사용량을 보존하고 메인에서 조회하는 작업.
tags: [work, fork, usage]
timestamp: 2026-12-30
---

# 목표
포크가 완료 또는 인계를 보고하면 실제 응답 모델별 토큰을 자동 집계·저장한다. 제출과 메인 검수를 막지 않으며, 메인은 종료 뒤에도 정확한 리스로 조회할 수 있어야 한다. 로컬 Docker는 사용하지 않는다.

# 구현
- 포크가 완료·인계를 보고할 때 라우터가 포크 트랜스크립트의 토큰 수를 응답 모델별로 더해 Work 아이템의 `fork_tokens[리스]`에 적는다. LLM, 별도 파일, 잠금, 게이트는 없다.
- 같은 응답은 콘텐츠 블록마다 한 줄씩 기록되므로 메시지 ID로 한 번만 센다. 모델 이름이 없는 응답은 `unknown`, 확실히 세지 못한 건수는 `uncounted`에 적는다.
- 집계가 실패해도 보고와 검수는 그대로 진행된다.
- `work_status(root_id, detail=true)`, REST 보드, 웹 아이템 화면에서 본다.

# theta 배포 실패 (`c8958dd`, 실행 52800414589)
- `test_support_module_import_graph_is_acyclic`: `work_parallel`이 `work_fork_reviews`를 불러 순환 참조가 생겼다. 리뷰 횟수의 범위 상수를 `work_parallel`로 옮겨 없앴다.
- `test_queued_wake_prompt_is_not_a_read_and_a_new_conversation_gets_one_reappend`: 같은 커밋의 같은 샤드가 python-minimum 작업에서는 이 테스트를 통과했다. 간헐 실패이며 원인은 확인하지 못했다.

# QA
- 격리 실행(`scripts/run_test_group.py`): 아키텍처 계약, side 실제 백엔드, 토큰 집계 274개 통과(42개 건너뜀). 관련 Work 테스트 250개 통과(11개 건너뜀).
- `ruff check .`, `npm run check:docs` 통과.
- 미확인: 실제 포크의 완료 보고로 보드에 저장되는 장면과 웹 화면 표시. 진행 중인 펠리컨 실행에서 확인한다.
