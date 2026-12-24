---
type: task
title: SOW 목업·QA 단계·메인 검수 안내와 템플릿 버전 갱신
description: SOW 템플릿과 안내에 목업, 단계별 QA, 구체적 기대 결과, 메인 재검수를 넣고 고치지 않은 기본 템플릿이 새 버전으로 갱신되게 함.
tags: [ciel-work, sow, template, review]
timestamp: 2026-12-24T00:00:00Z
---

# 목표

1. SOW 템플릿과 안내에 목업(`## 6. 목업`)을 넣는다.
2. 메인이 검수할 때 QA를 직접 다시 실행해 포크가 한 일을 확인한다.
3. QA 검증 방법에 단계별 실행과 구체적 기대 결과를 적게 하고, 기대 결과가 구체적인지 검수한다.
5. 타 제품·유사 제품을 출처와 함께 조사하고 SOW에 어떻게 반영했는지 적게 한다(`## 4. 벤치마킹`).
4. 버전이 올라가면 고치지 않은 `sow-template.md`가 새 기본 내용으로 바뀐다.

# 관측 (운영 AAP, Eric 컨테이너, 읽기 전용)

- `SOW/sow-template.md`는 2026-12-22 기본 템플릿 그대로였다(SHA-256 `9f86fd94…`).
- `SOW/sow-183111-data-refresh-rework.md`의 QA는 `새 계산 vs revision 2 비교`처럼 방법 이름만 있었고 실행 명령과 단계별 기대 결과가 없었다.

# 수정

- 템플릿·`sow_guidance`·`mod_instructions`·검수 문구·스킬·`sow` 필드 설명에 목업, QA 단계, 구체적 기대 결과, 메인 재실행 검수를 넣었다.
- 기본 템플릿 끝에 본문 해시를 남긴다. 해시가 맞으면 다음 버전이 교체한다. 표시가 없던 이전 기본본 3종은 고정 목록으로 판단한다.
- 라우터가 시작할 때도 교체한다(파일이 없으면 만들지 않음).
- 벤치마킹 섹션(제품·구현, 방식, 출처, SOW 반영 또는 미반영 이유)을 템플릿·안내·스킬에 넣었다.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 이전 기본 템플릿 교체 | 격리 라우터만 시작(Work 미사용) | 교체, `work_sow_template_upgraded` 로그(INFO) |
| 사람이 고친 템플릿 | 같은 방법 | 그대로 |
| 메인 요청에 새 안내 | 실제 런처 + claude.exe (stub) | 재실행 검수·기대 결과 검수 문구 포함 |
| Windows 관련 시험 13개 파일 | pytest (격리 설정) | 435 passed, 23 skipped |
| 전체 Python 시험 (Linux, py311) | unit / router / channel / runtime | 6169 / 1817 / 649 / 483. unit의 5건 실패는 시험 컨테이너에 `docs/journal`을 빼고 복사한 탓이며, 넣고 다시 실행해 56 passed |
| 직전 빌드(`8a4f4c1`) 템플릿에서 갱신 | 라우터 시작, 실제 세션 | 벤치마킹 섹션 내용으로 교체. 실제 세션 첫 시도는 120초 안에 준비되지 않았고 원인은 미확인, 재실행 통과 |
| 벤치마킹 반영 후 시험 | pytest 5개 파일, mod 시험 | 78 passed, ciel-work 149 pass, gate 14 pass |
| mod 시험·검증 | `claude plugin test` / `validate` | ciel-work 149 pass, gate 14 pass, 통과 |

증거: [벤치마킹 세션 결과](evidence/session-result-benchmark.json), [벤치마킹 세션 화면](evidence/session-benchmark.png), [직전 빌드에서 갱신](evidence/router-start-from-8a4f4c1.json), [세션 결과](evidence/session-result.json), [세션 화면](evidence/session.png), [라우터 시작](evidence/router-start.json), [교체된 템플릿](evidence/sow-template-after.txt).

# 한계

- QA 작성은 **안내와 메인 검수**다. SOW 내용을 런타임이 검사하거나 막지 않는다. 사용자가 요청한 "강제"는 넣지 않았다(2026-12-19·12-22의 "차단 게이트 금지" 지시와 충돌, 결정 필요).
- `work_sow_template`으로 직접 지정한 파일은 갱신하지 않는다.
- 교체는 라우터가 새 버전으로 시작한 작업공간에서 일어난다.

# 배포

