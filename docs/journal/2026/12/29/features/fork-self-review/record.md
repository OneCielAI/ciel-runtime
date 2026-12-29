---
type: task
title: 포크 제출 전 자체 리뷰와 리워크 지시 전달
description: Work 포크 세션이 완료를 메인에 제출하기 전에 조건을 바꿔 가며 자기 결과를 스스로 리뷰하게 하고(기본 2회, 설정 변경 가능, 우회 제공), 메인이 SOW와 리워크 지시에 리뷰 방법·조건별 테스트·QA 성공 조건을 구체적으로 적게 하며, 전달되지 않던 리워크 지시를 포크에 전달한다.
tags: [ciel-work, fork, review, qa, sow, rework, settings]
timestamp: 2026-12-29T00:00:00Z
---

# 목표

사용자 지시(2026-12-29)를 순서대로 모은 요구사항이다.

1. 리뷰는 포크 세션이 **스스로, 메인에 제출하기 전에** 한다. 다른 하위 에이전트나 메인이 하는 리뷰가 아니다.
2. 리뷰는 QA 방법의 허점, 기존 다른 기능에 미치는 영향, 스크린샷 단위 기록과 로그가 남았는지도 본다.
3. 최소 리뷰 횟수를 강제하고 환경설정에서 바꿀 수 있게 한다. 기본값은 2회다.
4. 강제 방식은 "완료 보고 하나에 리뷰 기록을 모두 담고, 모자라면 라우터가 되돌린다"(방법 1)이다.
5. 어떤 강제도 완벽한 논리 차단 게이트가 되면 안 된다. 흐름이 끊기거나 멈추거나 오도 가도 못하는 상황을 만들지 않고, 포크나 메인이 쓸 우회 방법을 항상 함께 제공한다.
6. 리뷰하는 구체적 방법과 가이드라인은 메인이 SOW에 적는다. 그렇게 쓰도록 스킬을 보강한다.
7. 리워크를 지시할 때 메인은 리워크 내용을 자세히 적고 QA 성공 조건을 구체적이고 정확하게 적는다. 리워크 포크도 최소 2회 리뷰한다.
8. 회차마다 같은 조건에서 같은 테스트를 반복하면 같은 값만 나오므로, 조건이나 상황을 조금씩 달리해 시험한다.
9. 그러므로 SOW에서 이런 다양한 조건의 테스트를 구체적으로 명시할 수 있어야 한다.

# 비목표

- 리뷰 내용의 품질을 라우터가 판정하지 않는다. 라우터는 기록 수와 조건 중복만 센다. 판단은 메인 검수가 한다.
- SOW 문서의 형식·내용을 검사하지 않는다(SOW는 참고 문서라는 기존 결정 유지).
- 메인 검수 절차와 승인 규칙은 바꾸지 않는다.

# 근거

[조사 기록](../../research/fork-self-review/record.md)

# 구현

## 완료 보고의 리뷰 기록 (요구 1·3·4·8)

- 새 모듈 `ciel_runtime_support/work_fork_reviews.py`. 설정 `work_fork_review_min`(기본 2, 0~10, 0 = 끔).
- 포크는 완료 보고 `detail.reviews`에 회차마다 `{checked, conditions, evidence, findings}`를 적는다. `conditions`는 그 회차에 바꾼 조건과 값이다.
- 네 필드가 모두 있는 기록만 센다. `conditions`가 앞 회차와 같은 기록(대소문자·공백 차이 무시)은 세지 않는다.
- 기록이 설정보다 적으면 `work_parallel_report`가 `completion reviews required: N of M ...`로 되돌린다. 이때 원장과 영수증에 아무것도 쓰지 않고 리스는 `running`·슬롯 그대로다.
- 받아들인 기록은 완료 영수증의 `verification` 끝에 `Self-reviews before submission: ...`으로 붙어 메인 검수 행에 보인다. 영수증 필드(`summary, coverage, verification, workspace`)는 그대로다. 이전 빌드의 라우터가 모르는 필드가 있는 영수증을 거부하기 때문이다.
- 포크 프롬프트에는 관리 문구 `mod_fork_review`가 붙는다(라우터가 `fork_review_min`을 보낸 경우만, 0이면 붙지 않음).

