# Providers — 지원 LLM 제공자

> 단일 등록 원천: `ciel_runtime_support/provider_adapters.py`와 `providers/` 패키지

---

## 제공자 목록

| 내부 ID | 레이블 | 프로토콜 | 기본 URL |
|---------|--------|---------|----------|
| `anthropic` | Claude Native | Anthropic Messages | Anthropic 공식 API |
| `ollama` | Ollama | Ollama Chat | `http://localhost:11434` |
| `ollama-cloud` | Ollama Cloud | Ollama Chat | 원격 Ollama |
| `deepseek` | DeepSeek.com | OpenAI Chat | `https://api.deepseek.com` |
| `opencode` | OpenCode Console | Anthropic Messages / OpenAI Chat / OpenAI Responses | `https://opencode.ai/inference` |
| `opencode-go` | OpenCode Go | Anthropic Messages / OpenAI Chat / OpenAI Responses | `https://opencode.ai/inference/go` |
| `kimi` | Kimi.com | Anthropic Messages / OpenAI Chat | `https://api.kimi.com/coding` |
| `zai` | Z.AI GLM | Anthropic Messages | `https://api.z.ai/api/anthropic` |
| `zai-api` | Z.AI Model API (API Key) | OpenAI Chat | `https://api.z.ai/api/paas/v4` |
| `zai-coding-plan` | Z.AI Coding Plan | Anthropic Messages / OpenAI Chat | `https://api.z.ai/api/coding/paas/v4` |
| `zai-start-plan` | Z.AI Start Plan | Anthropic Messages | `https://zcode.z.ai/api/v1/zcode-plan/anthropic` |
| `vllm` | vLLM | OpenAI Chat | 로컬/원격 vLLM |
| `sglang` | SGLang | Anthropic Messages / OpenAI Chat | `http://127.0.0.1:30000` (로컬/원격 SGLang 서버 root) |
| `lm-studio` | LM Studio | OpenAI Chat | 로컬 LM Studio |
| `nvidia-hosted` | Nvidia Hosted | OpenAI Chat | NVIDIA NIM Cloud |
| `self-hosted-nim` | Self Hosted NIM | OpenAI Chat | 로컬 NIM |
| `openrouter` | OpenRouter | OpenAI Chat | `https://openrouter.ai/api` |
| `tabitoken` | TaBiAI (Tabitoken.com) | Anthropic Messages / OpenAI Chat | `https://tabitoken.com` |
| `cielairouter` | CielAiRouter | Anthropic Messages / OpenAI Responses / OpenAI Chat | `https://ciel-router-01.ezonebot.com` |
| `fireworks` | Fireworks.ai | OpenAI Chat | `https://api.fireworks.ai/inference` |
| `xai` | xAI | OpenAI Responses / Chat | `https://api.x.ai/v1` |

### 선언형 OpenAI Chat 호환 제공자

아래 제공자는 동일한 OpenAI Chat/Models 계약을 공유하지만 각각 독립된 내부 ID,
레이블, 기본 endpoint, 모델 fallback과 별칭을 갖는다. API 키 또는 발급받은 access
token은 Bearer header로 전송하며, 사용자 지정 `base_url`로 사설 gateway도 사용할 수
있다.

| 범주 | 내부 ID |
|------|---------|
| 글로벌 API | `openai`, `gemini`, `groq`, `cerebras`, `cohere`, `huggingface`, `mistral`, `together`, `perplexity`, `openrouter` |
| 모델 gateway | `blackbox`, `chutes`, `featherless`, `hyperbolic`, `nebius`, `siliconflow`, `venice`, `vercel-ai-gateway` |
| 중국·아시아 | `alicode`, `alicode-intl`, `alims-intl`, `byteplus`, `glm-cn`, `volcengine-ark`, `xiaomi-mimo`, `xiaomi-tokenplan`, `mimo-free`, `mmf` |
| 수동 OAuth token | `cline`, `clinepass`, `codebuddy-cn`, `github`, `gitlab`, `iflow`, `kilocode`, `kimchi`, `qwen` |
| 동적 cloud endpoint | `cloudflare-ai`, `vertex`, `vertex-partner` |

