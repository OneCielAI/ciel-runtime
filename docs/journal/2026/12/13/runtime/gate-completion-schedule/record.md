---
type: implementation-journal
title: Gate checker completion-based schedule
description: Native stop confirmation owns the next checker interval and activity cancels stale schedules.
timestamp: 2026-12-13T00:00:00Z
status: qa-verified
tags: [runtime, gate-checker, lifecycle, tests]
---

# 목표

현재 checker의 실제 native 종료가 확인된 뒤에만 다음 interval을 예약한다. Main/Work fork 시작은 예약을 취소하며 오래된 종료는 새 활동을 무효화하지 않는다. 배포/커밋 및 AGY 변경은 범위 밖이다.

# 구현

- register.js: admission/in_flight 재시도 timer 제거; checker ticket과 main/fork/lifecycle fence; native stop 이후 interval 예약.
- side-intake.js: confirmed retirement callback; 종료 이벤트가 없는 failed/killed actor는 기존 side pump의 native list로 확인하고 기존 recordFailure 경로로 inbox를 정리한 뒤 예약 callback을 전달한다.
- work.test.ts: admission 후 timer 없음 회귀. Plugin testing의 agent.spawn stand-in은 core-only agentId를 제거하므로 actor lifecycle은 Node scripted host에서 별도 구동한다.
- tests/work_mod_harness.mjs 및 test_work_mod_write_gate.py: native-list stand-in으로 종료 확인 전 timer 없음, stop 이후 정확한 interval, main-before/main-after 및 live Work fork fence 회귀.
- sideSpawnInput: fresh checker 타입 및 native snake_case subagent_type을 허용. 실제 plugin test가 이전 refusal을 관측했다.

# QA

- Python focused suite: 248 passed, 32 skipped, 75 subtests passed (71.68s).
- 최종 Node focused regression: 1 passed, 218 deselected, 6 subtests passed (127.68s). normal/no-event/main-before/main-after/fork-running/main-ended-before-stop. 로그 b0iisljfl.output.
- 코디네이터 Linux 검증: 187 passed, 32 skipped, 76 subtests passed (81.95s); 이후 추가한 main-ended-before-stop 사례는 Windows 별도 실행으로 확인.
- 실제 `claude plugin test` 전체 suite: 132 pass, exit 0. 로그: C:/Users/djlov/AppData/Local/Temp/claude/95395549c6017c44/285b0c3c-f918-444d-bb90-1f9ee8e547ab/tasks/beblo3qar.output
- `claude plugin validate`: passed (기존 icon 누락 경고만).
- OKF strict: conformant, no issues. `git diff --check`: passed.
- 실제 native timestamp E2E: 격리 source/config/HOME + fixture-not-real loopback upstream으로 실행 중. v1/v2 trust dialog 미인식으로 no native mode observation. v3 ANSI 제거 후 한 번만 trust 입력하도록 수정. 사용자 .claude.json hash 변경 감지; 원인 미확인, 자동복원하지 않음. .claude/settings.json hash 동일. v3 실제 actor starting→native stopped 1.88s 관측, 보고 2회 도달. v3 assertion은 activity-observe poll을 timer poll로 잘못 포함하여 525ms로 실패; timer 위반의 증거가 아니다. v4는 interval-armed/timer-check/activity-observe 분리 계측으로 result.ok=true. first native stopped 1797150815077 → interval-armed 1797150815084 (+7ms,60000ms). main report activity +175ms, main turn 종료의 즉시 idle 관측과 구분한 다음 interval check는 1797150876919 (stop+61842ms). 두 번째 stopped→armed +4ms. CLI 화면에서 2.1.346 확인. 증거: .local/gate-completion-native-evidence-v4/evidence/result.json 및 screen-03/04 raw/txt. 이 snapshot은 최종 no-turn.complete recordFailure 정리 1개 변경 전이며 그 경로는 최종 Node suite로 별도 검증.
- Linux reusable container regression: 187 passed, 32 skipped, 76 subtests passed (81.95s). Final completion-based interval test rerun after deferred-boundary additions: 1 passed, 218 deselected, 6 subtests passed (44.99s).
- Native v4 후속 main turn 종료의 즉시 gateCheck는 새 admission을 하지 않음: gate_timeline version12(t152.0), round_id=null 및 last_trigger_at 유지. 다음 round는 version13(t213.3), idle_since+61.064s에 admission. stop→interval check 61.842s와 일치.
- 최종 recordFailure 정리 포함 Linux 6 subtests pass (44.20s), Windows 6 subtests pass (128.06s). 최종 plugin 재실행 b7u7dvosc에서 compact idle clock 테스트 5000ms timeout(5029ms) 발생; 동일 최종 파일로 전체 suite bkn0s9cic 재실행 132 pass, exit0. 해당 compact 테스트도 통과. timeout 상향하지 않음; 이전 timeout 원인은 확인하지 못했다. 최종 로그: C:/Users/djlov/AppData/Local/Temp/claude/95395549c6017c44/285b0c3c-f918-444d-bb90-1f9ee8e547ab/tasks/bkn0s9cic.output.
- 최종 검증 후 register.js/side-intake.js 두 파일을 로컬 npm/share 설치본과 Betty 설치본에 복사했다. Betty 백업: C:/Windows/TEMP/gate-completion-backup-20261213-003655. 원격 SHA256은 각각 cf882565e91e3f687002079fad0cfa65adfbda6511da0d8dbb1f0622ebebc355 / 04205450aeaaf15e076f4174e71f3a5fad3025dd3b67a47f96a4b313a09d1b8a로 소스와 일치. 일반 scp 전송은 정지 후 legacy scp -O로 성공. Betty 실행 중 프로세스의 hot reload 확인 로그는 찾지 못했으며 강제 재시작하지 않았다. 실행 중 세션에 적용됐다는 주장은 하지 않는다. 커밋/공개 릴리스 없음.