## 우회 (요구 5)

| 상황 | 방법 | 결과 |
| --- | --- | --- |
| 포크가 리뷰를 더 할 수 없거나 작업에 맞지 않음 | `detail.review_skip_reason`에 이유를 적어 다시 보고 | 그대로 제출, 이유가 메인 검수 행에 표시 |
| 모델이 형식을 계속 못 맞춤 | 같은 리스를 3번 되돌린 뒤 4번째 보고 | 그대로 제출, `taken as it is after 3 returns` 표시 |
| 질문·인계 보고 | 해당 없음 | 되돌리지 않음 |
| 영수증은 저장됐고 원장 쓰기만 실패했던 완료의 재시도 | 해당 없음 | 되돌리지 않음 |
| 메인·운영자가 끄고 싶음 | 설정을 0으로 | 다음 완료 보고부터 세지 않음 |

되돌릴 때의 안내(`guard_report_reviews_reason`, `guard_report_reviews_recovery`)는 두 방법을 모두 적는다.

## SOW (요구 2·6·8·9)

- 기본 SOW 템플릿(`sow_template`)과 스킬의 `SOW format`에 두 표를 넣었다.
  - `### 조건별 테스트`: 조건 / 바꾸는 것 / 구체적 값 / 실행 / 기대 결과 / 남길 증거
  - `### 포크 자체 리뷰`: 회차 / 이번에 쓸 조건(C-n) / 볼 대상 / 확인 방법 / 결함으로 볼 조건 / 남길 기록. 기본 줄은 "1 증거와 QA 방법의 허점", "2 요구사항·원본 대조", "2 기존 기능 영향"
- 스킬에 채우는 법, 채운 예시, "같은 테스트를 반복하지 말고 조건을 바꾼다", "메인이 포크의 리뷰 방법을 쓴다"를 추가했다.
- 고치지 않은 기본 템플릿 파일은 기존 방식대로 새 내용으로 바뀐다.

## 리워크 (요구 7)

조사 중 확인한 결함: `work_parallel_item_review`의 `rework_instructions`, `findings`, `rework`는 결정 다이제스트 계산에만 쓰이고 저장도 전달도 되지 않았다. 리워크 포크는 메인의 `evidence`만, 그것도 1,600자로 잘리고 줄바꿈이 없어진 채 받았다.

- 세 필드를 검수 행 옆 별도 파일(`work-sow-addenda/<결정 다이제스트>.rework.json`)에 저장한다. 검수 행 자체는 바꾸지 않는다.
- 호스트용 상태에만 `rework_details {text, path, truncated}`로 싣고, 모드가 리워크 포크 프롬프트의 `<rework>` 블록에 `evidence`와 함께 줄바꿈 그대로 넣는다.
- `rework_instructions` 상한을 2,000자에서 20,000자로 올렸다. 넘으면 필드 이름과 `sow_addendum` 사용을 알려 준다.
- evidence만 적은 리워크도 접수한다. 응답에 `rework_advice`(관리 문구 `work_rework_gaps`)를 붙여 결함 재현 조건, QA 성공 조건, 자체 리뷰를 적도록 안내할 뿐이다.
- 리워크 포크는 새 리스이므로 다시 설정 횟수만큼 리뷰한다. 프롬프트가 "실패 조건을 먼저 재현하고, 고친 뒤 같은 조건에서 성공 값을 확인하고, 조건을 바꿔 리뷰를 새로 한다"고 알려 준다.
- 스킬에 `Ask for rework` 절과 리워크 별첨 문서 형식(결함과 재현 / 고칠 것·건드리지 말 것 / QA 성공 조건 / 자체 리뷰 회차)을 넣었다. `mod_review_checks`에도 같은 요구를 한 줄 추가했다.