`cloudflare-ai`, `vertex`, `vertex-partner`는 계정·프로젝트·region마다 URL이 달라
기본 URL을 추측하지 않는다. 각 서비스에서 발급된 OpenAI-compatible endpoint를
`base_url`로 명시해야 한다. “수동 OAuth token” 범주는 transport가 구현된 상태를
뜻하며, Ciel이 브라우저 로그인이나 refresh token을 대신 발급한다는 뜻은 아니다.

### Alibaba Model Studio Singapore

`alims-intl`의 기본 모델은 Singapore International scope의 rolling alias
`qwen3.8-max`다. 고정 스냅샷 `qwen3.8-max-0902`도 모델 목록에서 선택할 수 있다.
Token Plan은 공식 지원 ID인 rolling alias `qwen3.8-max`를 사용하며, Responses
API에서는 `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max` reasoning
effort를 그대로 전달한다. Chat Completions의 축약 effort 매핑과 혼용하지 않는다.
Alibaba Responses session cache의 공식 opt-in 계약에 따라
`x-dashscope-session-cache: enable`을 Responses 요청에 기본 전송한다. Chat과
Anthropic Messages 요청에는 이 header를 추가하지 않는다.
공식 한도에 맞춰 context window는 1,000,000, 최대 입력은 일반 모드 991,808,
thinking 모드 983,616, 최대 출력은 131,072로 취급한다. Codex에는 thinking 모드의
안전한 입력 상한인 983,616을 model catalog context로 제공한다.

신규 workspace endpoint는 계정별 Workspace ID가 필요하므로 Ciel이 이를 추측하지
않는다. Model Studio console에서 발급된 다음 OpenAI-compatible URL을 `base_url`에
입력한다.

```text
https://{WorkspaceId}.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1
```

이 URL을 사용하면 Claude용 native endpoint는 같은 workspace의
`/apps/anthropic`으로 파생된다. `alitoken`은 별도 구독·과금 계약의 Singapore Token
Plan endpoint를 계속 사용하므로 일반 `alims-intl` workspace URL과 혼용하지 않는다.

`kimi-k3`는 `alims-intl`과 `alitoken`의 준비 카탈로그에 포함된다. 공식 hard limit은
context와 최대 출력 모두 1,048,576 tokens다. Ciel의 기본 대화 출력 예산은 입력
history 공간을 보존하도록 131,072로 설정하며 사용자가 명시적으로 조정할 수 있다.
OpenAI Responses 요청도 upstream에는 Chat Completions로 변환한다. K3는 thinking-only이므로
`enable_thinking=true`와 thinking history 보존을 적용하고, 지원하지 않는
`thinking_budget` 및 가변 reasoning effort는 upstream에 보내지 않는다. Anthropic
Messages 요청은 공식 `/apps/anthropic` 계약을 그대로 사용한다.

Token Plan에서 인증된 `/models` 조회가 성공하면 그 계정별 결과가 준비 카탈로그보다
우선한다. 따라서 Alibaba가 해당 구독/계정에 K3를 실제 배포하기 전에는 Ciel이 모델을
강제로 노출하지 않는다. Coding Plan의 2026-08-26 공식 목록에는 K3가 없으므로
`alicode`와 `alicode-intl`에는 추가하지 않는다.

### Anthropic Messages 호환 제공자

`minimax`와 `minimax-cn`은 OpenAI 변환을 거치지 않고 Anthropic Messages 계약,
thinking 보존, `/v1/messages` endpoint를 사용한다.

### Azure OpenAI

`azure`는 deployment root를 `base_url`로 받고 `/chat/completions`를 결합한다.
인증은 Azure 규격의 raw `api-key` header를 사용하며 `api_version` 설정값을 query로
추가한다. 기본값은 `2024-10-21`이다.

### 범위 경계

9router 레지스트리의 검색, 임베딩, 이미지 생성, TTS/STT 항목은 LLM Provider
Adapter로 위장해 등록하지 않는다. 이들은 Ciel의 향후 capability별 port/adapter에
속한다. 또한 Cursor/Kiro의 비공개 wire protocol, 웹 cookie 재사용, client 위장
방식은 공식적이고 안정적인 API 계약이 아니므로 일반 Provider로 취급하지 않는다.

### xAI / Grok

