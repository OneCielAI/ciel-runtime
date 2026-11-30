---
type: verification
title: Work 완료 보고 원장 버전 경합
description: 완료 영수증을 한 번만 저장하고 원장 버전 충돌을 재시도하는 경로의 검증 기록.
tags: [work, completion, cas]
timestamp: 2026-11-30
---

## 재현

feature HEAD `9bfd005` 격리 사본에서 완료 영수증이 `terminal/completion`을 기록한 직후 테스트 원장의 `paused` 정책을 갱신했다. 원래 버전으로 진행한 보고가 실제 `WorkParallelStore._change()`에서 `WorkParallelConflict: state changed; reread`를 반환했다. 운영에서 어떤 호출이 버전을 변경했는지는 확인하지 못했다.

## 변경과 범위

완료 영수증 저장은 한 번만 실행한다. 원장 완료 기록 작업에서 충돌하면 최신 원장 버전으로 최대 네 번 시도한다. 기존 리스·슬롯·계획 검증은 그대로 수행한다. 이미 원장이 갈라진 운영 리스를 소급 복구하지 않으며, 재시도 한도 초과 또는 두 저장 사이의 프로세스 중단을 복구하는 변경도 아니다.

## 확인

- Windows feature 격리 단일 재현: 수정 전 실제 버전 충돌, 수정 후 보고 `submitted` 및 슬롯 해제, 완료 영수증 쓰기 1회.
- beta 기준 Windows 회귀 139/139 통과. 새 회귀에서 원장 쓰기 버전 `v`, `v+1`, 검수 행 게시까지 확인했다.
- 기존 Linux Python 3.10·3.11 컨테이너에서 각각 139개 실행(134 통과, 5 건너뜀). 초기 호출은 이 브랜치에 없는 `test_work_parallel_receipts_history`를 지정해 실패했고, 실제 존재하는 완료 검수 및 영수증 두 모듈을 다시 실행했다.
- Ruff 및 `git diff --check` 통과. 배포 및 Andy n3201 복구는 이 기록으로 입증되지 않는다.