## 설정 노출 (요구 3)

메뉴(Work 설정 패널, 4개 언어), 웹 Settings 탭, REST `settings-update`, `ciel-runtimectl work set|get`, MCP `work_live_settings`가 같은 경로를 쓴다.

## 도구 스키마 크기

도구 설명에 긴 안내를 넣으면 전체 Work 병렬 도구 스키마가 13,232바이트가 되어 기존 한도(12,000) 시험이 실패했다. 필드 이름만 남기고 작성 방법은 관리 문구(포크 프롬프트, 되돌림 안내, `mod_review_checks`, 스킬)에 두었다. 변경 전 11,772 → 변경 후 11,953바이트.

# QA

검증 일시 2026-12-29. 증거는 [evidence](evidence/)에 있다.

| QA | 방법 | 결과 | 증거 |
| --- | --- | --- | --- |
| 1 | 실제 런처 + claude CLI + 모드, 스텁 업스트림, 격리 설정. 포크가 리뷰 0건으로 완료 보고 | `completion reviews required: 0 of 2 ...`와 두 우회 방법 안내가 돌아옴. 리스는 `running` | `e2e-full/result.json` (`results.w1`, `lease_state_when_step_was_sent`) |
| 2 | 같은 실행. 조건이 같은 리뷰 2건으로 보고 | `1 of 2 recorded ... (review 2 has the same conditions as review 1)` | `results.w2` |
| 3 | 같은 실행. 조건이 다른 리뷰 2건으로 보고 | `"state": "submitted"`. 메인의 검수 행 `verification`에 `Self-reviews before submission: 2`와 두 조건이 보임 | `results.w3`, `verification_main_was_given.first` |
| 4 | 같은 실행. 메인이 evidence 2줄, `rework_instructions` 3줄, `findings` 2건으로 리워크 | `rework_ready`, `rework_advice` 없음. 리워크 포크 프롬프트의 `<rework>`에 세 가지가 줄바꿈 그대로 있음 | `results.review1`, `rework_block`, `e2e-full/fork-prompt-rework.txt` |
| 5 | 같은 실행. 리워크 포크가 리뷰 1건과 `review_skip_reason`으로 보고 | `submitted`. 검수 행에 `1 of 2 required; the fork submitted without the rest: <이유>`. 메인 승인 뒤 `finalized` | `results.x1`, `verification_main_was_given.rework`, `results.review2` |
| 6 | 변형 `auto`: 리뷰 없이 4번 보고 | 3번 되돌아오고 4번째 `submitted`. 검수 행에 `0 of 2 required; taken as it is after 3 returns` | `e2e-auto/result.json` |
| 7 | 변형 `off`: 설정 0 | 포크 프롬프트에 리뷰 문단 없음. 리뷰 없는 완료가 `submitted` | `e2e-off/result.json`, `e2e-off/fork-prompt-worker.txt` |
| 8 | 각 실행 끝에 `ciel-runtimectl work get/set` | 기본 `2`(off 변형은 `0`), `set 5` 뒤 `5`, `set 11`은 exit 1 `enter a whole number from 0 to 10` | 각 `result.json`의 `ctl` |
| 9 | 웹 Settings 탭(Playwright) | 행 `Fork self-reviews before completion (minimum, default 2, 0 = off)` 값 5(ctl로 넣은 값). 3 입력 후 Apply → `settings-update applied`, REST GET 값 3, 뒤이은 ctl get도 3. 11은 거부 | `web-settings-1-value-5.png`, `web-settings-2-applied-3.png` |
| 10 | 메뉴 패널 함수 직접 호출(ko·en·ja·zh) | 41/69번째 행에 표시, 선택지 `0 1 2 3 4 5 7 10`, 4 적용, 11 거부 | `menu-panel-probe.txt` |
| 11 | 런타임이 쓴 기본 SOW 템플릿 | `### 조건별 테스트`, `### 포크 자체 리뷰` 표가 있음 | `e2e-full/sow-template-written-by-runtime.txt` |
| 12 | 모드 프롬프트를 변경 전(HEAD eefecb6)·후 코드로 같은 시나리오 실행 | 변경 전: 리뷰 문단 없음, `<rework>` 없음. 변경 후: 있음 | `mod-prompt-before-after.json` |
| 13 | 자동 시험 | Windows 단위 그룹 6개 샤드 6,220건 통과(건너뜀 130). router 1,817건, channel 649건, runtime 483건 통과(건너뜀 1·80·19). Linux 컨테이너 28개 파일 1,262건 통과(건너뜀 143). `claude plugin validate` 2건 통과, `claude plugin test` ciel-work 149/0, ciel-work-gate 14/0. ruff, `check:docs`, `npm pack --dry-run` 통과 | `test-runs.txt` |

