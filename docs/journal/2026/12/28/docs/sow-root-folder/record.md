---
type: task
title: 같은 요청의 SOW를 폴더 하나에 모으도록 스킬 안내 보강
description: 같은 루트 아이템·같은 요청 번호의 SOW가 최상위 폴더 여러 개로 흩어지지 않게 work-operations 스킬과 sow_guidance 문구를 고친다. 경로 검증이나 차단은 넣지 않는다.
tags: [ciel-work, skill, sow, guidance]
timestamp: 2026-12-28T00:00:00Z
---

# 목표

- 같은 루트 아이템 또는 같은 요청 번호의 SOW는 SOW 폴더 아래 첫 단계 폴더 하나에 모으도록 안내한다.
- 새 폴더를 만들기 전에 이미 쓰는 폴더가 있는지 확인하도록 안내한다(나중 세션에서 추가한 작업 포함).

# 비목표

- 경로 검증, 차단 게이트, 새 설정, 새 응답 필드는 넣지 않는다(사용자 결정: "스킬만 보강하는형태로 진행").
- 기존 폴더는 옮기거나 이름을 바꾸지 않는다.

# 배경

요청 하나(179734)의 SOW가 같은 루트의 하위 아이템마다 다른 최상위 폴더에 저장됐다. 기존 안내는 `<item ID> <short title>/sow.md`로 아이템마다 폴더 하나를 권했고, 같은 요청의 문서를 모으라는 말은 없었다. 첨부 예시도 하위 작업을 별도 최상위 폴더(`SOW/cancellation/`)에 두고 있었다.

# 변경

| 파일 | 변경 |
| --- | --- |
| `claude_mods/ciel-work/skills/work-operations/SKILL.md` | "Where to save it: one folder per request" 절 추가. 새 폴더를 만들기 전 확인 순서, 폴더 이름에 쓸 고정 ID, 깊이, 기존 폴더 유지. 첨부 예시와 rework 별첨 예시도 같은 폴더를 쓰도록 수정 |
| `work_texts.py` `sow_guidance` | 아이템별 폴더 문장을 요청당 폴더 하나로 교체 |
| `work_settings_menu.py` `work_sow_dir` 도움말 | 같은 규칙으로 문구만 맞춤(4개 언어). 설정 동작은 그대로 |
| `docs/CLI-Reference.md` | 저장 위치 안내 설명 추가 |
| `tests/test_work_texts.py` | 스킬과 `sow_guidance`가 같은 규칙을 말하는지 확인하는 시험 추가 |

경로를 검사하거나 막는 코드는 추가하지 않았다.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 실제 폴더 선택 비교 | 같은 가상 보드·같은 지시로 새 에이전트 1개씩, 스킬만 이전판/수정판 | 이전판: 같은 루트의 추가 작업 2건이 새 최상위 폴더 2개로 감([before](evidence/agent-before.txt)). 수정판: 2건 모두 기존 `52110-invoice-import/` 안에 저장, 무관한 요청만 새 폴더([after](evidence/agent-after.txt)) |
| 새 시험이 이전 문구에서 실패하는지 | 수정 전 소스에 새 시험만 넣고 실행 | 실패([결과](evidence/test-on-old-text.txt)), 수정 후 통과 |
| 도구 응답 | SOW 없이 `work_plan_set` 호출(시험 환경) | 응답에 새 문장이 폴더 경로와 함께 표시됨([응답](evidence/work-plan-set-response.txt)) |
| 문구·SOW 시험 (Windows) | `test_work_texts.py`, `test_work_sow.py` | 35 passed |
| 메뉴·설정 시험 (Windows) | `test_work_settings_menu.py`, `test_work_live_settings.py`, `test_work_parallel_menu.py` | 13 passed |
| Linux 시험 | 기존 `ciel-runtime-test-py311` 컨테이너, 문구·SOW·메뉴·설정 시험 | 43 passed([결과](evidence/linux-tests.txt)) |
| ciel-work 플러그인 | `claude plugin validate`, `claude plugin test` | 통과, 149 pass / 0 fail |
| 린트·문서 | `ruff check`(변경 파일), `npm run check:docs` | 통과 |

# 한계

- 에이전트 비교는 스킬 버전마다 1회다. 안내이므로 에이전트가 따르지 않을 수 있고, 런타임은 막지 않는다.
- 에이전트가 스킬을 열지 않고 SOW를 처음부터 연결하면 폴더 안내를 받지 못한다. `sow_guidance`는 SOW 없이 목표를 만들 때만 붙고, `mod_instructions`와 `sow` 필드 설명에는 폴더 규칙을 넣지 않았다.
- 관리 프롬프트에서 `sow_guidance`를 직접 고친 워크스페이스는 고친 문구를 계속 쓴다.

# 배포

- 커밋: `5233173` (`theta` 브랜치 푸시)
- GitHub Actions `Publish to npm` (`52359907749`): 전 Job 통과 (`python-minimum`, `quality`, `unit` 1–3, `unit-real-backend`, `router`, `channel`, `runtime`, `publish`)
- npm 배포 버전: `@one-ciel-ai/ciel-runtime@0.2.51-theta.20261228-185604.5233173` (`theta` 태그)
- 로컬 전역 설치 확인: `npm install -g @one-ciel-ai/ciel-runtime@theta` 완료, 설치본 `SKILL.md` SHA-256(`707e7f8a...`)이 커밋 `5233173`과 일치하며 `work_texts.py`의 `sow_guidance` 새 문구 반영 확인.