`xai`는 일반 OpenAI 호환 목록이 아니라 전용 adapter다. `/v1/models`를 권위 있는
카탈로그로 사용하고, 연결할 수 없을 때 현재 문서화된 text 모델을 fallback으로
제공한다.

| 모델 | context | upstream |
|------|--------:|----------|
| `grok-4.6` | 500K | Responses / Chat, `xhigh` reasoning |
| `grok-build-0.1` | 256K | Responses / Chat |
| `grok-4.5` | 500K | Responses / Chat |
| `grok-4.3` | 1M | Responses / Chat |
| `grok-4.20-*` | 1M | Responses / Chat |

Codex의 `/v1/responses` 요청은 변환하지 않고 xAI Responses로 전달한다.
`POST /v1/responses/compact`도 xAI의 opaque `compaction` item과
`encrypted_content`를 수정하지 않고 전달한다. Responses 요청의
`prompt_cache_key`는 그대로 보존한다. Chat conversation affinity가 필요한 경우
workspace provider option `conversation_id`를 설정하면 `x-grok-conv-id` header로
전달한다.

Imagine image/video, Voice, STT/TTS 모델 ID는 text LLM 선택 메뉴에 섞지 않는다.
이 모델들은 media/speech capability adapter의 대상이다.

---

## 제공자 별칭 (PROVIDER_ALIASES)

다수의 별칭이 정규 ID로 매핑된다.  
예: `claude`, `native`, `claude-code` → `anthropic`  
예: `ds`, `deepseek.com`, `deepseek-api` → `deepseek`  
예: `or`, `openrouter.ai` → `openrouter`  
예: `sgl`, `sglang-local` → `sglang`

---

## Anthropic (Native / Routed)

- **Native 모드**: Claude Code가 직접 Anthropic API 호출. Router가 중계하지 않음.
- **Routed 모드**: Router가 중계하며 `ROUTED_COMPAT_PROMPT`를 시스템 프롬프트에 주입.
- Routed 모드는 기본적으로 표준 200K 컨텍스트를 사용한다. 1M 사용 크레딧
  beta를 명시적으로 사용할 때만 모델 ID에 `[1m]`을 붙인다.
- 공개 모델 ID 목록 (`ANTHROPIC_PUBLIC_MODEL_DEFAULT_IDS`):
  - `claude-fable-5-1`, `claude-fable-5`, `claude-opus-5-5`, `claude-opus-5`,
    `claude-opus-4-8`, `claude-sonnet-5`, `claude-sonnet-4-6`,
    `claude-haiku-4-5-20251001`, `claude-haiku-4-5`
  - 이 목록은 docs 페이지 스크랩 결과와의 **허용 목록**으로만 쓰인다. 페이지에
    내장된 카탈로그(`{"models":[...]}`, `lifecycle: active`)가 현재 라인업으로
    표시하는 모델은 허용 목록에 아직 없더라도 함께 통과한다 — 2026-09-22
    `claude-opus-5-5` 출시 당일, 페이지에는 있었지만 허용 목록이 뒤처져
    피커·레지스트리·`/v1/models` 어디에도 나타나지 않았다.
- 제한 접근 모델 (`ANTHROPIC_LIMITED_ACCESS_MODEL_IDS`):
  - `claude-mythos-5`, `claude-mythos-preview`

---

## Ollama / Ollama Cloud

- 로컬 Ollama 인스턴스 또는 원격 Ollama 서버 지원.
- 컨텍스트 윈도우 크기: `ollama_num_ctx_for_payload()`로 동적 계산.
- 모델 카탈로그: `https://ollama.com/api/tags` 에서 24시간 TTL 캐시.
- 라이브러리 페이지 파싱으로 태그별 컨텍스트 크기 자동 감지.
- 주요 모델 프리셋:

| 모델 | compat_max_tokens | thinking |
|------|------------------|---------|
| `glm-5.2:cloud` | 64 | ✅ |
| `glm-4.7` | 64 | ✅ |
| `deepseek-r1` | 64 | ✅ |
| `qwen3-coder` | 16 | ❌ |
| `llama3.3:70b` | 16 | ❌ |

