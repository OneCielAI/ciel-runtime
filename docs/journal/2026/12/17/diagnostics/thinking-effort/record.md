---
type: Investigation
title: Thinking and effort routing
description: Trace request controls across provider protocols.
tags: [router, thinking, effort]
timestamp: 2026-12-17
---

## 목표

`thinking` 활성화와 추론 강도가 어디에서 전달·변환·누락되는지, SGLang 전용 문제인지 공유 경로인지 구분한다. 동일 요청을 격리 루프백에서 비교하며 운영 설정을 변경하지 않는다.

## 결과

`f8d9021`의 실제 `RouterHandler`에 `thinking: {type: adaptive}`와 `output_config.effort: low/high`를 전송하고, 루프백 업스트림에서 HTTP 요청을 캡처했다. 자격증명은 테스트용이며 실 모델로 보내지 않았다.

| 경로 | 관측한 업스트림 요청 |
| --- | --- |
| SGLang, vLLM, LM Studio, OpenCode의 Claude 모델 (Messages) | `thinking` 누락, `output_config.effort`는 low/high 각각 전달 |
| Anthropic, Kimi (Messages), 보존 설정을 켠 SGLang 대조군 | `thinking` 및 `output_config.effort` 둘 다 전달 |
| DeepSeek (Messages) | `thinking` 전달, 어댑터 정규화로 low/high 모두 high |
| SGLang, vLLM, OpenRouter (Chat Completions) | 이 형태의 입력에 대해 캡처한 추론 제어 필드 없음 |
| OpenCode (Chat Completions / Responses) | 각각 `reasoning_effort` / `reasoning.effort`로 변환 |
| Ollama gpt-oss (Ollama Chat) | `think: low` / `think: high`로 변환 |

Messages에서 `native_compat`는 경로만 고른다. `anthropic_thinking_policy.py:254-278`는 thinking 계약 보존이 꺼진 경로에서 요청의 `thinking`을 제거한다. Chat Completions는 `provider_request_builder.py:418-440`에서 어댑터의 effort 매핑에 의존한다. SGLang과 vLLM의 기본 매핑은 `None`, OpenRouter의 매핑은 `reasoning_effort`와 내부 힌트를 보지만 `output_config.effort`는 보지 않는다. 응답 블록 숨김은 요청 제어와 별개다.

## QA

14개 경로 × 2개 강도, 28개 HTTP 관측 모두 예상한 엔드포인트와 필드에 일치. 재현 스크립트와 필드 한정 캡처는 `.local/tmp/thinking-effort-matrix.py` 및 `.local/tmp/thinking-effort-matrix.json`에 저장했다. 운영 라우터 로그에도 SGLang `/v1/messages` 전송 전 `removed Anthropic thinking request`가 확인된다. 제공된 Splash 비교는 활성화 필드 없이는 effort가 적용되지 않는다는 관측이며 여기서 독립 재실행하지 않았다. 다른 실제 엔진에서 강도가 적용됐는지도 미검증이다. 조사 시점에는 제품 코드, 운영 설정 및 배포를 변경하지 않았다.

## 수정 및 검증

- Messages에서 `thinking` 요청 제어 전달과 서명된 이력 및 응답 보존을 독립시켰다. SGLang·vLLM과 추론 지원이 확인된 OpenCode Claude 모델의 Messages 경로에서 요청 제어를 전달한다. LM Studio에 대해서는 해당 제어 계약을 확인하지 못해 기존 경로를 유지한다.
- SGLang·vLLM·OpenRouter Chat Completions는 `output_config.effort`를 `reasoning_effort`에 반영한다. `thinking.type=disabled`는 `none`으로 전달되며 서버 모델이 실제로 이를 허용할지는 서버 계약에 따른다. Anthropic·Ollama·Responses 기존 분기는 변경하지 않았다.
- 수정 후 14개 경로, 28개 루프백 HTTP 검증 통과. Windows와 Linux 회귀 실행 및 설치 검증을 별도로 기록한다.
- 설치된 SGLang `0.5.24.dev1+gcd1dc28` 프로토콜 소스에서 `adaptive` 활성화와 `output_config.effort` 해석을 확인했다. reasoning parser가 없거나 요청한 모드를 지원하지 않으면 서버가 거절할 수 있다. SGLang 자체의 모델별 추론 성능이나 실제 서비스의 강도 적용은 이 루프백 검증 범위가 아니다.

## 배포 QA

- Windows 프로바이더 회귀 176 통과, 1 skip, 24 subtests. Linux 프로바이더/아키텍처 회귀 395 통과, 43 skip, 765 subtests.
- 첫 CI `50128887522`의 unit 3/3은 facade 4,990줄이 기존 4,980줄 제한을 넘겨 실패했다. 로직을 기존 provider contract projection 모듈로 이동한 `51276ff`에서 4,980줄 및 Linux 대상 테스트 25개, 루프백 28개를 재검증했다. 두 번째 CI `50132246631`에서 unit 3/3을 포함한 10개 작업 및 게시가 모두 성공했다. npm `theta`의 `0.2.51-theta.20261217-191548.51276ff`와 `gitHead=51276fffdacf671f3f46a53a014b8eef4428f161`를 확인했다.
- 등록 홈, global npm, Celly, Grant에 `0.2.51-hotfix.51276ff` 설치. 각 설치본에서 루프백 14개 경로 × 2가지 effort 통과. 기존 세션을 재시작하지 않았다.

## Citations

1. [SGLang Anthropic-Compatible API](https://docs.sglang.io/docs/basic_usage/anthropic_api#parameters)
2. [SGLang v1.0.0 thinking and effort mapping](https://github.com/sgl-project/sglang/blob/v1.0.0/python/sglang/srt/entrypoints/anthropic/serving.py#L583-L623)
3. [vLLM reasoning controls](https://docs.vllm.ai/en/stable/features/reasoning_outputs.html)
4. [LM Studio Messages API](https://lmstudio.ai/docs/developer/anthropic-compat/messages)
