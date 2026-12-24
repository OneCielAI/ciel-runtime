---
type: task
title: 포크 작업지시 — SOW 원문 전달과 스텝별 지시
description: 포크가 제목만 받고 일하던 문제. SOW 원문을 지시문에 싣고, 연결 안 된 SOW와 빈 스텝을 메인에게 알림.
tags: [ciel-work, sow, fork, assignment]
timestamp: 2026-12-24T00:00:00Z
---

# 목표

포크 세션이 할 일을 확실히 알고 작업한다. 차단 게이트는 만들지 않는다.

# 관측 (운영 AAP, Eric, 읽기 전용)

- 보드 139개 아이템 중 SOW가 연결된 것은 1개(`n2440`, 완료됨).
- 미완료 leaf 49개 중 29개는 note가 비어 있었다.
- 최근 포크 배정 3건 모두 `sow_revision: sow1:none`. 포크가 받은 것은 제목과 짧은 note였다.
- `SOW/sow-183344-ciel-access.md`(`item_id: old-board n2406`)는 작성됐지만 연결되지 않아 `n2419` 포크에 전달되지 않았다.

# 수정

- 라우터가 배정에 `sow_document`(원문, 최대 2만 자)를 싣고 호스트가 `Assignment JSON` 앞에 `<sow>` 블록으로 넣는다. 작업공간·SOW 폴더 안의 md/txt만 읽는다.
- 연결된 SOW가 없으면 `item_id`가 그 아이템이나 상위를 가리키는 문서를 싣고 `sow_candidates`로 알린다. 보드는 바꾸지 않는다.
- `work_plan_set`·`work_node_add`·`work_execute` 응답이 제목만 전달될 스텝과 연결 안 된 SOW를 알려 준다.
- 템플릿 `5. 구현 구체화`에 스텝별 작업지시 표(할 일·대상·통과 QA·건드리지 말 것)를 넣었다.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| SOW 연결한 경우 | 실제 런처 + claude.exe (stub), 포크 요청 캡처 | `<sow>` 원문과 `sow` 필드 |
| 쓰고 연결 안 한 경우 | 같은 방법 | `<sow>` 원문과 `sow_candidates` |
| 읽기 범위 | 단위 시험 | 작업공간 밖·비 md 파일은 싣지 않음, 2만 자에서 자름 |
| SOW·텍스트·MCP 시험 | pytest | 77 passed |
| Work 시험 전체 (Linux, py311) | `tests/test_work_*.py`, `test_side_work_decision.py` | 2101 passed, 125 skipped |
| mod 시험·검증 | `claude plugin test` / `validate` | ciel-work 149 pass, 통과 |

증거: [연결한 경우](evidence/linked-fork-prompt.txt), [연결 안 한 경우](evidence/unlinked-fork-prompt.txt), [결과](evidence/linked-result.json), [화면](evidence/linked-session.png).

# 한계

- 스텝별 지시의 품질은 메인이 쓰는 SOW와 note에 달려 있다. 런타임은 내용을 검사하지 않는다.
- 작업공간과 SOW 폴더 밖의 SOW는 경로만 전달한다.

# 배포

- theta `0.2.51-theta.20261224-153152.80eb6e3`: run 51612443784, 모든 게이트 통과.
- 로컬 HOME, npm 전역, Celly에 설치. 세 곳 모두 `claude plugin validate` 통과. HOME은 로컬 수정본 `work_parallel_mcp.py`를 병합(충돌 없음).
- 설치본(HOME)으로 실제 세션을 돌려 연결 안 된 SOW의 원문이 포크에 실리는 것을 확인: [결과](evidence/installed-unlinked-result.json).
- 재시작: 9524(이 작업공간)만. 9385(Celly)·9465(Walkie)·9468은 모델 요청 처리 중이라 다음 세션 재시작 때 적용. 9469는 꺼져 있음.
- Eric 컨테이너에는 설치하지 않음(`5558617`).
