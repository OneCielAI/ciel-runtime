---
type: implementation-journal
title: Orphaned stranded lease recovery and gate checker scope/instruction efficiency
description: Retire submitted leases whose stranded review already ended; keep gate instructions on release-only changes, auto-exclude router-evaluated waits, and merge instruction supplements for added items.
timestamp: 2026-12-14T12:40:00Z
status: qa-verified
tags: [work, gate-checker, stranded, recovery, efficiency]
---

# 목표

1. Andy 세션 보고: 메인이 끝낸 항목의 stranded 행이 `done`으로 닫혔는데 원장 lease가 `submitted`로 남아 `work_parallel_item_review approve`가 "stranded facts changed", takeover/recover-ended/ledger-archive가 모두 막히는 막다른 상태를 공식 경로로 해소한다.
2. Celly 세션 보고: 게이트 체커의 대기 항목 변경 시 전체 재독/지침 재작성 비용, 라우터가 이미 평가하는 내부 조건의 반복 조사, 중단 회차 비용을 줄인다.

# 구현

- **stranded lease 회수** (`work_parallel_mcp.py`):
  - `_retire_orphaned_stranded_lease`: stranded 행이 `done`/`superseded`이고 활성 completion review가 없는데 lease가 `submitted`+artifact 보유이면 `main_accept` → `finalize_accepted`(보드 미변경, workspace 보존)로 lease를 `done`으로 닫는다.
  - `close_resolved_reviews`: 보드에서 해결된 항목의 stranded 행을 닫을 때 같은 트랜잭션 흐름에서 lease도 회수한다. 기존 빌드가 stranded 행만 닫고 남긴 orphan lease도 해결된 보드 항목에 한해 스윕한다.
  - `_main_review`: terminal stranded 행이 남은 orphan lease에 대한 검토 호출은 "stranded facts changed" 대신 lease를 회수하고 `{state:"closed", repaired:true}`를 돌려준다.
- **게이트 체커 효율** (`work_gate_policy.py`, `work_gate_cycle.py`, `work_workflow_prompts.py`):
  - 대기 항목이 **제거만** 된 경우 기존 지침과 `instruction_epoch`을 유지한다(조건 변경·재진입·fork 활동·새 항목만 epoch 증가). 항목 추가 시에만 이전 지침을 `instructions_to_supplement`로 보관하고 `instruction_added_ids`/`added_items`로 새 항목만 노출한다.
  - `GateCycle.instructions`: additions-only epoch에서 새 보완 지침을 보내면 이전 지침에 자동 병합한다(전문 재작성 불필요).
  - 라우터가 로컬 평가하는 typed 내부 조건(`item_done`, `urgent_released`, `capacity_available` 및 이들로만 구성된 `all`)은 AI actor manifest/instruction 목록에서 제외하고 `auto_items`/`auto_wait_checks`와 `status.wait_checks` 제안으로만 전달한다. 모두 auto 항목이면 `auto_checked_only`로 AI 회차를 시작하지 않는다.

# 검증

- `python -m pytest tests/test_work_gate_policy.py tests/test_work_gate_cycle.py` — 38 passed, 4 subtests passed.
- `tests/test_work_parallel_finalization.py` 신규 회귀 2건: 해결된 stranded 행 종료 시 lease `done` 회수, 기존 orphan lease에 대한 approve가 `closed/repaired`로 회수.
- `py_compile` 4개 수정 모듈 통과.

# 배포

- 작업 브랜치 `fix/work-strand-gate-20261214` (theta 기반).
- 로컬/사용 가능한 설치 루트에 수정된 Python 모듈을 백업 후 원자적 복사; router 재시작 시 로드(강제 재시작 안 함).
