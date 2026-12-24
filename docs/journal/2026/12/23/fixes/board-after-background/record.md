---
type: task
title: 백그라운드 전환 뒤 빈 Work 보드
description: Eric 세션에서 업데이트·재시작 뒤 Work 아이템이 사라져 보이던 문제의 원인과 수정.
tags: [ciel-work, lineage, board, eric]
timestamp: 2026-12-23T00:00:00Z
---

# 목표

1. Claude Code가 대화를 백그라운드 사본으로 넘겨도, 두 프로세스가 끝난 뒤에도 같은 보드를 쓴다.
2. 빈 보드가 보이는 새 대화는 미결 목표가 남은 대화를 알려준다. 연결·복사·차단은 하지 않는다.

# 관측 (운영 AAP, Eric 컨테이너)

- 보드는 지워지지 않았다. 대화 `313a0903`의 보드(목표 20, 항목 134)가 그대로 있었다.
- 화면에 `Backgrounding after the current tool finishes…`가 뜬 뒤 사본 대화와 빈 새 대화가 생겼고, 업데이트 뒤 `--continue`는 빈 대화를 열었다.
- Eric 터미널에서 `ciel-runtime --resume 313a0903-…`를 실행해 보드 134/135를 되살렸다.

# 원인

- 보드는 대화 ID별로 저장된다.
- 사본 대화를 원본에 잇는 것은 두 프로세스가 모두 살아 있을 때의 세션 기록뿐이었다. 사본이 라우터에 처음 닿기 전에 원본이 끝나면 빈 보드가 됐다.
- Claude Code는 원본 대화 기록 끝에 `continued-in`(사본 ID)을 남기지만 ciel-runtime은 읽지 않았다.
- 격리 실험: 실행 중 왼쪽 화살표를 누르면 같은 화면과 `continued-in` 기록이 재현된다. Eric이 실제로 무엇을 눌렀는지는 확인하지 못했다.

# 수정

- `work_session_lineage`: 살아 있는 기록이 없으면 같은 프로젝트의 `continued-in` 기록으로 원본을 찾는다. 사본이 이미 자기 보드를 저장했으면 건드리지 않는다.
- 빈 보드일 때 `work_status`와 입력창 위 Work 줄에 미결 목표가 있는 대화와 `ciel-runtime --resume <ID>`를 표시한다.

# QA

| 항목 | 방법 | 결과 |
| --- | --- | --- |
| 수정 전 실패 확인 | 새 lineage 시험 | 3 fail |
| Python 관련 시험 8개 파일 | pytest | 131 pass |
| 전체 Python 시험 (Linux, py311) | unit / router / channel / runtime | 6166 / 1817 / 649 / 483 OK |
| ciel-work mod 시험 | `claude plugin test` | 149 pass |
| mod 검증 | `claude plugin validate` | 통과 |
| 실제 런처 + claude.exe (stub) | 계획 → 왼쪽 화살표 → 전부 종료 → 연결 표식 삭제 → 사본 resume | 보드 `Work 0/1` 표시, 표식 재생성 |
| 같은 실행의 새 대화 | 화면 | `1 open goals: ciel-runtime --resume <원본 ID>` |
| 대화 기록 조회 비용 | 이 PC 최대 프로젝트(12개, 459 MB) | 첫 8.6 ms, 이후 1.5 ms |

증거: [실행 결과](evidence/result.json), [새 대화 화면](evidence/new-conversation.png), [사본 resume 화면](evidence/resumed-copy.png).

# 한계

- `--continue`가 어느 대화를 여는지는 Claude Code의 동작이며 바꾸지 않았다. 새 대화에는 안내만 나온다.
- 사본 resume 화면의 재연결 실패 두 줄은 앞 단계 정리 때 라우터를 내리면서 남은 대화 기록이다. 다시 연 뒤의 MCP 연결은 성공했다(MCP 로그 02:44:07Z).

# 배포

- theta `0.2.51-theta.20261224-034608.bfa92eb` (run 51500552300, 성공).
- 로컬 HOME, npm 전역, Celly에 설치. 세 곳 모두 `claude plugin validate` 통과.
- 설치본으로 같은 재현을 실행해 사본 보드와 새 대화 안내를 확인: [화면](evidence/installed-new-conversation.png).
- 유휴 라우터 9468·9524를 새 버전으로 재시작. 작업 중인 라우터는 다음 세션 재시작 때 적용.
- Eric 컨테이너에는 설치하지 않았다(`5558617` 실행 중). Eric 보드는 대화 `313a0903`에서 139개 항목.

