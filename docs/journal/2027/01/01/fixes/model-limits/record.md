---
type: fix
title: 모델 목록의 컨텍스트·출력 한도를 실제 설정에 반영
description: 컨텍스트 크기가 반영되지 않고 출력이 32K·64K로 잡히던 원인 조사와 수정
status: completed
timestamp: 2027-01-01T00:00:00Z
tags: [context-window, max-output-tokens, model-catalog, cielairouter, claude-code]
---

## 목표

모델 조회에서 받은 컨텍스트 크기가 설정과 화면에 반영되고, 출력 한도를 컨텍스트 크기에 맞게 잡는다. 사람이 입력한 값은 유지한다.

## 원인

| 원인 | 근거 |
|---|---|
| cielairouter·o‍pencode 외 프로바이더는 목록의 컨텍스트를 `max_model_len`에만 적었다. `context_window`는 기본값(vLLM 32,768, 일반 131,072)에 남았다 | 수정 전 모델 선택 측정: vLLM 컨텍스트 32,768·출력 4,096, OpenRouter 262,144·8,192 (목록은 872,000) |
| 목록의 `max_output_tokens`, `max_completion_tokens`, `top_provider.max_completion_tokens`, `context_window`, `max_input_tokens`를 읽지 않았다 | `project_model_metadata`는 `owned_by, root, object`만 남김 |
| Claude Code는 모르는 모델 ID에 32,000을 요청한다. cielairouter의 Claude 모델에는 출력값을 일부러 주지 않았다 | claude.exe 2.1.351 측정: opus-4-8 64000, sonnet-4-6 32000, `ciel-runtime-...` 별칭 32000 |
| 게이트웨이 목록이 `_Walkie_Main_OneCiel`, `_Walkie_P1`의 출력을 65,536(P1-SAMA 64,000)으로 알린다 | 로컬 `model-registry.json`, 작업공간 설정 |
| LLM 프리셋이 작은 고정값을 적었다 | `balanced` 적용: 컨텍스트 32,768, 출력 2,048~4,096 |
| 262,144 이하에서는 모델 상한과 무관하게 출력을 8,192 이하로 낮췄다 | `small_context_output_token_cap` |
| DeepSeek 기본 출력 8,192 | [DeepSeek 공식 표](https://api-docs.deepseek.com/quick_start/pricing): 최대 384K |
| 컨텍스트 입력값이 실행할 때마다 카탈로그 값으로 덮였고, 저장된 목록을 계속 썼다 | [Sarah 진단](../../diagnostics/sarah-context-window/record.md) |

## 적용 규칙 (`ciel_runtime_support/model_limits.py`)

1. 컨텍스트: 목록 값. 사람이 입력한 더 작은 값은 유지. 모델보다 큰 값은 모델 크기로 낮춘다.
2. 출력, 목록이 상한을 알릴 때: `min(상한, 128000, 컨텍스트/4)`.
3. 출력, 상한이 없을 때: 800K 이상 128,000. 256K 초과 64,000. 그 이하는 프로바이더 기본값.
4. cielairouter: 800K 이상 별칭은 목록 상한이 작아도 128,000을 요청한다. 업스트림이 400/422로 거절하면 목록 상한으로 한 번 다시 보낸다.
5. 직접 입력한 출력값은 그대로 둔다.
6. 프리셋: 모델 한도가 프리셋 숫자보다 우선한다. `long-context-*`, `million-*`는 고른 크기를, `fast`는 짧은 출력을 유지한다.
7. 일반 프로바이더는 선택할 때뿐 아니라 실행할 때도 적용한다. cielairouter는 실행할 때 목록을 새로 받는다.
8. 872,000처럼 1M 미만인 모델에는 `[1m]`을 붙이지 않는다.

## 검증

### 실제 실행기 E2E (`evidence/limits_e2e.py`)

실제 `ciel-runtime` 실행기와 claude.exe, 로컬 스텁, 가짜 키, 격리된 설정. 목록은 872,000이다.

| 시나리오 | 상태줄 | 업스트림 `max_tokens` |
|---|---|---|
| gateway (저장값 1,000,000, 목록 출력 65,536) | `ctx 1,200/872,000` | 수정 전 65536, 수정 후 128000 |
| gateway-refuse (스텁이 65,536 초과 거절) | `ctx 1,200/872,000` | 128000 → 400, 65536 → 200 |
| vllm (기본값 32,768/4,096) | `ctx 1,200/872,000` | 수정 전 4096, 수정 후 128000 |
| typed (사람이 600,000/40,000 입력) | `ctx 1,200/600,000` | 40000 |

- [gateway 화면](evidence/gateway-screen.png), [vllm 화면](evidence/vllm-screen.png), [typed 화면](evidence/typed-screen.png)
- 각 실행에서 라이브 `~/.claude/settings.json`은 변하지 않았고 라우터 포트는 닫혔다.
- [Sarah 재현 스크립트](../../diagnostics/sarah-context-window/evidence/restart_probe.py): 게이트웨이가 872,000으로 바뀐 뒤 재시작하면 872,000이 저장된다(수정 전 1,000,000).

### 테스트

| 그룹 (`scripts/run_test_group.py`) | 결과 |
|---|---|
| router | 1,819개 통과 (건너뜀 1) |
| runtime | 483개 통과 (건너뜀 19) |
| channel | 649개 통과 (건너뜀 80) |
| `test_model_limits.py` (신규) | 13개 통과 |
| unit | 커밋 시점에 실행 중. 결과는 GitHub CI에서도 확인 |

`[1m]` 조건을 빼면 해당 테스트가 실패하는 것을 확인했다.

## 알아둘 점

- 실제 CielAiRouter가 65,536 별칭에 128,000을 받는지는 확인하지 않았다. 스텁으로만 거절 후 재전송을 확인했다.
- 출력을 128K로 잡으면 라우터가 그만큼을 비워 두므로 gateway 시나리오의 Claude Code `effectiveWindow`가 756,080에서 695,040으로 줄었다.
- 표시가 없던 이전 설정에서 프로바이더 기본값·프리셋 크기와 같은 컨텍스트 값은 직접 입력한 것인지 구분할 수 없어 목록 값을 따른다.
- Ollama, 네이티브 Anthropic, LM Studio 설정 방식은 바꾸지 않았다.
- 실행 중인 세션에는 적용되지 않는다. 설치한 뒤 다음 실행부터 반영된다.
