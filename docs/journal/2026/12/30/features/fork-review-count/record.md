---
type: Journal
title: 포크별 자체 리뷰 횟수
description: 포크 자체 리뷰 기본 최소 횟수를 3회로 상향하고, 메인이 포크별 review_min을 개별 지정할 수 있도록 구현 및 검증한 기록.
tags: [work, fork-review, parallel]
timestamp: 2026-12-30
---
# 목표
기본 3회, 메인의 개별 지정, 배정과 제출 검증의 일치. 로컬 Docker 없이 검증 후 theta 푸시.

# 구현 내용
- 기본값 상향: `work_fork_reviews.DEFAULT = 3` (설정 `work_fork_review_min`, 0~10, 0 = 끔). 설정 메뉴 프리셋(`work_settings_menu.py`), 4개 언어 메뉴 문구(`recent_menu_text.py`), `work_texts.py` / `texts.generated.js` (`ciel-work`, `ciel-work-gate`), `SKILL.md`, `docs/CLI-Reference.md` 일괄 반영.
- 포크별 개별 지정: `work_parallel_run` 스키마와 `register.js`, `work_parallel_mcp.py`, `work_parallel.py`에 선택 인자 `review_min`(0~10 정수, `item_id` 필수)을 추가해 해당 리스에 고정 저장(`lease["review_min"]`). 리워크/재개 교체 리스에도 동일 값이 승계된다.
- 배정·프롬프트·제출 검증 일치:
  - `work_fork_reviews.minimum(config, lease)`가 리스의 `review_min`을 워크스페이스 설정보다 우선 적용한다.
  - `work_parallel_projection.project`가 상태 뷰에 `work_fork_review_min`과 리스별 `fork_review_min`을 노출한다.
  - `_dispatched` 및 `register.js`(`forkRules`, `parallelAssignment`, 즉시/지연/P0 디스패치 반환)가 포크별 `fork_review_min`을 프롬프트와 배정 JSON(`review_min`)에 반영한다.
  - `work_parallel_report` 완료 검증이 해당 리스의 `minimum(config, lease)`를 사용한다.

# 검증 (로컬, Docker 미사용)
- `pytest tests/test_work_fork_reviews.py tests/test_work_texts.py tests/test_work_sow.py tests/test_work_mode_packaging.py tests/test_work_parallel_mcp.py`: 149 passed (163 subtests)
- `pytest tests/test_work_mod_write_gate.py -k "review"`: 23 passed, 5 skipped (12 subtests)
- `pytest tests/test_work_ctl_parity.py tests/test_work_http_parallel_review.py tests/test_work_http_parallel_gaps.py tests/test_work_mcp_tools.py`: 135 passed (108 subtests)
- `pytest tests/test_work_live_settings.py tests/test_work_settings_menu.py tests/test_work_settings_cli.py tests/test_work_parallel.py tests/test_work_parallel_rework_worktree.py tests/test_work_parallel_finalization.py tests/test_work_parallel_native.py tests/test_work_parallel_p0_events.py tests/test_work_parallel_p0_outcomes.py tests/test_work_web_ui.py`: 437 passed, 11 skipped (273 subtests)
- 격리 환경 `claude plugin validate` 및 `claude plugin test` (`ciel_runtime_support/claude_mods/ciel-work`): 149 passed, 0 failed (7 files)
- 격리 실제 런처 E2E (`driver.py ... full`, 기본 3회 + 리워크 + `ciel-runtimectl` 설정 검증): 25/25 checks passed, 0 errors
- 실백엔드 모드/설정/리뷰/메뉴 통합 스위트 (`bjsu3orwq`): 146 passed, 3 skipped, 25 subtests passed