---
type: verification
title: Celly MCP 연결 복구
description: 웹 보드 정상과 네이티브 MCP 연결 실패를 구분하고 재연결을 검증한다.
tags: [mcp, recovery, celly]
timestamp: '2026-12-04'
---

- Celly는 웹 보드가 정상인 동안 모드에서 `router-disconnected`를 반복했다. 실제 브라우저 콘솔에서 `/mcp reconnect ciel-runtime-router` 실행 후 보드 요약이 `Work 2/4`로 돌아왔고 `/work-mode view`의 Work 패널도 열렸다. 세션을 재시작하거나 보드·리스를 변경하지 않았다.
- 베타부터의 최초 단절 원인은 아직 미확인이다. 서버 로그의 Windows 10053 또는 SSE EOF를 MCP 단절 원인으로 단정하지 않는다. 기존 `$.mcp.connect`는 실패한 listed 서버를 강제 redial하지 않는다는 설치 엔진 타입과 구현을 확인했다.
- 공통 모드 호출의 전송 실패는 네이티브 `/mcp reconnect ciel-runtime-router`를 유휴 경계에 예약한다. 대화별 single-flight로 최대 두 번 시도하고, 실제 phase 조회 성공을 확인한다. 인증·권한 거부는 자동 복구에서 제외한다. 쓰기 요청은 결과 유실 시 중복 실행하지 않고 실패를 그대로 반환한다.
- 순수 읽기는 최대 두 번 추가 조회한다. 네이티브 reconnect 명령은 유휴 경계에 실행되므로 실행 중인 도구 훅이 명령 완료를 기다려 교착하지 않는다. 대화 변경/종료는 이전 복구를 무효화한다.
- 격리 실제 CLI에서 합성 단절 신호로 자동 명령 실행과 후속 조회 성공, 동일 포크의 질문→응답→제출을 확인했다. 실제 네트워크 장애 주입 시험과는 다르다. 증거: `D:/Temp/ciel-native-mcp-recovery-1204/result.json`, `same-fork.png`. Celly 실단절 수동 복구 화면: `.resume-scratch/celly-reconnected.png`.
- 분리한 커밋 범위의 Node 회귀 205개(32개 skip), 모드 회귀 114개, 연결 집중 시험 2개가 통과했다. Celly의 모드 실제 reload와 정상 Work 패널을 브라우저에서 관측했다. `side-intake.js` 설치 SHA-256은 `23c218afd9f25ad765819061b53c630495ffc8c4f1bbe5c45f5af19352499fd5`로 소스와 일치한다.
- 이 변경은 모든 서버의 재연결이나 비멱등 쓰기의 자동 재실행을 보장하지 않는다. fork-gate 자체의 별도 읽기 래퍼는 기존 연결 경로를 사용한다.