QA 9의 화면은 대기 시간을 둔 별도 실행(세션 `claude:1be9ccce-…`)에서 찍었다. 그 실행의 제품 코드는 최종 실행과 같다.

`e2e-*/result.json`의 `receipt_first`가 KeyError인 것은 검수가 끝난 영수증이 보관소로 옮겨졌기 때문이다. 그래서 검사는 메인이 받은 검수 행의 `verification`으로 했다.

## 기존 기능 영향

- 리뷰 기록 없이 완료를 보고하던 기존 시험 픽스처 9개 파일은 설정을 0으로 명시했다. 기본값 2에서는 그 보고가 되돌아가기 때문이다.
- 이전 빌드(57dbfb3) 프로세스가 이번 빌드가 쓴 원장·검수·영수증 파일을 읽는 시험이 통과한다(Windows. 그 커밋이 없는 얕은 체크아웃에서는 건너뜀).
- 새 설정을 보내지 않는 이전 라우터에서는 모드가 리뷰 문단을 붙이지 않는다(`tests/test_work_mod_write_gate.py`의 `old` 경우).

## 확인하지 못한 것

- 실제 모델이 이 문구를 읽고 조건을 얼마나 잘 바꿔 리뷰하는지는 재지 않았다. E2E의 포크와 메인은 정해진 응답을 내는 스텁이다.
- 메뉴는 패널이 쓰는 함수를 직접 불러 확인했고, 터미널 화면을 띄워 조작하지는 않았다.

## 관찰

- 웹 콘솔, REST `parallel-item-review`, `ciel-runtimectl work review-rework`의 리워크는 `evidence` 한 칸만 받는다(기존 동작). 이번에 그 칸의 내용은 2,000자 전체가 줄바꿈 그대로 포크에 전달되도록 바뀌었다. `rework_instructions`·`findings` 칸은 이 경로들에 추가하지 않았다.

# 배포

- 커밋: `ae96eeb` (`theta` 브랜치 푸시)
- GitHub Actions `Publish to npm` (`52597493490`): 전 Job 통과 (`python-minimum`, `quality`, `unit` 1–3, `unit-real-backend`, `router`, `channel`, `runtime`, `publish`)
- npm 배포 버전: `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261229-195211.ae96eeb` (`theta` 태그)
- 로컬 전역 설치: 바뀐 제품 파일 17개의 SHA-256이 커밋과 일치
- 설치본으로 QA 1~5와 같은 E2E를 한 번 더 실행: 검사 25개 전부 통과([결과](evidence/installed-e2e.json))
- 이미 실행 중인 세션과 라우터는 재시작해야 새 버전을 쓴다. 원격 호스트에는 설치하지 않았다.

# 완료

요구 1~9 구현, 검증, 배포를 마쳤다. 남은 항목은 "확인하지 못한 것"과 "관찰"에 적은 두 가지뿐이다.
