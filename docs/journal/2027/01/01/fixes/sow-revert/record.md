---
type: fix
title: SOW 지침 변경을 되돌리고 SOW 원문 상한만 제거
description: theta를 18b1c1d 동작으로 되돌리고 포크 지시문의 SOW 20,000자 자르기만 없앰
status: completed
timestamp: 2027-01-01T00:00:00Z
tags: [work, sow, rollback]
---

## 요청

사용자(2027-01-01): SOW 계층 분할은 보류하고 가장 성공적이었던 이전 버전으로 돌린다. SOW 글자 제한 숫자만 고쳐 다시 배포한다.

## 한 일

- 코드(저널 제외)를 `18b1c1d` 내용으로 되돌렸다. 12-30~31의 펠리컨 실행에 쓴 `b4fc808` 작업트리에 리뷰 횟수 문구 수정만 더한 버전이다.
- 그 위에 `f77be14` 중 SOW 원문 상한 제거만 얹었다. 리워크 지시, 지적 목록, note의 상한은 18b1c1d 값 그대로다.
- 사라진 것: 우선순위별 리뷰 횟수, `work_sow_minutes`, 범용 SOW 지침, P0 리워크 횟수 수정, 공통 설정 빈칸 표시.

## QA

- 실제 `claude.exe` 격리 실행(스텁 모델, 가짜 키, `evidence/long_sow_revert_e2e.py`): 128,875자 지시문에 SOW 4,800줄과 마지막 표식이 모두 실렸다. 검사 9개 통과.
- 단위 테스트와 `claude plugin test` 149개 통과.