Ollama의 GLM-5.2 모델 메타데이터와 Chat API에 맞춰 `think: true`와 최대
`options.num_ctx: 999424`(표시값 976K)를 사용한다. `tools`, `keep_alive`,
`options.num_predict`는 Ollama Chat API의 공식 필드 위치를 유지한다. Z.AI의
Anthropic thinking 객체나 문서로 확인되지 않은 GLM-5.2 effort 문자열은 Ollama
요청에 복사하지 않는다.

---

## DeepSeek

- OpenAI Chat 호환 API.
- API 키 필요.

---

## OpenCode (Console / Go)

OpenCode의 유료 서비스는 두 가지이고, ciel-runtime은 각각을 별도 provider로 둔다
(공식 문서 https://opencode.ai/docs/zen/ , https://opencode.ai/docs/go/ , 모델 카탈로그 2026-12-15 확인).

| provider | 서비스 | 과금 | 기본 URL | 기본 모델 |
|----------|--------|------|----------|-----------|
| `opencode` | OpenCode Console (구 OpenCode Zen) | 종량제: 크레딧 충전 후 요청마다 차감 | `https://opencode.ai/inference` | `claude-sonnet-4-6` |
| `opencode-go` | OpenCode Go | 구독: Go $10/월, Go Plus $40/월, Go Teams 인당 $20/월 | `https://opencode.ai/inference/go` | `kimi-k3` |

- 예전 Zen 주소(`https://opencode.ai/zen`, `https://opencode.ai/zen/go`)를 기본값으로
  저장한 설정은 마이그레이션 `opencode_console_go_inference_20261115`가 새 주소로 옮긴다.
  직접 지정한 주소는 바꾸지 않는다.
- 모델 목록과 모델별 프로토콜은 공식 live catalog(`/inference/v1/models`,
  `/inference/go/v1/models`)의 `api`·`recommended_api`를 따른다(`providers/opencode_catalog.py`).
  2026-12-15 snapshot: Console 전체129행 중 chat85개, Go 전체38행 중 chat32개.
  decision·embedding·image·video·speech·transcription 등 명시적 비-chat 항목은
  선택 목록에서 제외한다. 12-15에 추가된 chat 모델과 공식 context/출력 한도:

  | plan | model | context | input | output | 권장 API |
  |------|-------|---------|-------|--------|----------|
  | Console | `gpt-6.3-astra` | 1,050,000 | 922,000 | 128,000 | responses |
  | Console | `qwen3.8-omni-flash` | 1,000,000 | - | 131,072 | chat |
  | Console·Go | `deepseek-v4.1-flash-fast` | 1,000,000 | - | 384,000 | chat |
  | Console·Go | `muse-ember-1.1-free` | 1,048,576 | - | 270,000 | responses |
  | Console | `flint-v1.1-free` | 262,144 | - | 262,144 | chat |

  Console catalog에서 `gpt-5-nano`·`flint-40b-free`·`seaglass-alpha-free`·
  `tinsel-alpha-free`가 빠졌다. 저장된 선택은 지우지 않고 과거 프로토콜로 계속
  라우팅한다. 기존 모델의 context/input/output 한도는 12-07과 같다. Go Step-5는
  low~max effort·sampling을 새로 공표했고, MiniMax M4는 video 입력 modalities가
  추가됐다(런타임 media 변환 지원을 뜻하지 않는다). 문서 표에만 있고 live catalog에
  없는 `kimi-k2.5`·`kimi-k2.6`·`tidepool-alpha-free`·`gpt-5-nano`는 한도를
  추정하지 않으며, SubQ Savant 1.4 Free는 문서의 Chat 표기 대신 catalog의
  responses 권장을 따른다.
- `limit.context/input/output`를 모델별 metadata와 확인된 출력 상한으로 반영한다.
  최대 출력 한도와 사용자가 지정한 실제 출력값은 별개이며 명시 출력값을 덮어쓰지 않는다.
  같은 모델도 plan별 프로토콜·한도가 다를 수 있다. endpoint override가 최우선이다.
  복수 API는 지원 API 중 recommended를 우선한다. 공식 OpenCode의 모든 text 모델은
  다른 API로 번역 제공된다는 문서에 따라 Gemini chat은 Messages 번역 경로를 쓴다.
  모델 제공 여부는 계정별 이용 권한을 보장하지 않는다.
- 전체 chat 카드의 tools/reasoning·정확한 effort 목록/default·sampling 지원 여부와
  입력 modalities를 보존한다. 모델 전환 시 파생된 capability도 갱신한다.
  명시적으로 미지원인 sampling만 wire에서 제외하고, 미기재 값은 추정하지 않는다.
  예: MiniMax M4는 sampling3종 미지원·default max, GLM-5.4는 low/high/max,
  Step-5는 low/medium/high/xhigh/max다. 카드의 audio/video/PDF는 런타임 변환 지원과 별개다.
- 기존 `20261115` 마이그레이션의 퇴역 모델 처리 범위는 당시 snapshot으로 고정한다.
  `opencode_chat_catalog_additive_20261207`·`opencode_chat_catalog_additive_20261215`는
  새 모델만 중복 없이 추가하며,
  저장된 현재 모델·사용자 모델·URL·endpoint override·키를 변경하지 않는다.
  live 목록에 없다는 이유만으로 과거 저장 모델을 삭제하지 않으며, 그 모델의 과거
  프로토콜도 보존한다. 따라서 오프라인/사용자 모델을 합친 메뉴 수는 snapshot 수와 다르다.
- Console 문서 기준으로 무료 모델은 OpenCode 클라이언트 전용이며, 다른 클라이언트는
  유료 모델이나 Go를 쓰도록 안내한다. Go는 클라이언트 고유 User-Agent와 대화별 고정
  세션 ID(`x-opencode-session`, Claude Code·Codex는 자체 세션 헤더 인식)를 요구한다.
- Gemini의 native `generate-content`/`interactions` 정보는 유지하되 공식 OpenCode
  origin에서는 `messages (provider-translated)`로 표시·중계한다. custom URL에
  동일 번역을 가정하지 않으며 명시 endpoint override를 우선한다. Google native wire
  자체의 구현을 뜻하지 않는다.
- Anthropic Messages, OpenAI Chat, OpenAI Responses 엔드포인트를 지원.
  OpenCode provider가 API 계열별 base(`operation_base_url`)를 직접 소유한다. 모델의 프로토콜
  (카드 `recommended_api` → 명시 endpoint override 우선)에 따라 plan 루트
  (`/inference` 또는 `/inference/go`, custom URL이면 그 URL) 뒤에 공식 문서 경로를 붙인다:
  Messages `/anthropic/v1/messages`, Chat `/openai/v1/chat/completions`,
  Responses `/openai/v1/responses`(compact는 `/compact` 추가). 모델 목록은 `/v1/models`.
  생성 요청뿐 아니라 호환성 테스트의 native 요청·API 키 확인·endpoint probe도 같은
  경로를 쓴다. 카탈로그가 주는 `base_url`은 실행 주소로 쓰지 않는다.
- IPv6 preferred 기본값 (`default_provider_ip_family()` 반환 `"ipv6-preferred"`).
- 엔드포인트 별칭:
  - `messages` / `anthropic` → `anthropic-messages`
  - `chat` → `openai-chat`
  - `responses` → `openai-responses`
  - `gemini` / `google` → `google-generative`

---

## Kimi (Moonshot)

- 기본 모델: `kimi-for-coding`
- Claude Code 경로는 Kimi 공식 Claude Code 설정과 맞춰 Anthropic Messages 호환 엔드포인트를 우선 사용한다.
- Codex/Codex App 경로는 Codex의 OpenAI Responses 입력을 OpenAI Chat 호환 요청으로 변환해 `https://api.kimi.com/coding/v1/chat/completions`로 보낸다.

---

## ZAI (Z.AI GLM)

Z.AI의 API key, Coding Plan, Start Plan을 서로 다른 provider profile로 보존한다.
기존 `zai` provider와 그 수동 API key는 마이그레이션하거나 덮어쓰지 않는다.

| profile | 인증 | Ciel OpenAI 경로 | Anthropic 경로 |
|---------|------|------------------|----------------|
| `zai` | 기존 수동 API key | 해당 없음 | `https://api.z.ai/api/anthropic` |
| `zai-api` | 일반 종량제 API key | `https://api.z.ai/api/paas/v4` | 공식 모델 문서에서 일반 API용 별도 Anthropic URL을 확인하지 못했으므로 사용하지 않음 |
| `zai-coding-plan` | Coding Plan API key 또는 `--profile coding-plan` OAuth | `https://api.z.ai/api/coding/paas/v4` | `https://api.z.ai/api/anthropic` |
| `zai-start-plan` | ZCode OAuth shared Start Plan JWT | 제공되지 않음 | `https://zcode.z.ai/api/v1/zcode-plan/anthropic` |

Coding Plan의 OpenAI Chat/Anthropic URL은 Z.AI 공식 Tool Integration 문서에
기재된 값이다. Start Plan 계약은 Mia에 설치된 공식 ZCode Desktop 3.9.1의
`~/.zcode/v2/config.json`, 배포 번들 및 실행 로그에서 확인했다. 이 프로필은 Coding
Plan 주소를 상속하지 않으며 최종 요청은
`https://zcode.z.ai/api/v1/zcode-plan/anthropic/v1/messages`로 전송한다. 모델 요청마다
공식 Aliyun CAPTCHA SDK가 발급한 일회성 결과를
`X-Aliyun-Captcha-Verify-Param`, region을
`X-Aliyun-Captcha-Verify-Region`으로 전송한다. Ciel은 이 값을 우회하거나 위조하지
않고, 요청을 일시 정지한 뒤 state-bound 검증 페이지에서 받은 결과만 사용한다.

```bash
ciel-runtimectl zai-oauth login --profile coding-plan
ciel-runtimectl zai-oauth status --profile coding-plan
ciel-runtimectl zai-oauth login --profile start-plan
ciel-runtimectl zai-oauth status --profile start-plan
```

Coding Plan 로그인은 CLI의 최종 plan API key만 `zai-coding-plan`에 저장한다.
Start Plan 로그인은 같은 공식 ZCode OAuth init/poll 흐름이 저장한 암호화
`zcodejwttoken`을 `zai-start-plan`에 가져온다. 이미 로그인된 환경에서는
`ciel-runtimectl zai-oauth import --profile start-plan`을 사용할 수 있으며, 이전
ZCode 버전의 선택된 Desktop provider는 fallback으로만 읽는다. 두 프로필은
자격증명과 endpoint를 공유하지 않으며, 기존 `zai` credential도 변경하지 않는다.

- 기본 모델: `glm-5.3[1m]`
- GLM-5.3은 reasoning을 끌 수 없으며 `low`, `high`, `max` effort만 사용한다.
- `zai`, `zai-api`, `zai-coding-plan`은 Managed MCP 서버 `web-search-prime`,
  `web-reader`, `zread`를 사용할 수 있다.
- 공식 모델 한도:

| 모델 접두사 | 컨텍스트 | 최대 출력 |
|-----------|---------:|----------:|
| `glm-5.3` | 1,000,000 | 131,072 |
| `glm-5.2` | 1,000,000 | 131,072 |
| `glm-5.1` | 200,000 | 131,072 |
| `glm-5-turbo` | 200,000 | 모델별 동적 값 |
| `glm-4.7` | 200,000 | 모델별 동적 값 |

---

## Meta Model API / Muse Spark

- `muse-spark-1.3`과 `muse-spark-1.3-contributor`를 기본 1.3 계열로 제공한다.
- Responses, Chat Completions, Messages를 각각 네이티브 프로토콜로 전달한다.
- Responses의 `web_search`, `tool_search`, `defer_loading` 서버 도구와 검색
  결과·URL citation을 보존한다.
- 이미지, MP4 비디오, WAV/MP3 오디오, PDF/텍스트/JSON 문서 블록을 프로토콜별
  원형으로 전달한다. Muse Spark 1.3 오디오는 Meta가 제한적 지원으로 명시하므로
  고품질 오디오 작업에는 1.2 또는 Muse Voice Transcribe를 사용한다.
- 인라인 파일은 최대 50,000,000 bytes이며, `/v1/files`는 파일당 1 GiB와 팀당
  100 GiB를 지원한다. 추론용 업로드 purpose는 `user_data`이다.
- PDF는 텍스트 기준 처음 100페이지와 페이지 이미지 기준 처음 50페이지를 처리한다.
- Files API 업로드·목록·내용 조회·삭제는 로컬 라우터와 인증된 Remote Bridge에서
  Meta 자격 증명으로 전달된다. 대용량 multipart 업로드는 메모리에 통째로 적재하지
  않고 스트리밍된다.

---

## vLLM / LM Studio

- OpenAI 호환 로컬 서버. vLLM의 Messages 경로는 `thinking`과 `output_config.effort`를 전달하고, Chat Completions 경로는 명시 강도를 `reasoning_effort`로 변환한다. 실제 동작은 vLLM 버전과 모델 템플릿에 따르며, [vLLM reasoning 문서](https://docs.vllm.ai/en/stable/features/reasoning_outputs.html)를 참고한다.
- LM Studio 최소 컨텍스트: 32,768 토큰.
- LM Studio 기본 컨텍스트: 65,536 토큰.

---

## SGLang

- 내부 ID `sglang`, 별칭 `sgl`, `sglang-local`. 기본 Base URL은 서버 root
  `http://127.0.0.1:30000`이며 끝의 `/v1`은 Anthropic 경로에서 제거된다.
- SGLang 서버는 플래그 없이 Anthropic Messages(`/v1/messages`)를 등록한다. 기본은
  native(`native_compat=true`)로 Messages 요청을 보내며, Chat Completions만 제공하는
  Base URL은 native를 끄고 라우터 변환을 쓴다.
- Messages는 `thinking`과 `output_config.effort`를 전달한다. 요청 제어와 서명된
  추론 이력·응답 블록의 보존은 별개다. Chat Completions는 명시 강도를
  `reasoning_effort`로 변환한다. 요청을 실제로 적용할 수 있는지는 서버 버전,
  모델 및 reasoning parser에 따르며 지원하지 않는 모드는 서버가 거절할 수 있다.
- 서버는 모델 하나를 띄운다. `/v1/models`의 모델을 자동 선택하고, 카드의
  `max_model_len`(서버 `--context-length`)으로 컨텍스트 상한과 출력 예산을 맞춘다.
- 인증은 `Authorization: Bearer`만 읽는다. `--api-key` 없이 띄운 서버에는 키 없이
  `Bearer not-used`를 보낸다. `x-api-key`는 보내지 않는다.
- 도구 호출이 `tool_use` 블록으로 오려면 서버를 모델에 맞는 `--tool-call-parser`로,
  thinking은 `--reasoning-parser`로 띄워야 한다. 없으면 도구 호출이 텍스트로 온다.
- 서버의 채팅 템플릿 제약 때문에 대화 중간의 system 메시지는 최상위 `system`으로 옮긴다.
- 출처: [SGLang Anthropic-Compatible API](https://docs.sglang.io/docs/basic_usage/anthropic_api.md).

---

## NVIDIA Hosted / Self-Hosted NIM

- NVIDIA NIM Cloud 또는 로컬 NIM 인스턴스.
- NVIDIA 전용 베이스 URL 검증 함수: `invalid_nvidia_hosted_base_url()`.
- 기본 컨텍스트 크기 (`nvidia_hosted_context_default()`):
  - Kimi K2.6: 262,144
  - DeepSeek: 131,072
  - GLM/Qwen: 65,536

---

## OpenRouter

- 단일 API로 다수 모델 접근.
- OpenAI Chat 호환.

## TaBiAI (Tabitoken.com)

- 내부 ID: `tabitoken` (`tabi`, `tabiai`, `tabi-token` 별칭 지원).
- 공식 공개 pricing catalog의 활성 모델 4개를 기본 catalog로 제공한다:
  `claude-opus-4-8`, `claude-opus-4-8-thinking`, `claude-opus-5`,
  `claude-opus-5-thinking`.
- Claude 요청은 `POST /v1/messages`, Codex/OpenAI 요청은
  `POST /v1/chat/completions`로 보낸다.
- 모든 endpoint에 `Authorization: Bearer <TOKEN>`을 사용한다. 공식 API Detail에
  표시된 `x-api-key`는 Anthropic 형식 endpoint가 추가로 허용하는 대체 인증이다.
- `-thinking` 모델의 OpenAI Chat 요청에만 `reasoning_effort`를 전달한다.

## CielAiRouter

- 내부 ID: `cielairouter` (`ciel-ai-router`, `ciel-router` 별칭 지원). 기본 서버는
  `https://ciel-router-01.ezonebot.com`(서버 루트), 기본 모델은 콤보 `ASTRA`.
- 인증은 CielAiRouter가 발급한 라우터 API 키를 `Authorization: Bearer`로 보낸다.
- 런타임마다 자기 프로토콜을 그대로 쓴다: Claude Code → `POST /v1/messages`,
  Codex → `POST /v1/responses`(compact 포함), 그 밖 → `POST /v1/chat/completions`.
- 모델 목록은 CielAiRouter VS Code 확장(ciel-copilot)과 같은 방식으로 읽는다:
  `GET /v1/models?prefix=alias&configuredOnly=true&availableOnly=true`로 서버가
  라우팅 가능한 모델만 고르게 한 뒤, chat 모델이 아닌 행(`type`이 chat이 아니거나
  `supported_endpoints`에 chat/responses가 없음)과 중복 prefix mirror(`parent`)를
  뺀다. 에이전트 CLI용이므로 `tool_calling`과 thinking을 모두 지원하는 모델만 남긴다.
- 목록은 키마다 다르므로 모델 캐시 키에 API 키의 SHA-256 지문(앞 16자)을 넣는다.
- 모델을 고르거나 스펙을 새로 반영하면 카탈로그 항목에서 `context_length`를
  `context_window`/`max_model_len`으로 가져온다.
  - Claude 모델(`claude-` 이름): Claude Code가 네이티브처럼 출력 한도와 effort/thinking
    지원을 스스로 정하도록 `max_output_tokens`와 `claude_code_supported_capabilities`를
    비운다(직접 설정한 출력 한도는 유지). 라우터는 카탈로그 출력 한도를 넘는
    `max_tokens`만 낮춘다.
  - 그 밖의 모델: 카탈로그 `max_output_tokens`를 출력 한도로, `effort_tiers`와 thinking
    여부로 Claude Code 지원 능력(`effort`, `xhigh_effort`, `max_effort`, `thinking`)을 만든다.
  - Codex: 같은 이름의 Codex 내장 모델(effort 접미사를 뗀 이름 포함)을 템플릿으로 써서
    지시문과 도구 설정을 이어받고, effort 단계는 `effort_tiers` 중 Codex 어휘
    (low~ultra)에 있는 값으로 만든다. 템플릿의 `upgrade`/`availability_nux`는 물려받지
    않는다(Codex 0.160.0의 `gpt-5.6-sol`은 `gpt-6-sol`로 이전을 안내해, 그대로 두면
    라우팅 모델이 내장 모델로 바뀐다).
- 실행할 때마다(Claude Code, Codex) 캐시된 카탈로그로 현재 모델의 프로파일을 다시
  적용하고 저장한다. 라우터와 상태줄은 저장된 설정을 읽기 때문이다.
- 실행 전 Base URL 점검은 필터 목록을 10초 제한으로 요청한다(서버 캐시가 비었을 때
  2.56초까지 측정되어 기본 2.5초 제한에서 실행이 막혔다).
- 선택한 모델의 요청에서 `reasoning_effort`, `reasoning.effort`,
  `output_config.effort` 값이 `effort_tiers`에 없으면 그보다 낮은 가장 가까운 단계로 낮춘다.
- 서버의 Thinking Budget 설정이 `auto`이면 클라이언트 추론 필드가 제거된다
  (OmniRoute `services/thinkingBudget.ts`). Codex 추론 표시에는 `passthrough`가 필요하다.

---

## Fireworks.ai

- 고속 추론 서비스.
- OpenAI Chat 호환.
- 기본 계정 ID: `fireworks`

---

## IP 패밀리 정책

일부 제공자(특히 OpenCode)는 IPv6 preferred 정책을 사용한다.

| 값 | 의미 |
|----|------|
| `auto` | 시스템 기본 |
| `ipv4` | IPv4만 허용 |
| `ipv6` | IPv6만 허용 |
| `ipv4-preferred` | IPv4 우선, IPv6 폴백 |
| `ipv6-preferred` | IPv6 우선, IPv4 폴백 |

---

## 관련 문서
- [[Architecture]] — 제공자 아키텍처 계층
- [[Configuration]] — 제공자 설정 방법
- [[Rate-Limiting]] — API 키 관리
