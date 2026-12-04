---
type: investigation
title: 사이드 구분 표시와 Celly 재단절
description: 체커 실행군의 표시 분리 및 연결 실패 증거와 복구 경로 검증 현황.
tags: [side, checker, mcp, recovery]
timestamp: '2026-12-04'
---

# 관측

Andy의 동시 처리 receipt a69caa61…는 turn_investigation, 25c8355f…는 Prody n1594 교착을 알리는 external_event였다. checker-active 표식은 전자만 가리켰다. 이번 쌍은 체커 중복이 아니며 같은 side-fresh 표시가 역할을 숨겼다.

Celly HTTP parallel 조회는 19:35–19:44 UTC에 15/25초 timeout이 반복됐고 중간에 정상 응답도 있었다. 실제 콘솔 19:47 UTC 프레임에서 Work unavailable 및 PreToolUse 실행이 관측됐다. `.resume-scratch/celly-work-unavailable-1947.png`에 화면 증거를 보존했다. 재시작 없이 router.log와 fault.log 및 대화의 고정 오류 단계 기록을 먼저 확보했다. router.log 로컬 시각 13:44:19에 /ca/mcp ConnectionResetError WinError10054 여러 건과 10053 read 오류가 있었다. 이후에도 work_status·work_host_page 200이 관측된다. 최초 단절 인과는 미확정이다.

# 수정 중

- gate_check 및 turn_investigation의 fresh 등록 타입을 gate-checker-fresh로 구분하고 일반 이벤트는 side-fresh 유지. AgentRow는 정확한 tracked actor source_kind에 따라 gate-checker 또는 side를 표시한다. 기존 description 및 ownership 인식과 main-model 라우팅은 유지한다. named native fork로 바꾸지 않는다.
- 기존 recovery wrapper는 throw만 처리하고 isError 전송 실패 응답은 그대로 반환하는 코드였다. 전송 실패 결과도 기존 bounded reconnect 경로로 넣는 회귀 테스트와 수정을 추가했다. 인증/업무 오류는 유지하고 write는 재실행하지 않는다. 이 코드 결함이 Celly의 이번 단절 원인이라는 증거는 아직 없다.
- 진단은 기존 로그와 스크린샷으로 확보했다. refresh에 매번 로그를 추가한 시도는 startup notice 개수 회귀 2건을 유발하여 철회했다. 본문/토큰/헤더는 신규 진단 출력하지 않는다.

# 검증 현황

변경 초기 Python 모드/게이트 회귀 142 passed, 89 subtests. 신규 체커 표시 사례 1 passed. MCP returned-error 및 기존 reconnect Windows·재사용 Linux 컨테이너 각각 3 passed. 실제 plugin validate 통과. HEAD 기반 scoped release plugin test는 ciel-work 114 pass/0 fail, gate 3 pass/0 fail이다. 기존 무관한 queue recovery 미커밋을 제외했다. Celly의 기존 파일을 백업하고 수정 3파일을 복사·해시 대조했다. 20:00 UTC 전후 콘솔은 Work 2/4로 돌아왔으나 새 모드 로드와 회복의 인과·지속성은 아직 확인하지 않았다. Prody stale review 결함은 별도 미해결 상태이며 이 패치가 고쳤다고 주장하지 않는다.

# Prody 별도 결함

사용자 제공 170598 보고: n1594 검수 승인/재작업 모두 stale workspace; 금지 저널 삭제 후 snapshot이 달라졌고 pin 재게시 경로 부재. 코드 `_revalidate_review`는 snapshot_digest 불일치 거부, finalization.pending은 기존 workspace 변화도 거부한다. 실제 원장·작업트리 대조 및 안전한 재검수 경로 설계가 필요하다. 파일 복원, 강제 완료, DB 직접 수정은 하지 않았다.
