---
type: verification
title: Prody n1570 수동 작업트리 준비
description: Git 작업트리 준비와 기존 네이티브 포크의 실행 경로 변경을 구분한다.
tags: [work, workspace, recovery]
timestamp: '2026-12-04'
---

- `n1570`의 현재 리스 `1ef074ffb9a04b14892c63e4f7b41e1f`에 해당하는 `sgswms/.claude/worktrees/work-parallel-f5f7510bca4ee4aab62cc65b`를 수동 준비했다. Git 등록과 HEAD `6cf8d9a2b439ad7ecd85600c8614f8c432127c68`, 소유 기록 `ready`를 확인했다.
- 시작 디렉터리가 홈으로 기록된 기존 포크에 새 `cwd`가 실제 적용됐다는 근거가 없다. 관리 작업트리 소유 기록은 `host_id=null`이며 실행 원장과 보드 대기를 변경하지 않았다. 이전 작업트리의 변경도 건드리지 않았다.
- 새 포크의 실행 디렉터리와 관리 Git 작업트리는 별도다. 디렉터리를 명시해도 Git 작업트리의 소유·검수 상태가 생기지는 않는다.
