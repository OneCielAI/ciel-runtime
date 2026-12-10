# Module Map — 파일별 역할 요약

> 2026-08-12 MCP 소유권 변경: 이 문서 아래의 외부 MCP channel probe,
> proxy, SSE/Streamable HTTP worker, session/restore 관련 항목은 과거 구조를
> 설명하는 보존 기록이며 현재 소스에서는 삭제되었다. 현재 경계는
> `docs/MCP-Channels.md`를 기준으로 한다. Web Chat/명시적 Ciel wake와
> stateless `/ca/mcp` 내부 도구만 Ciel이 소유한다.

---

## Python 소스

### `ciel_runtime.py`

메인 호환 엔트리포인트이자 composition root. 라우터 조정, 제공자 설정, CLI 및 레거시 변환의 공개 이름을 보존하되, 시그니처가 완전히 같은 무상태 함수는 support 구현을 직접 re-export하고 orchestration만 typed service로 조립한다.
파일 크기와 줄 번호는 빠르게 변하므로 아래 표는 물리적 줄 범위가 아니라 논리적 영역을 나타낸다.

주요 구역:

| 영역 | 내용 |
|---------|------|
| 기반 | 임포트, 플랫폼 유틸리티, 경로, 포트 및 전역 설정 |
| 설정 | 설정 마이그레이션, 캐시, 제공자·모델·API 키 선택 |
| 프로토콜 | Anthropic, OpenAI, Ollama 요청·응답과 스트리밍 호환 계층 |
| 라우터 | `RouterHandler`, 런타임 라우터 위임, 업스트림 전달 |
| 메시지 | Web Chat/명시적 Ciel wake, LLM cursor, delivery acknowledgement, 터미널 주입 |
| 런처 | Claude, Codex, Codex App Server, AGY 프로세스 실행 |
| CLI/UI | 메뉴, 상태, 설정 명령, 설치 및 업데이트 진단 |

---

### `ciel_runtime_support/__init__.py`

패키지 초기화. 빈 파일.

### `ciel_runtime_support/architecture.py`

아키텍처 계약 정의:
- `ProviderConfig`, `RuntimeConfig`, `LaunchSpec`
- `RuntimeCommand`, `ModelInfo`, `RateLimitState`
- 추상 클래스: `RuntimeAdapter`, `ProviderAdapter`, `ToolDialect`

→ [[Architecture]]

### `ciel_runtime_support/claude_router.py`

Claude Code의 Anthropic Messages HTTP routing Application Service. 문자열 키 기반의 거대 dependency dict 대신 Core, Pipeline, Shortcuts, Delivery, Routing, Normalization, Transport, Response 등 최대 10필드의 typed port 그룹을 사용한다.

### `ciel_runtime_support/openai_responses_router.py`

Codex/OpenAI Responses 요청의 protocol 변환, provider routing, channel delivery acknowledgement와 오류 mapping을 조정하는 Runtime Application Service. Core, Conversion, Routing, Delivery, Output 포트는 각각 최대 10필드로 제한한다.

### `ciel_runtime_support/openai_responses_stream.py`

OpenAI Responses 성공·오류 payload를 JSON 또는 Codex-compatible SSE lifecycle event sequence로 투영하는 Protocol Transport. response 변환과 JSON writer는 2필드 포트로 주입한다.

### `ciel_runtime_support/protocols/ollama_response.py`

Ollama `/api/chat` 및 OpenAI-compatible chat 응답을 Anthropic Messages content로 투영하는 Provider-specific Protocol Service. Text decoding, tool normalization, reasoning projection, recovery policy, output encoding을 각각 명시적 포트로 분리해 메인과 Provider-neutral codec에서 응답 변환 정책을 격리한다.

### `ciel_runtime_support/protocols/conversation_policy.py`

Attachment-only message, Plan Mode 상태, plan file write 이력, unchanged Read 결과와 tool-result history를 해석하는 순수 Protocol Policy. Transcript/guard 판정과 content codec은 6필드 Port로 주입받아 provider와 composition root에 의존하지 않는다.

### `ciel_runtime_support/protocols/conversation_turn_policy.py`

Plan Mode 진입·종료, channel wake 제거, tool-result 기반 작업 완료 판정, TaskList keepalive와 empty-end-turn 복구를 소유하는 Conversation Turn State Machine. content/tool codec과 관측 효과는 7필드 typed port로 주입되어 provider transport와 독립적으로 동작한다.

`ConversationTurnCompatibilityApi`는 기존 공개 함수를 명시적 method로 투영하는 Adapter이다. 동적 `__getattr__`나 service locator 없이 매 호출마다 composition policy를 해석해 facade의 단순 wrapper 정의를 제거한다.

### `ciel_runtime_support/protocols/anthropic_thinking_policy.py`

Anthropic thinking block과 강제 tool-choice의 provider 호환 변환을 소유하는 Protocol Policy. 요청·응답 정규화는 provider capability port를 통해 결정하고, client에 노출하지 않은 thinking passback은 용량 제한 Repository에 보관·복원한다. 메인 facade의 전역 캐시와 동적 monkeypatch 호환성은 composition wrapper가 유지한다.

### `ciel_runtime_support/protocols/openai_reasoning.py`

Anthropic/OpenAI tool-choice projection, reasoning block 변환과 passback 오케스트레이션을 소유하는 Protocol Policy. reasoning 지원 여부는 provider 이름 분기 대신 등록된 `ProviderAdapter.openai_reasoning_passback_enabled` Strategy에 위임한다.

### `ciel_runtime_support/session_import.py`

Codex/Claude transcript 탐색·읽기 Repository와 cross-runtime import Application Service, Anthropic/OpenAI local response를 생성하는 HTTP Controller를 소유한다. facade는 경로·response·event port만 조립한다.

### `ciel_runtime_support/advisor_policy.py`

Advisor tool/gate 판정과 local `/advisor` short-circuit Controller를 소유한다. native advisor를 사용하는지는 provider 이름 분기 대신 `ProviderAdapter.intercepts_advisor_shortcut` Strategy가 결정한다.

### `ciel_runtime_support/router_http.py`

HTTP parsing과 GET/POST/HEAD/DELETE endpoint dispatch를 담당하는 Router Adapter. Core, GET endpoints, POST endpoints, Presentation, Errors 포트를 통해 Runtime/Channel/Protocol 서비스에 위임한다. Codex native backend proxy는 `CodexBackendHttpAdapter`, hop-by-hop 제거·content negotiation·native authorization 강제는 `CodexRoutedHeaderPolicy`, `/ca/events` 조회·SSE long-poll projection은 `EventHttpAdapter`가 각각 소유한다.

### `ciel_runtime_support/request_body_policy.py`

모델·웹훅·채팅 파일·음성·일반 제어 경로별 wire body 안전 상한과 환경변수 clamp를 소유하는 순수 Policy. 모델 context 의미나 임의 축약은 다루지 않으며, 요청별 `Content-Length` 5배를 예약하는 thread-safe byte-weighted in-flight admission으로 `ThreadingHTTPServer`의 동시 대형 요청 메모리를 제한한다. MCP inline `send_file`은 parsed JSON-RPC shape를 확인한 뒤에만 파일 상한을 쓴다.

### `ciel_runtime_support/request_limits_config.py`

작업 폴더별 모델 요청·채팅 첨부·ASR/TTS·in-flight 전송/저장 안전 상한, 환경변수 우선순위, hard cap, Base64 wire 팽창 계산과 시작 메뉴 저장을 소유한다. 기본값은 provider 의미를 추정하지 않도록 각 설정 가능 hard cap과 같으며, 명시적으로 저장한 workspace 값은 유지한다.

### `ciel_runtime_support/tts_reference_audio_repository.py`

TTS reference data URL을 한 번 디코딩해 private binary sidecar로 원자 저장하고 opaque marker로 조회·삭제하는 Repository. marker 경로 검증, POSIX private mode, 크기 선검증과 forwarding 시 data URL materialization을 소유하며, 변환 후 JSON 증가분은 Router request-body Policy의 shared admission 안에서만 할당한다.

### `ciel_runtime_support/http_response.py`

JSON·empty·accepted HTTP response 작성, client disconnect 분류와 pending channel delivery 성공/실패 guard를 소유하는 Transport Adapter. Router application service는 handler의 임시 attribute와 socket errno를 직접 다루지 않는다.

### `ciel_runtime_support/tui_observation.py`

Router를 통과하는 Claude Messages/OpenAI Responses 응답을 소비하지 않고 관찰해 사용자 입력, visible assistant text, tool lifecycle, turn 상태로 정규화한다. bounded in-memory cursor store와 `/ca/tui/status`, `/ca/tui/recent`, `/ca/tui/stream`, `/ca/tui` HTTP/SSE projection을 소유하며 hidden thinking과 tool 인자·결과 원문은 의도적으로 제외한다. CLI 프로세스가 루프백 `POST /ca/tui/agent-turn`으로 보고한 에이전트 턴 종료를 turn id당 한 번 `agent.turn_ended`로 발행한다.

### `ciel_runtime_support/chat_http_controller.py`

Web Chat/Channel bridge의 health, message history·long-poll·SSE, file download/upload, notify와 transport connect/disconnect endpoint를 소유하는 HTTP Controller. read/write port를 분리해 HTTP 표현과 channel Repository·Lifecycle 구현을 격리한다.

### `ciel_runtime_support/channel_mcp_http_controller.py`

내장 Channel MCP의 session Repository, SSE read-loop와 JSON-RPC POST endpoint를 소유하는 HTTP Controller. session state, stream effects, RPC effects를 분리해 HTTP transport가 전역 dict/lock을 직접 조작하지 않게 한다.

### `ciel_runtime_support/channel_mcp_transport.py`

외부 Channel MCP의 legacy SSE·Streamable HTTP initialize, RPC request, response correlation과 notification dispatch를 조정하는 Transport Application Service. connection state/lock, HTTP codec와 side effects를 각각 9필드 이하 typed port로 분리한다.

### `ciel_runtime_support/channel_notification_projection.py`

Native channel metadata 정규화, MCP notification envelope·capability, control/noise/superseded message filtering과 cursor 이후 notification projection을 소유하는 순수 Protocol Projection. provenance와 wake-noise 정책은 6필드 port로 주입한다.

### `ciel_runtime_support/plan_artifact_controller.py`

공유 plan artifact의 목록·조회·저장·latest projection과 channel announce를 소유하는 HTTP Controller/Repository Adapter. 경로 정규화와 HTTP 표현을 plan 생성 호출부에서 분리한다.

### `ciel_runtime_support/anthropic_tool_turns.py`

잘린 대화 기록의 짝 없는 Anthropic `tool_use`/`tool_result`를 안전한 text block으로 내리는 Protocol Normalization Service. 적용 여부는 provider 이름 비교가 아니라 adapter의 `ProviderRequestPolicy.normalize_historical_tool_turns`로 결정한다.

### `ciel_runtime_support/advisor_policy.py`

Advisor tool schema, message/system projection, review focus·trigger·gate와 server-side advisor tool 제거를 담당하는 Application Policy. 텍스트와 의사결정 포트를 각각 6필드 이하로 나누며, server tool 지원 여부는 `ProviderAdapter.supports_server_advisor_tool` capability로 받아 provider 이름을 비교하지 않는다.

### `ciel_runtime_support/channel_injection.py`

대화형 CLI 메시지 주입 계층:
- `InputTransport` 포트
- `CallableInputTransport` 레거시 입력 어댑터
- `RuntimeInjectionPolicy` 런타임별 제출 전략
- `PromptInjection` 명령 객체
- `ChannelPromptInjector` 주입 오케스트레이터

SSE/MCP 수집 및 cursor 상태와 분리되어 있으며 Windows Console과 PTY가 같은 제출 계약을 사용한다.

→ [[Architecture]]

### `ciel_runtime_support/channel_event_projection.py`

SSE/MCP envelope에서 사용자 메시지와 metadata를 추출하고, 제어 이벤트를 제외하며, 민감 키를 redaction한 chat payload로 투영하는 순수 Channel Presentation Service. Transport, 저장소, 전역 상태에 의존하지 않아 SSE와 MCP notification 경로가 같은 해석 규칙을 공유한다.

### `ciel_runtime_support/channel_session_repository.py`

Streamable HTTP session record의 조회, URL/session 중복 교체, 최대 보관 수 제한과 삭제를 소유하는 파일 기반 Repository. 경로·프로토콜 기본값·시간·프로세스·권한 효과를 주입하며 손상된 JSON과 chmod 실패를 경고로 노출한다.

### `ciel_runtime_support/channel_session_lifecycle.py`

MCP Streamable HTTP session의 DELETE 요청, 이미 사라진 session의 멱등 처리와 stale session 정리를 담당하는 Channel Lifecycle Service. HTTP codec, Repository, transport, 로그 효과를 typed port로 받아 session 기록과 네트워크 정책을 분리한다.

### `ciel_runtime_support/channel_compact_poll.py`

대기 중인 `/compact` 요청의 polling cadence, in-flight 차단, defer 로그 간격과 injection 옵션을 관리하는 Channel Application Service. Windows Console과 POSIX PTY 루프가 동일 상태 전이를 사용한다.

### `ciel_runtime_support/channel_compact_injection.py`

대기 중인 channel compact request의 active tool/turn defer, `/compact` 명령 정규화, terminal 주입과 요청 소비를 소유하는 Application Service. Request repository와 terminal runtime을 각각 최대 5필드 typed port로 주입해 polling·terminal adapter와 저장소 정책을 분리한다.

### `ciel_runtime_support/channel_backlog.py`

Transient chat tail을 기준으로 LLM/MCP cursor, clear floor, recovery cache와 활성 MCP session을 일관되게 fast-forward하는 Channel Application Service. cursor와 runtime 상태는 각각 최대 10필드의 typed port로 분리하며 status projection과 clear transaction이 같은 경계를 공유한다.

### `ciel_runtime_support/channel_cursor_recovery.py`

Claude/Codex transcript의 queued-only wake를 찾아 LLM delivery cursor를 안전하게 되돌리는 Channel Recovery Service. transcript marker 기반 TTL cache, 최대 read 범위, clear-floor clamp 및 관측 로그를 typed policy/ports로 분리한다. 커서 이하의 queued id 상태는 `wake_states` port로 한 번에 읽는다(id마다 transcript 전체를 다시 읽으면 PTY relay 루프가 멈춘다: sarah-ai 2026-09-28, 283 ids에 24초).

### `ciel_runtime_support/channel_panel.py`

채널 probe cache와 현재 설정을 사전 실행 메뉴의 행/값 projection으로 변환하는 Channel UI policy. 공식 플러그인, probe 분류, delivery mode는 6필드 `ChannelPanelPolicy`로 주입한다.

### `ciel_runtime_support/channel_pending_injection.py`

대기 중인 channel 메시지의 필터링, 중복 제거, wake claim, prompt 생성 및 터미널 주입을 조정하는 Channel Application Service. 상태 판정, prompt 전략, wake 저장소, I/O를 각각 10필드 이하 포트로 분리한다.

### `ciel_runtime_support/runtime_input_status.py`

private Runtime Input의 `queued -> submitted -> replied|failed` 전이를 JSONL로 보존하고 요청별 조회 및 `runtime_input.status` 실시간 이벤트를 제공하는 lifecycle repository다. terminal 상태에서 이전 상태로 되돌아가는 전이는 거부한다.

### `ciel_runtime_support/channel_tool_context.py`

외부 채널에서 시작된 tool-use의 원문 context를 bounded, thread-safe 저장소에 보관하고 대응하는 tool-result 후속 요청에 한 번만 주입하는 Channel Application Service. 저장소가 lock·eviction·consume-on-read를 소유하며 메시지 projection과 시간·텍스트·로그 효과는 typed ports로 분리한다.

### `ciel_runtime_support/channel_pending_poll.py`

채널 메시지 파일 marker, active-turn defer, delivery cursor와 in-flight 시작을 조정하는 polling 상태 머신. Windows Console과 POSIX PTY는 플랫폼별 active predicate와 로그 policy만 제공하고 동일 injection workflow를 사용한다.

### `ciel_runtime_support/channel_terminal_proxy.py`

POSIX PTY와 Windows ConPTY/Console transport의 생성, 터미널 크기 동기화, 표준 입출력 전달, channel/compact polling과 자식 프로세스 정리를 조정하는 Channel Infrastructure Adapter. Windows setup 또는 loop가 실패해도 자식 종료, terminal mode 복원, PID record 해제와 ConPTY close를 독립적인 best-effort 단계로 수행한다. Process, Terminal I/O, Policy, Polling 포트를 각각 10필드 이하로 주입하며 메인 composition root는 플랫폼 선택과 실제 콜백 조립만 담당한다. Windows proxy loop의 예외는 단계·errno·traceback 위치를 본문 없이 기록하고 dispatch 계층으로 전파한다.

### `ciel_runtime_support/pty_master_writer.py`

POSIX PTY master의 입력 쪽 Infrastructure Adapter. master를 non-blocking으로 두고, 자식 입력 큐가 가득 차 쓰기가 막히면 자식 출력을 읽어 전달하면서 기다린다. 사용자 키 입력·채널 프롬프트·compaction·synthetic Enter가 모두 이 `write`를 거치므로, 입력 쓰기와 자식의 출력 쓰기가 서로를 기다리는 교착(2026-09-27 robert-ai)이 생기지 않는다. 5초 넘게 막히면 입력 본문 없이 대기 바이트 수만 로그로 남긴다.

### `ciel_runtime_support/terminal_modal_guard.py`

POSIX PTY 중계에서 자식 CLI의 화면 출력(ANSI·공백 제거)을 보고 시작·확인 대화상자가 떠 있는지 판단한다. 마지막 대화상자 표식(Claude `Quick safety check`, `Enter to confirm`, Codex `Do you trust the contents of this directory?` 등)이 입력 화면 표식(`for shortcuts`, `to interrupt`)보다 나중이면 채널·compaction 입력을 보류한다. Claude Code 신뢰 대화상자의 기본값이 `No, exit`라서 주입된 Enter가 CLI를 종료시키던 문제(sarah-ai 2026-09-27)를 막는다.

### `ciel_runtime_support/channel_terminal_dispatch.py`

Windows Console/POSIX PTY/direct subprocess 선택과 tracked child-process record 수명주기를 소유하는 Application Service. 플랫폼·TTY 설정, proxy adapter, direct process 효과를 각각 최대 5필드 typed port로 분리하며 Windows Adapter 실패 시 명시적으로 direct 실행으로 복구한다. `ChannelDirectDeliveryServices`로 같은 policy/polling 포트를 받아 direct child 수명 동안 socket-only pending poll과 inflight 확인을 유지한다. 프록시에서 넘긴 inflight 상태를 재사용하며 socket 미준비 시 TTY 입력으로 대체하거나 queued 커서를 넘기지 않는다. unattended startup 자동화가 화면을 확인하지 못하는 direct 경로에서는 자동 입력을 계속 보류한다.

### `ciel_runtime_support/terminal_platform_io.py`

터미널 크기 fallback, POSIX PTY winsize ioctl, mouse/input-mode reset 시퀀스와 OS별 clipboard command 실행을 소유하는 Infrastructure Adapter. input reset 활성화·주기 clamp는 platform, environment, boolean codec, default stream만 받는 4필드 불변 Policy로 분리한다.

### `ciel_runtime_support/windows_console_mode.py`

Windows `GetConsoleMode`/`SetConsoleMode`, console 지원 판정과 mouse-input bit 비활성화·복원 수명주기를 소유하는 Infrastructure Adapter. VT reset은 같은 output handle에서 processed/VT output 활성화가 성공한 경우에만 `WriteConsoleW`로 기록하고 원래 mode를 복원하므로 legacy console에 escape text를 노출하지 않는다. handle·boolean codec·environment는 3필드 port로 주입하고 Guard는 현재 mode callback을 명시적으로 받아 파사드나 전역 상태를 역참조하지 않는다.

### `ciel_runtime_support/windows_conpty.py`

Windows Pseudo Console 생성, UTF-8 input/output pipe, 부모 console mode와 크기, child process handle 수명주기를 소유하는 Infrastructure Adapter. 부모 VT output 활성화가 성공한 경우에만 pump 시작 전과 close 시 DEC mouse/focus/bracketed-paste mode를 reset하며, reset·mode 복원과 mirror output을 같은 lock 경계에서 직렬화해 늦은 child output이 정리된 mode를 다시 활성화하지 못하게 한다.

### `ciel_runtime_support/channel_transcript.py`

Claude/Codex JSONL transcript의 사용자 텍스트, assistant turn, tool call/result 및 활성 turn 상태를 해석하는 순수 Channel 도메인 서비스. `ChannelWakeStateReader`는 최신 transcript repository와 파서를 조합해 message별 wake 상태와 queued staleness를 판정하며 facade 전역에 의존하지 않는다. `wake_states_from_text`는 여러 id의 wake 상태를 record 한 번 순회로 구하며, 결과는 id별 `wake_state_from_text`와 같다(claim된 prompt가 있는 id는 id별 판정을 그대로 쓴다).

### `ciel_runtime_support/channel_transcript_repository.py`

Claude/Codex transcript scope, TTL cache, runtime별 검색 root, 최신 JSONL 선택과 bounded tail 읽기를 소유하는 Repository. home·clock·호환 cache/scope 상태를 명시적으로 주입받아 composition root의 filesystem 탐색을 제거한다.

### `ciel_runtime_support/channel_message_policy.py`

MCP/SSE/Web Chat 메시지의 출처와 고유 참조, 이벤트 순서, coalescing identity를 해석하고 같은 스트림에서 superseded된 알림을 판정하는 순수 Channel 정책. 전송·저장 효과와 독립적이며 Provider나 composition root를 참조하지 않는다.

### `ciel_runtime_support/channel_message_prompt.py`

Channel 메시지의 노이즈·scope 필터링, 안전한 metadata 축약, 일반/Web Chat/LLM prompt 표현을 소유하는 순수 projection 정책. MCP/SSE envelope 표시는 원문 JSON을 보존하면서 민감 metadata를 prompt header에서 제외한다.

### `ciel_runtime_support/channel_event_identity.py`

MCP/SSE notification envelope에서 transport와 무관한 event identity를 만들고 stable/fallback chat dedupe key를 계산하는 순수 정책. 저장소의 최근 행 검색과 TTL 판단은 composition 계층에 남기고 identity 의미만 캡슐화한다.

### `ciel_runtime_support/channel_message_dedupe.py`

stable/fallback event identity, 최근 저장 행, launch replay guard와 TTL을 조정해 중복 Channel 메시지를 선택하는 Application Service. identity 계산과 저장소 조회를 6필드 typed port로 결합하며 facade의 dedupe 분기를 제거한다.

### `ciel_runtime_support/channel_message_repository.py`

Channel JSONL 메시지의 append transaction·크기 기반 회전·ID 재동기화, ID/cutoff 스캔, channel·recipient 가시성 필터, 앞뒤 방향 조회와 dedupe용 최근 행 조회를 소유하는 Repository. Windows `msvcrt`와 POSIX `flock` 기반 advisory lock도 이 인프라 경계가 캡슐화한다. condition/file-lock/dedupe/recipient 정책은 4필드 append port로 주입하며 손상된 개별 행은 격리하고 파일 I/O 실패는 경고로 노출한다.

### `ciel_runtime_support/channel_launch_guard_repository.py`

Channel 시작 직후 replay dedupe guard의 만료 판정과 원자 저장을 소유하는 Repository. 파일 부재·만료는 정상적인 empty 상태로 처리하고, 손상·권한·I/O 실패는 명시적인 경고로 관측 가능하게 남긴다.

### `ciel_runtime_support/channel_launch_policy.py`

Claude channel argument 생성, native/LLM/stdin bridge 선택, 외부 server 판정과 Claude channel auth probe를 소유하는 Launch Policy. passthrough, spec, delivery-mode, process 실행은 네 개의 명시적 Protocol port로 분리한다.

### `ciel_runtime_support/channel_runtime_environment.py`

Channel probe, replay, pending scan, wake claim/inflight 및 Codex/Windows submit timing 환경변수의 기본값·파싱·상하한 clamp를 소유하는 순수 Environment Policy.

### `ciel_runtime_support/channel_cursor_repository.py`

MCP delivery, LLM delivery, backlog clear-floor cursor의 공통 JSON 읽기와 원자 교체를 소유하는 Repository. 부재는 초기화 신호로 반환하고 손상·권한·write 실패는 경로가 포함된 경고로 노출한다. `ChannelCursorStatePolicy`는 durable cursor와 process cache의 monotonic 병합, 최초 scan/persist 여부와 newer-only commit 판정을 소유한다.

### `ciel_runtime_support/channel_wake_claim_repository.py`

터미널 wake prompt의 메시지 ID/문자열 참조 판정과 교차 프로세스 claim의 TTL·원자 저장을 소유하는 Repository. 파일 lock, clock, TTL policy, logger를 주입받고 메인의 in-memory fast path와 독립적으로 동작한다.

### `ciel_runtime_support/channel_wake_delivery_repository.py`

터미널 wake delivery의 in-memory delivered set과 prompt map을 하나의 thread-safe Repository로 관리한다. 중복 delivery 방지, prompt 기록, stale release, inflight 완료, rollback, bounded pruning과 cursor commit 효과의 순서를 캡슐화하며 facade의 기존 전역 컬렉션은 호환 관찰용 alias로만 유지한다.

### `ciel_runtime_support/channel_terminal_input.py`

플랫폼·환경별 Enter sequence 선택, 실제 사용자 입력에서 submit key 관찰, synthetic CR 정규화, wake byte 조립과 bounded delay를 소유하는 Terminal Input 정책. `TmuxPaneSnapshot`은 submit 확인용 pane capture와 오류 진단을 캡슐화한다. SGR/X10/숫자형 terminal mouse report의 TUI prompt 유입 차단과 Windows `CONIN$` fallback도 이 모듈이 소유한다.

### `ciel_runtime_support/tool_guard_hooks.py`

Claude 설정의 tool guard hook을 읽고, 레거시 hook 제거와 중복 정규화 후 원자적으로 저장하는 Security/Configuration Service. matcher 유무별 지원 event 집합과 기본 `ToolGuardHookPolicy`도 이 경계가 소유한다. 구버전 npm 설치 경로의 symlink/wrapper 호환 shim도 typed installer가 소유하며, 이벤트 정책과 파일 시스템 효과를 분리하고 권한 제한 실패를 경고로 남긴다.

### `ciel_runtime_support/tool_exposure_policy.py`

Provider adapter의 blocked tool 선언과 workflow/plan 상태를 결합해 upstream `tools` 및 강제 `tool_choice`를 불변 투영하는 Policy. 정책 입력과 로그는 4필드 typed port로 주입하며 facade는 Router 호환 delegate만 제공한다.

### `ciel_runtime_support/tool_side_effect_dedupe.py`

외부 메시지 전송 같은 side-effect tool call의 canonical input hash와 bounded TTL 중복 억제를 담당하는 Tool Policy. 최근 호출 상태와 lock은 repository가 소유하고 audit/log/clock 효과를 typed ports로 분리한다.

### `ciel_runtime_support/synthetic_tool_policy.py`

Clarification 응답 뒤의 synthetic TaskList 추가와 강제 EnterPlanMode 요청의 로컬 tool response 생성을 담당한다. TaskList Policy와 PlanMode Controller는 각각 7필드 이하 포트를 사용하며 provider/thinking/plan 상태 판정과 HTTP 출력 효과를 분리한다.

### `ciel_runtime_support/settings_repository.py`

Claude settings 호환 이름을 `SecureJsonRepository`에 연결하는 얇은 Configuration compatibility module. 기존 settings 호출자의 타입 이름을 보존하면서 저장 효과 구현은 일반 secure JSON 경계에 위임한다.

### `ciel_runtime_support/secure_json_repository.py`

Settings, MCP config, probe cache, compact request 같은 JSON artifact를 동일 디렉터리 임시 파일로 원자 저장하는 Configuration Repository. chmod, process id, clock, logger를 주입하며 읽기 손상과 private-permission 실패를 일관된 진단 이벤트로 만든다.

### `ciel_runtime_support/statusline_settings.py`

Statusline script 설치와 Claude `statusLine` 설정 mutation을 담당하는 Configuration Service. JSON persistence는 `JsonSettingsRepository`에 위임하고 script 실행 권한과 사용자 경고만 별도 효과로 관리한다.

### `ciel_runtime_support/request_trace.py`

Anthropic message/tool block 요약과 request/response JSONL trace 저장·회전을 담당하는 Observability Adapter. `ResponseTraceController`가 token usage sink·event bus·response trace를 하나의 관측 흐름으로 조정하고, `RouterMessagePreviewPolicy`가 opt-in 사용자 메시지 preview의 제한·redaction·정규화를 담당한다. trace 활성화·경로·용량 정책과 content projection을 작은 포트로 분리하고 저장 실패를 진단 로그로 노출한다.

### `ciel_runtime_support/request_shortcuts.py`

대화 메시지에 포함된 local router marker, live option/API-key 값, channel bridge 명령과 ImportSession 인자를 해석하는 Application Policy. 런타임별 message decoding은 `ShortcutTextServices` Port로 주입받는다.

### `ciel_runtime_support/prompt_injection.py`

Protocol Strategy Registry. Anthropic/OpenAI Chat/OpenAI Responses/Ollama/Google 요청의 system context 배치 차이를 캡슐화하고 입력 객체와 Anthropic cache-control identity block을 보존한다.

### `ciel_runtime_support/provider_descriptor.py`

Provider 이름, 표시명, alias와 concrete Adapter factory를 정의하는 data-driven discovery Registry. 동작 정책은 descriptor가 아니라 concrete Provider Adapter가 소유한다.

### `ciel_runtime_support/credentials.py`

API-key 파싱·중복 제거·ProviderConfig 투영, secret masking/fingerprint/redaction과 inbound OAuth header pass-through를 담당하는 Credential Application Service. `CredentialChain`은 인증 소스 우선순위를, source 구현은 allowlist와 header 투영을 소유하며 facade에는 호환 위임 함수만 남는다.

### `ciel_runtime_support/credential_management.py`

단일·다중 API key 저장과 삭제를 transaction으로 조정하는 Credential Management Service. 외부 credential 저장소, config 저장, model-cache 무효화, 다른 provider key 보존과 rotation cursor reset을 typed ports/repository로 분리한다. `EnvCredentialRepository`는 NVIDIA 같은 외부 dotenv credential의 기본값 보존·보안 권한·단일 key 삭제를 캡슐화하며, runtime-owned dotenv 파싱 규칙도 이 인프라 경계에 둔다.

### `ciel_runtime_support/credential_cli.py`

API key 상태·단일/다중 입력·삭제 명령과 non-TTY secret 입력 차단을 담당하는 Credential CLI Controller. credential application service와 terminal I/O를 typed ports로 분리한다.

### `ciel_runtime_support/routing_fallback.py`

실패 원인별 provider/model 후보를 중복 없이 계산하는 순수 Fallback Policy. 네트워크 호출과 retry state를 포함하지 않아 기존 upstream retry 및 key cooldown 계층과 독립적이다.

### `ciel_runtime_support/usage_events.py`

Provider 중립 `UsageEvent`, sink Port, bounded JSONL Adapter와 집계 함수를 제공한다. token 수 외의 prompt·credential 내용은 저장하지 않는다.

### `ciel_runtime_support/ui_text.py`

다국어 prelaunch label과 provider guidance 데이터. composition root와 UI controller에서 정적 번역 데이터를 분리한다.

### `ciel_runtime_support/architecture_budget.py`

모든 프로덕션 Python 파일의 최종 4,999줄 상한과 `ciel_runtime.py` 마이그레이션 ratchet을 검사한다. ratchet은 감소만 허용하며 최종적으로 두 예산을 일치시킨다.

### `ciel_runtime_support/launch_state.py`

작업 디렉터리별 최근 runtime/provider/model을 저장하는 Repository와 native/routed 전환 시 session fork 여부를 계산하는 순수 Policy. 파일 저장 효과와 전환 판단을 분리한다.

### `ciel_runtime_support/launch_diagnostics.py`

Claude·Codex·Codex app-server·AGY 실행 명령과 환경을 비밀값 마스킹 후 기록하는 Observability Adapter. app-server listen target과 provider override도 동일한 redaction 정책으로 투영한다. Claude stderr의 크기 제한 회전, console/file tee, subprocess fallback을 캡슐화하여 launch application service에서 파일·파이프·스레드 세부 구현을 제거한다.

### `ciel_runtime_support/llm_presentation_data.py`

LLM preset, timeout profile, model family, live option 설명을 보관하는 불변 Presentation Catalog. 설정 mutation과 UI controller에서 대규모 정적 데이터를 분리한다.

### `ciel_runtime_support/statusline_script.py`

설치되는 독립 statusline 프로그램의 배포 자산. 설치·설정 mutation은 `statusline_settings.py`가 계속 담당한다.

### `ciel_runtime_support/slash_command_assets.py`

설치되는 Claude slash-command 문서, version command, 현재·legacy request marker와 owned-file 판정 marker의 정적 배포 자산. facade는 호환 이름을 직접 re-export하며 command 설치 정책과 파일 효과는 composition 및 configuration service에 남긴다.

### `ciel_runtime_support/command_asset_installer.py`

Claude command와 Codex prompt의 소유권 표식, 사용자 파일 보존, stale asset 정리, 권한 설정을 소유하는 Infrastructure Adapter. `CommandAsset` 값 객체가 내용과 ownership marker를 함께 전달해 filename 조건 분기를 제거한다.

### `ciel_runtime_support/process_control.py`

Windows tasklist/CIM/taskkill과 POSIX signal/ps 기반 PID 생존 확인·프로세스 검색·종료를 캡슐화하는 Runtime Infrastructure Adapter. Query, Inspection, Signal 포트를 분리하며 명령행·환경·cwd 조회, descendant tree와 ciel-runtime wrapper parent 탐색, Windows netstat와 Linux procfs/lsof/ss 기반 port listener 탐색을 제공한다. `ProcessTreeController.terminate_port`는 protected PID 제외, listener별 종료와 집계 출력을 하나의 OS-neutral workflow로 조정하며 TERM/KILL 및 taskkill 실패를 구조화된 경고로 노출한다.

### `ciel_runtime_support/executable_discovery.py`

플랫폼별 실행 파일 확장자·추가 설치 경로, PATH 탐색, subprocess command 해석, uvx fallback과 tool-guard 위치 탐색을 소유하는 Runtime Infrastructure Resolver. launch와 MCP 설정 코드에서 Windows/POSIX 경로 분기를 제거한다.

### `ciel_runtime_support/cli_parser.py`

`ciel-runtimectl`의 argparse 문법과 명령-handler 연결을 소유하는 CLI Adapter. Launch, Runtime, Settings, Provider, Models 명령군을 각각 10필드 이하 typed port로 나누고 메인 composition root는 실제 handler만 조립한다.

### `ciel_runtime_support/channel_probe_report.py`

channel capability probe 결과를 capable/non-capable/inconclusive/skipped 행과 진단 hint로 투영하는 Presentation Service. probe 실행과 CLI 명령 해석에서 결과 formatting을 분리한다.

### `ciel_runtime_support/channel_connection_registry.py`

SSE/Streamable HTTP channel connection 상태, 공개 status projection, MCP session-loss 전이와 JSON-RPC 응답 대기를 소유하는 thread-safe Repository. 공유 dict/lock/condition 접근을 transport worker에서 분리한다.

### `ciel_runtime_support/channel_connection_lifecycle.py`

SSE/Streamable HTTP 연결 설정의 정규화, connection state 생성·교체, stale session 정리, worker 선택·기동과 stop 전이를 소유하는 Application Lifecycle Service. Factory와 thread-safe Store를 분리하고 메인에는 composition wrapper만 둔다.

### `ciel_runtime_support/channel_connection_worker.py`

일반 SSE와 MCP Streamable HTTP의 연결·재연결·session-loss·legacy fallback 상태 머신을 소유하는 Infrastructure Adapter. thread-safe state store와 typed effect/policy 포트로 protocol orchestration을 분리하며, 메인 모듈은 런타임 의존성을 조립하는 호환 wrapper만 유지한다.

### `ciel_runtime_support/channel_inflight.py`

터미널에 주입된 channel 메시지의 확인, 재조회, stale 복구 및 대기 전이를 담당하는 상태 머신. Windows Console과 POSIX PTY 프록시는 동일한 순수 전이 정책을 사용하고 cursor·wake 저장소·로그는 effect 포트로 주입한다.

### `ciel_runtime_support/channel_llm_context.py`

대기 channel 메시지를 LLM request context에 결합하는 Application Service. delivery/skip 정책, cursor·message Repository, wake/prompt Projection을 분리하며 upstream 전달 전 `ciel_runtime_` private metadata를 copy-on-write 방식으로 제거한다. 메인 composition root는 global cursor와 파일 저장 adapter만 조립한다.

### `ciel_runtime_support/channel_mcp_tools.py`

내장 Channel MCP 도구의 schema catalog와 호출 dispatcher를 소유하는 Application Service. compact 요청, 채팅·파일 저장, LLM 옵션 변경은 6필드 `ChannelMcpToolServices` 포트로 주입되어 MCP protocol projection과 인프라 구현을 분리한다.

### `ciel_runtime_support/sse_stream.py`

SSE byte stream을 event frame으로 변환하는 Transport Codec. 일반 SSE와 MCP Streamable HTTP worker가 동일 parser를 사용하며, 종료 판정·event dispatch·잘못된 retry 관측을 `SseStreamServices`로 주입한다. `SseRetryState`는 예외 종료 후에도 서버의 retry 지시가 reconnect 정책에 전달되도록 보존한다.

### `ciel_runtime_support/windows_console_input.py`

Windows Console `INPUT_RECORD` 생성, UTF-16 surrogate 변환, 입력 queue 소비 확인을 담당하는 플랫폼 Adapter. Channel wake 오케스트레이션과 Win32 입력 세부 구현을 분리한다.

### `ciel_runtime_support/config_repository.py`

기본 config schema 생성, JSON-compatible deep merge, legacy key/model 정규화, 원자적 저장과 mtime cache를 소유하는 Configuration Repository. `ConfigRepositoryProvider`가 경로 변경을 감지해 repository instance lifecycle을 관리하므로 facade에는 mutable repository cache가 남지 않는다.

### `ciel_runtime_support/config_value_codec.py`

환경 변수, CLI, 저장된 설정에서 사용하는 scalar 값의 변환과 유효성 검증을 소유하는 순수 Codec. 숫자의 양수·유한성 규칙과 boolean/JSON 파싱 규칙을 composition root와 상태 저장소에서 분리한다.

### `ciel_runtime_support/llm_presets.py`

모델 용량과 공급자 특성을 반영해 LLM 프리셋을 적용하는 애플리케이션 서비스. `PresetIdentityPolicy`가 preset ID·label·slash-command·context alias 정규화와 해석을 소유한다.

### `ciel_runtime_support/llm_option_config.py`

LLM 옵션의 입력 검증, Provider 설정 변경, 컨텍스트·출력 보정 및 설정 저장을 조정하는 Configuration Application Service. `AutoLlmOptionsService`는 모델 변경, spec 갱신, context 동기화, preset 선택과 저장/cache 무효화를 하나의 transaction으로 조정한다. Repository, Model Policy, Preset Policy 포트를 분리해 의존성과 provider 규칙을 명시한다.

### `ciel_runtime_support/llm_config_http.py`

`/ca/config/llm`의 현재 설정 payload projection, GET/POST workflow, action dispatch와 HTTP 오류 변환을 소유하는 Controller. identity, panel projection, mutation 전략과 HTTP I/O를 각각 7필드 이하 typed port로 분리하며 provider별 세부 mutation은 기존 application service에 위임한다.

### `ciel_runtime_support/runtime_activity_repository.py`

Router activity, context compact, context usage snapshot의 event projection과 임시파일 기반 원자 저장을 통합하는 Repository. 경로·clock·event 효과는 각각 3필드 이하 typed port로 분리하며 저장 실패를 묵살하지 않고 구조화 경고로 노출한다.

### `ciel_runtime_support/runtime_command_factory.py`

Provider/Runtime 설정을 정규화된 `ProviderConfig`, `RuntimeConfig`, `LaunchSpec`으로 만들고 등록된 Runtime Adapter를 통해 최종 argv/env를 생성하는 Factory. API-key parser와 Adapter Registry 생성 함수만 2필드 port로 주입한다.

### `ciel_runtime_support/cli_dispatch.py`

명시적 `CliServices` dependency object를 사용하는 CLI Application Service와 command dispatcher.

### `ciel_runtime_support/cli_usage.py`

제어 명령, headless 설정 flag, 지원 provider를 설명하는 CLI usage presentation. entrypoint와 dispatcher에서 정적 사용자 문구를 분리한다.

### `ciel_runtime_support/headless_config.py`

`CIEL_RUNTIME_*` 환경 설정을 command 호출 계획으로 변환·적용하는 Configuration Application Service. `--ca-env-file` 인수 제거·경로 검증·dotenv 적용도 단일 effect port의 Loader가 소유한다. 일반 설정 명령, channel 명령, 환경 조회를 10필드 이하 포트로 분리하며 API key 우선순위와 provider option mapping을 한곳에서 관리한다.

### `ciel_runtime_support/compatibility_test.py`

Provider text/tool_use/tool_result 호환성 진단을 실행하는 CLI Application Service. Configuration, mode, request, protocol, output 포트를 분리하며 각 포트는 최대 10개 의존성만 갖는다.

### `ciel_runtime_support/compatibility_protocol.py`

Compatibility 검사의 tool schema, text/tool/tool-result 요청 payload, Anthropic content block 검증, usage 요약, HTTP Retry-After 오류 projection을 담당하는 Protocol Codec. 모델별 token limit과 공통 header/time parser만 4필드 포트로 주입받는다. `CompatibilityProtocolApi`는 late-bound codec factory를 사용하는 명시적 Adapter로 기존 공개 함수를 투영하며, 동적 attribute forwarding 없이 facade wrapper를 제거한다.

### `ciel_runtime_support/compatibility_probe.py`

Provider API-key probe 요청 조립과 다중 key 순회·오류 변환을 소유하는 Application Service. Provider Adapter의 `probe_strategy`, `model_alias_strategy` 선언으로 Ollama, OpenCode, NCP 및 Anthropic fallback을 선택하며 projection·routing·fallback 포트를 각각 10필드 이하로 분리한다.

### `ciel_runtime_support/compatibility_runtime.py`

Compatibility 결과의 runtime metadata·context/output 경고를 투영하고 provider/model별 결과 cache를 기록하는 Projection Service와 Repository. `ClaudeCliCapabilityProbe`는 `--help` 결과에서 permission-mode 지원을 탐지하고 executable별 결과를 캐시한다. Provider compatibility policy, runtime 조회, 저장·clock을 각각 작은 typed port로 분리한다.

### `ciel_runtime_support/claude_environment.py`

Claude Code 모델 별칭·컨텍스트 한도·환경 변수·런타임 settings를 구성하는 Policy/Projection 계층. native와 routed 환경 계약, 모델 family 선택, 셸 출력 형식을 composition root와 분리하며 각 의존성 그룹을 최대 10필드의 typed port로 제한한다. `build(config, data_path)`는 직접 게이트웨이 데이터 경로(`launch_data_path.LaunchDataPath.direct`)일 때만 `ANTHROPIC_BASE_URL`·`ANTHROPIC_AUTH_TOKEN`을 게이트웨이·라우터 키로, `CLAUDE_DIRECT_MODEL_KEYS`의 모델 값을 `resolve_requested_model`의 upstream id로 바꾼다(`ciel-runtime-*` 별칭 금지). 인자가 없으면 routed 환경은 그대로다.

### `ciel_runtime_support/provider_choice.py`

Anthropic·AGY·Codex native/routed 선택 별칭과 설정 mutation/status를 명시적 Strategy 테이블로 관리하는 Application Controller. 표준 provider 선택은 기존 provider adapter 흐름에 위임하고 설정·저장·cache 효과는 5필드 typed port로 주입한다.

### `ciel_runtime_support/chat_files.py`

Web/Channel chat attachment의 안전한 filename, text/base64 decoding, 환경 기반 크기 제한, 파일 저장과 router URL·Markdown projection을 소유하는 Repository. Clock만 2필드 port로 주입하며 facade와 HTTP handler에서 파일 효과를 제거한다.

### `ciel_runtime_support/package_lifecycle.py`

Claude Code·Codex·AGY 같은 npm 기반 runtime executable의 탐색, active prefix 설치, 최신 버전 비교와 자동 update를 재사용하는 Application Service. Ciel Runtime 자체 update는 현재 package root/prefix를 유지하고 새 package entrypoint로 재시작하는 별도 `SelfUpdateLifecycle`이 담당한다. 두 서비스 모두 최대 10필드 typed port를 사용한다.

### `ciel_runtime_support/provider_model_selection.py`

Provider 모델 alias/request 해석과 catalog projection뿐 아니라 명시적 모델·Advisor 모델 선택 시 profile·context·preset·timeout·custom model 저장을 조정하는 Application Controller를 제공한다. native Advisor 사용 여부와 Z.AI의 Haiku/Opus/Sonnet 동기화 같은 provider별 mutation은 해당 adapter 정책이 소유한다. `ProviderModelSelectionApi`는 late-bound service factory로 facade의 model-selection 공개 계약을 투영한다.

### `ciel_runtime_support/router_client_lifecycle.py`

라우터 client lease 저장소, wrapper-root 기반 기존 client tree 종료, managed-router idle watchdog, 활성 client supervisor, 실행 수명주기와 종료 진단을 담당한다. lease 삭제·파일·환경·스레드 효과를 캡슐화하고 health/start/stop 동작은 작은 typed port로 주입한다.

### `ciel_runtime_support/agy_cli.py`

AGY passthrough 인수 분석과 Claude 호환 인수 매핑.

### `ciel_runtime_support/agy_installer.py`

공식 AGY manifest의 플랫폼/아키텍처 선택, 조회·다운로드, sha512 검증, archive 설치, post-install 및 native update fallback을 소유하는 Runtime Installation Adapter. executable·version·upgrade·출력 효과는 6필드 typed port로 주입되고 facade는 호환 함수만 제공한다.

### `ciel_runtime_support/codex_cli.py`

Codex passthrough, resume 및 채널 관련 인수 정규화.

### `ciel_runtime_support/codex_app_server.py`

Codex App Server 프로세스와 JSON-RPC/WebSocket 상태 조정.

### `ciel_runtime_support/codex_app_server_resume.py`

app-server 세션(bare, `codex-remote`, 데스크톱)의 `--continue`/`--resume`/`resume [--last|<id>|--all]`을 서버 인수에서 분리하고, 현재 폴더 기준으로 열 대화를 고르는 모듈. `codex app-server`는 이 인수를 받지 않으므로 세션이 채널 클라이언트로 그 대화를 연다.

### `ciel_runtime_support/provider_adapters.py`

Provider Adapter Registry와 기존 import 경로를 위한 호환 re-export 진입점. 구체 Provider 구현은 `providers/` 하위 모듈이 소유하며, 이 모듈은 이름·표시 label·factory 및 전체 Provider 기본 설정 조립만 담당한다.

### `ciel_runtime_support/provider_model_identity.py`

Provider 이름·alias 정규화, model ID 정규화·정렬·중복 제거, Claude-facing alias 왕복 및 표시명 프로젝션을 소유하는 Domain Service. 공통 알고리즘은 Registry port에만 의존하고 Provider별 표시 규칙은 각 Adapter의 Strategy로 위임한다. `ProviderModelIdentityApi`는 기존 keyword parameter 이름까지 명시적으로 보존하면서 facade의 identity wrapper를 제거한다.

### `ciel_runtime_support/provider_contract_projection.py`

등록된 Provider Adapter와 legacy config contract를 결합해 endpoint, request/catalog/context/configuration 정책과 menu badge를 투영하는 Provider-neutral API. 네 개 typed port만 사용하며 facade와 Provider 이름 분기를 공유하지 않는다.

### `ciel_runtime_support/providers/__init__.py`

Provider 구현 패키지의 안정적인 공개 진입점. 분리된 공통 기반 클래스를 기존 import 사용자에게 re-export한다.

### `ciel_runtime_support/providers/base.py`

Bearer/API-key 인증, 무인증 및 OpenAI-compatible protocol 선택을 제공하는 공통 Provider transport 기반 클래스. 공통 persisted configuration shape와 안전한 중첩 기본값 복제를 제공하지만 구체 Provider 이름이나 Registry는 소유하지 않는다.

### `ciel_runtime_support/providers/catalog.py`

표준 OpenAI Chat/Models API를 제공하는 hosted provider의 immutable specification과
공통 Adapter factory. 이름·label·기본 URL·모델 fallback·별칭·endpoint만 데이터로
선언하고, 인증·protocol·context 동작은 `CatalogOpenAIProviderAdapter`가 공유한다.

### `ciel_runtime_support/providers/anthropic_catalog.py`

MiniMax 계열처럼 Anthropic Messages wire 계약을 제공하는 hosted provider의 별도
카탈로그. OpenAI 호환 카탈로그와 분리해 protocol 선택과 thinking 보존을 명시한다.

### `ciel_runtime_support/providers/cloud.py`

계정·deployment에 따라 endpoint가 달라지는 cloud Adapter. 현재 Azure OpenAI의 raw
`api-key`, deployment URL 및 version query 조립을 소유한다.

### `ciel_runtime_support/providers/anthropic.py`

Anthropic native/routed Adapter. Anthropic protocol, context hint, API-key 상태, built-in Advisor 안내와 native/routed UI 정책을 소유한다.

### `ciel_runtime_support/anthropic_model_policy.py`

Anthropic model family, context/output limit metadata, adaptive-thinking runtime hint, Claude Code capability inference와 registry 추천 preset을 소유하는 Provider Domain Policy. model registry와 launch 환경이 동일한 metadata 규칙을 공유하며, 주입이 필요 없는 순수 함수는 facade가 직접 compatibility export한다.

### `ciel_runtime_support/providers/constants.py`

Provider 모듈들이 공유하는 기본 endpoint와 Z.AI fallback catalog 상수. 메인 composition root나 Registry 구현에 의존하지 않는다.

### `ciel_runtime_support/providers/native.py`

Codex 및 AGY native provider-selection Adapter. native/routed 표시, API-key 상태와 Runtime 소유 모델 설정 정책을 중앙 Registry 구현에서 분리한다.

### `ciel_runtime_support/providers/ollama.py`

로컬 Ollama와 Ollama Cloud Adapter. Ollama protocol endpoint, context·option 정책, catalog fallback 및 launch model alias 전략을 소유한다.

### `ciel_runtime_support/providers/ollama_runtime.py`

Ollama `/api/show` model specification, `/api/ps` loaded runtime inspection, tag matching과 runtime context 기반 output guard를 소유하는 Provider-specific Runtime Service. HTTP·model/context codec은 9필드 typed service port로 주입된다. `OllamaRuntimeApi`는 조회·변환 공개 계약을 명시적으로 투영하고, facade에는 patch 가능한 runtime-info port를 output guard에 조립하는 함수만 남긴다.

### `ciel_runtime_support/providers/ollama_context.py`

Ollama model-context cache 일치, dynamic `num_ctx` bucket, preset cap, option/timeout projection과 context-error retry 축소를 소유하는 Provider Policy. facade는 의존성을 조립하고 기존 공개 이름만 호환 export한다.

### `ciel_runtime_support/output_budget.py`

요청·provider 출력 token 상한, context reserve와 입력 token 추정에 따른 출력 cap을 결정하는 Provider-neutral Domain Policy. `OpenAIContextBudgetPolicy` Strategy는 OpenAI-compatible provider의 명시적 context 설정, runtime model capacity, preset cap과 NVIDIA 기본값의 우선순위를 소유한다.

### `ciel_runtime_support/providers/openrouter.py`

OpenRouter 인증, OpenAI protocol capability와 hosted context 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/remote_provision.py`

세션 실행 전 HTTP manifest의 파일 배치와 PowerShell/bash/Python 단계 실행(sha256 필수, once/every_launch 상태, 단계별 로그, 실패 시 실행 차단), `remote-provision` CLI를 소유하는 모듈.

### `ciel_runtime_support/provider_model_profile.py`

Adapter의 모델 프로파일과 캐시된 카탈로그 항목 기반 프로파일을 provider 설정에 적용(값 `None`은 키 제거)하는 공통 함수.

### `ciel_runtime_support/providers/cielairouter.py`

CielAiRouter의 런타임별 네이티브 프로토콜 선택, VSIX와 같은 카탈로그 필터(도구·thinking 지원 모델만), 키별 모델 캐시, 카탈로그 기반 모델 프로파일(Claude Code 지원 능력, Codex 템플릿·effort 단계)과 출력 한도·effort 정규화를 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/tabitoken.py`

TaBiAI의 OpenAI Chat/Anthropic Messages 이중 endpoint, Bearer 인증, 공개 모델 fallback과 thinking 모델의 `reasoning_effort` 투영을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/lm_studio.py`

LM Studio catalog 경로, local capability, loaded-model readiness와 context/status 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/vllm.py`

vLLM model-selection requirement, local capability, remote context discovery와 native readiness 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/nvidia.py`

NVIDIA hosted 인증, NCP model alias, streaming requirement, context 및 router-only 호환성 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/nvidia_runtime.py`

NVIDIA hosted의 NCP 환경/API key 투영, proxy 설치·기동·종료·readiness 대기와 upstream model ID 변환을 소유하는 Provider Runtime Adapter. 설정·환경 reader·HTTP·process lifecycle은 분리된 typed port로 주입되며 `NvidiaRuntimeApi`가 공개 compatibility 계약을 명시적으로 투영한다.

### `ciel_runtime_support/providers/nim.py`

Self-hosted NVIDIA NIM의 local capability, catalog selection, context discovery와 native readiness 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/deepseek.py`

DeepSeek Anthropic-compatible endpoint, fallback catalog, tool-choice 제약과 context/status 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/zai.py`

Z.AI Anthropic-compatible endpoint, GLM fallback catalog, model-ID 정규화와 context/status 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/kimi.py`

Kimi Anthropic/OpenAI protocol 선택, K3 1M context profile, tool-choice·thinking 정규화와 catalog/status 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/fireworks.py`

Fireworks.ai 인증, management catalog scope, account 추론, protocol 선택과 모델 metadata projection 정책을 소유하는 독립 Adapter.

### `ciel_runtime_support/providers/opencode.py`

OpenCode Console(구 OpenCode Zen)의 모델별 protocol routing, endpoint override, catalog/status, UI 표시 및 router model metadata projection을 소유하는 독립 Adapter. 중앙 model-object builder에는 OpenCode 이름 분기가 없다.

### `ciel_runtime_support/providers/opencode_go.py`

OpenCode 공통 routing 정책을 확장하면서 OpenCode Go 전용 endpoint·label·인증 오류를 소유하는 독립 Adapter.

### `ciel_runtime_support/provider_compatibility.py`

Provider transport Adapter와 분리된 Advisor 전송, 호환성 실패 진단, runtime metadata projection, 자동 웹 검색 및 Claude compatibility prompt 정책 Registry. 기본 정책과 Provider별 override를 7필드 불변 정책으로 조합한다.

### `ciel_runtime_support/ollama_catalog.py`

Ollama Library 모델 ID, tag별 context window와 timeout을 계산하는 Functional Core이며, `latest` tag의 cloud context fallback, catalog tag 그룹화·기존 context 보존·context map 갱신 workflow도 소유한다. 파일·네트워크 효과는 6필드 `OllamaCatalogRefreshServices` 또는 명시적 조회 callback으로 주입되어 메인 composition root에는 실제 adapter 조립만 남는다. 의존성이 없는 parser·identity 함수는 facade가 직접 compatibility export한다.

### `ciel_runtime_support/ollama_catalog_repository.py`

Ollama catalog의 원자적 JSON 저장과 Ollama API/Library HTTP 조회를 소유하는 Infrastructure Repository. catalog Functional Core에서 파일 권한·임시 파일 교체·응답 크기 제한·tag page fallback 세부를 분리한다.

### `ciel_runtime_support/ollama_context_sync.py`

`/api/show` → cached catalog → Ollama Library → model-name hint 순서로 context capacity를 탐색하고 provider 설정 상한을 전이하는 Application Service. source port와 policy port를 분리해 중앙 facade의 Ollama 조건 분기를 제거한다.

### `ciel_runtime_support/ollama_forwarding.py`

Ollama upstream 요청, context retry, rate-limit, streaming, Advisor 및 channel delivery를 조정하는 Provider Application Service. Request, RateLimit, Streaming, Advisor, Response 포트를 분리하고 각 포트를 9필드 이하로 제한한다.

### `ciel_runtime_support/lm_studio_runtime.py`

LM Studio runtime model discovery, load/unload lifecycle, target context 계산과 loaded-context guard를 소유하는 Provider Runtime Service. HTTP I/O와 context 정책을 분리된 포트로 주입받아 공통 composition root에 LM Studio 상태 분기를 남기지 않는다. `LmStudioLifecycleApi`가 lifecycle 공개 함수를 명시적으로 투영한다.

LM Studio v0/v1 model API에서 현재 runtime model, 최대·실제 loaded context와 instance 상태를 탐색하고 model load/unload, 목표 context 계산과 부족 context self-heal을 수행하는 Provider Application Service. API URL, HTTP, model ID·context 정책을 9필드 이하 port로 주입하고 각 API 실패를 provider 진단 로그로 남긴다.

### `ciel_runtime_support/openai_forwarding.py`

OpenAI-compatible chat 전달, streaming, retry, Advisor gate 및 Anthropic 응답 projection을 조정하는 Provider Application Service. NVIDIA 같은 특수 동작은 Provider 이름 비교 대신 Adapter의 request policy로 입력받는다.

### `ciel_runtime_support/response_collection.py`

Responses API projection을 위한 비스트리밍 chat 수집 Template Method. Ollama/OpenAI 차이는 `ChatCollectionStrategy`로 주입하고, 요청·rate-limit·응답 projection 포트를 분리한다.

### `ciel_runtime_support/protocols/chat_projection.py`

Anthropic Messages 이력을 Ollama/OpenAI chat wire message로 변환하는 순수 Protocol projection. 텍스트 필터와 tool-result 문맥 정책을 포트로 분리하고, OpenAI의 assistant tool-call/tool-result 인접성 불변조건과 orphan history 복구도 이 계층에서 보장해 전송·Provider 선택 로직과 격리한다.

### `ciel_runtime_support/protocols/tool_result_projection.py`

성공·실패·unchanged Read 결과를 upstream chat 문맥과 다음 단계 지침으로 투영하는 Protocol Service. unchanged 판정, 길이 제한, truncation을 3필드 포트로 받아 provider wire projection이 메인 전역 정책에 직접 결합되지 않게 한다.

### `ciel_runtime_support/protocols/pseudo_tool_history.py`

모델이 text로 출력한 `<invoke>` 및 tool-name XML을 실제 structured tool call로 해석하고, 과거 assistant history의 가짜 호출 text를 제거하는 Protocol Normalization Service. 사용 가능한 tool 이름·alias·argument repair·로그를 5필드 포트로 주입한다.

### `ciel_runtime_support/upstream_retry.py`

Provider 공통 JSON 요청, 직접 요청 및 OpenAI stream 요청의 retry transport를 소유한다. 재시도 정책, API-key rotation, rate-limit 관측, HTTP I/O를 별도 포트로 분리하며 각 포트는 7필드 이하로 제한한다.

### `ciel_runtime_support/provider_limits.py`

API 키 순환과 학습형 rate-limit 상태·backoff·적용 정책을 캡슐화한 공급자 서비스.

### `ciel_runtime_support/rate_limit_policy.py`

RPM 설정 해석, 예약 capacity, sliding-window timestamp 정리, Retry-After/date와 reset epoch 해석, duration/header projection을 소유하는 순수 Domain Policy. rate-limit 상태 저장과 upstream retry 효과에서 HTTP 숫자 해석을 분리하며, stateless parser는 facade wrapper 없이 직접 compatibility export한다.

### `ciel_runtime_support/provider_models.py`

공급자별 모델 카탈로그 조회, fallback, cache 및 registry 갱신을 조정하는 모델 서비스.

### `ciel_runtime_support/provider_catalog_sources.py`

공급자 model catalog 응답 projection, Anthropic 공개/API source와 Fireworks pagination을 소유하는 Source Application Service. HTTP·metadata projection·정규화 정책과 provider별 source policy를 각각 최대 5필드 typed port로 분리하며, 기본 Factory가 불변 provider source 정책을 조립한다.

### `ciel_runtime_support/provider_model_selection.py`

placeholder model 선택 강제, launch alias, 요청·tool model resolution과 routed Anthropic model-object projection을 소유하는 Provider Model Application Service. identity, selection, catalog port를 분리하고 NVIDIA alias도 provider 이름 비교가 아닌 Adapter 전략으로 처리한다.

### `ciel_runtime_support/model_panel.py`

모델·Advisor 모델 선택 행을 구성하는 UI projection. catalog와 presentation 포트를 분리하며 endpoint badge, Advisor 전용 안내 및 모델 주석은 Provider Adapter registry가 소유한다.

### `ciel_runtime_support/model_catalog_projection.py`

여러 model API 응답 shape를 공통 ID·context metadata map으로 투영하는 Provider Application Service. Provider 고유 metadata는 `ProviderAdapter.project_model_metadata` 전략에 위임하므로 Fireworks management 필드 같은 구체 구현이 중앙 parser에 섞이지 않는다.

### `ciel_runtime_support/model_registry_repository.py`

provider model registry와 단기 model-list cache의 key 호환, TTL, metadata 정규화, 권한 설정과 JSON persistence를 소유하는 Repository. 경로와 model 정책 포트를 분리해 provider catalog service가 파일 형식을 직접 다루지 않게 한다. `ModelRegistryApi`는 300초 기본 TTL을 포함한 기존 공개 signature를 보존한다.

### `ciel_runtime_support/model_cache_lifecycle.py`

설정 cache 무효화와 model artifact 삭제, cached/custom/current model 합성, launch 직전 registry 우선 hydration을 조정하는 Application Service. facade는 테스트 가능한 typed port를 조립하고 호환 함수를 위임한다.

### `ciel_runtime_support/api_key_cooldown.py`

429 응답의 reset header 우선순위·상한 정책, secret hash 기반 상태 key, credential별 cooldown 등록·조회와 live-key 계산을 소유하는 Application Service. 영속화는 `RateLimitRepository`에 위임한다. `ApiKeyCooldownCompatibilityApi`는 동적 locator 없이 명시적 method로 facade 표면을 제공하며 매 호출마다 현재 Repository factory를 해석한다.

### `ciel_runtime_support/npm_runtime.py`

npm 조회·global install command, semantic-like 버전 비교, CLI executable 버전 탐지와 설치 package-root/prefix 계산을 소유하는 Infrastructure Adapter. 메인 facade는 동일 공개 이름을 직접 re-export한다. npm 12 이상에서는 global install command가 설치 대상 registry package 이름을 `--allow-scripts`로 넘긴다(npm 12는 목록에 없는 package의 install script를 건너뛰어 Claude Code postinstall이 native binary를 놓지 못한다: sarah-ai 2026-09-28).

### `ciel_runtime_support/install_diagnostics.py`

실행 경로 후보 수집·중복 제거, launcher 버전 진단, 여러 npm 설치 root 비교와 shadowed-install 경고를 소유하는 Application Service. 환경·TTY·출력은 typed port로 주입된다.

### `ciel_runtime_support/runtime_upgrade.py`

Ciel Runtime·Claude Code·Codex·AGY의 quiet upgrade 유스케이스, active npm prefix 유지와 설치 실패 안내를 소유하는 Application Service. executable 탐색·npm 명령·도구 설치는 두 개의 typed port 그룹으로 분리된다.

### `ciel_runtime_support/runtime_restart.py`

self-update 이후 active package script·launcher·현재 Python 순서로 재시작하는 정책과 exec 효과를 소유하는 Application Service. 사용자 인수 정규화와 non-interactive upgrade 환경 projection도 함께 제공한다.

### `ciel_runtime_support/visible_stream_filters.py`

chunk 경계에 걸친 `<think>`/`<thinking>` 상태와 노출된 tool-call artifact suffix를 제거하는 streaming Protocol State Machine. Ollama/OpenAI streaming adapter는 이 상태 객체를 주입받고 facade는 호환 이름만 re-export한다.

### `ciel_runtime_support/router_rate_limit_service.py`

provider-global/legacy rate key, configured·learned RPM, 사용량 기록, server header 학습, 429 backoff와 penalty 대기를 묶는 Application Service. facade의 조립 중복을 제거하고 조회는 `RateLimitRepository`, 계산은 순수 rate-limit policy에 위임한다. `RouterRateLimitApi`는 late-bound service factory로 기존 공개 rate-limit 연산을 명시적으로 투영한다.

### `ciel_runtime_support/provider_policy.py`

공급자별 wire profile과 요청 메시지·thinking·tool-choice 정규화를 담당하는 순수 정책 서비스.

### `ciel_runtime_support/provider_context.py`

Provider Adapter의 `ProviderContextPolicy`에 따라 모델 컨텍스트 용량 탐색 순서, context·output 설정 상한 및 LLM preset 추론을 수행하는 Provider-neutral 정책 서비스. 중앙 Provider 이름 분기 없이 managed/Ollama/standard 설정 전략을 실행한다.

### `ciel_runtime_support/model_context_hints.py`

정규화된 모델 identity와 Z.ai prefix, Qwen/Kimi family, Ollama catalog, preset metadata를 이용해 context capacity hint를 결정하는 순수 Domain Policy. 문자열 휴리스틱을 provider orchestration에서 분리하고 외부 metadata 조회를 4필드 포트로 제한한다.

### `ciel_runtime_support/provider_timeout_policy.py`

Provider context·output 크기, hosted 가중치, model/catalog/preset 권장값을 합성해 request/idle timeout을 계산·적용하는 Application Policy. 계산 상수와 최대 9개 의존성 포트를 분리하며 Provider Adapter의 `ProviderContextPolicy`만 소비한다.

### `ciel_runtime_support/timeout_profile.py`

사용자가 선택하는 timeout profile의 lookup, 다국어 status/panel projection, request·idle 설정 mutation, LLM preset token override를 담당하는 Application Service. 자동 context 기반 계산 정책과 분리되며 설정과 UI 포트를 명시적으로 주입받는다. `TimeoutProfileApi`는 기본 언어 source를 주입받아 기존 facade signature를 보존한다.

### `ciel_runtime_support/runtime_llm_options.py`

실행 중 LLM option의 최초 snapshot, restore, preset 적용, slider 이동, slash action dispatch, status/list projection을 조정하는 Application Controller. 설정 저장, presentation, preset mutation을 각각 7필드 이하 포트로 분리하며 snapshot은 JSON-compatible 깊은 복사 의미를 유지한다. `RuntimeLlmOptionsApi`가 기존 공개 함수 signature를 보존하고 facade wrapper를 제거한다.

### `ciel_runtime_support/live_api_key_controller.py`

실행 중 API key의 status/help/set/clear action을 해석하고 mutation 이후 상태를 투영하는 Application Controller. 5필드 포트로 설정 조회, provider 선택, masked status, 저장 mutation을 분리하며 raw key를 응답에 노출하지 않는다.

### `ciel_runtime_support/provider_model_specs.py`

현재 모델의 cached metadata를 identity alias로 조회하고 Adapter context 전략에 맞춰 context 상한을 투영하며 원격 model refresh를 조정하는 Application Service. lookup, mutation, refresh 포트를 분리하고 refresh 실패 후에도 cached 사양 적용을 계속한다.

### `ciel_runtime_support/context_setup.py`

Model capacity에 맞는 context mode를 계산하고 다국어 panel 행을 투영하며 선택한 mode를 provider 설정에 적용하는 Application Service. 10필드 포트를 통해 managed/Ollama/standard Adapter 전략, cap 정책, timeout 정책과 협력하고 persistence는 소유하지 않는다.

### `ciel_runtime_support/provider_network.py`

upstream User-Agent, provider별 IP-family 기본값·별칭, strict/preferred DNS 정렬, HTTP 연결과 IPv4/IPv6 probe를 소유하는 Infrastructure Policy. provider application logic에서 process-wide socket override와 연결 진단 세부를 격리한다. 순수 policy 함수는 facade에서 직접 compatibility re-export하고, logger와 기본 URL이 필요한 HTTP/probe 호출만 composition root가 조립한다.

### `ciel_runtime_support/provider_option_panel.py`

Provider option 화면의 행 구성과 runtime/context/stream control projection을 담당하는 UI Application Service. 텍스트·runtime·Provider projection을 각각 10필드 이하 포트로 분리하고 Adapter의 presentation/context 정책만 소비한다.

### `ciel_runtime_support/llm_option_config.py`

LLM 옵션의 검증·저장·후속 context/timeout 상한 적용을 조정하는 Configuration Application Service. Provider별 mutation 방식과 라우팅 모드 projection은 Adapter 정책을 통해 주입되며 서비스 자체는 Provider 이름을 비교하지 않는다. 자동 옵션 workflow도 동일 경계의 typed service와 호출 시점 Composition Factory를 통해 실행된다.

### `ciel_runtime_support/provider_status.py`

Base URL 및 model catalog reachability 상태를 투영하는 Provider Application Service. Provider별 native/configured/catalog 전략은 Adapter의 `ProviderStatusPolicy`가 소유하며 중앙 서비스는 Provider 이름을 비교하지 않는다.

### `ciel_runtime_support/provider_readiness.py`

native launch 우회, Base URL·API-key 차단, ultracode capability 및 Provider runtime 검증을 조정하는 Readiness Application Service. LM Studio context 검증 같은 특수 동작은 `ProviderStatusPolicy.readiness_validation` 전략으로 선택한다.

### `ciel_runtime_support/provider_runtime_info.py`

Provider compatibility 전략에 따라 LM Studio runtime metadata 또는 일반 `/v1/models` catalog를 조회하고 현재 모델의 context/owner/root 정보를 투영하는 Application Service. catalog HTTP 실패는 구조화 로그로 노출하며 9필드 typed port로 provider/runtime 효과를 주입한다.

### `ciel_runtime_support/prelaunch.py`

공급자·모델·채널·컨텍스트 설정 패널을 조정하는 사전 실행 메뉴 애플리케이션 서비스. 최상위 menu action 순서와 표준 언어·provider·dispatch 상수 조립도 이 bounded context의 immutable configuration Factory가 소유한다.

### `ciel_runtime_support/prelaunch_panel_projection.py`

메인 메뉴와 provider/language/log/API-key/base-URL panel 행을 생성하는 UI Projection 계층. runtime compatibility, provider mode 및 표시 데이터는 10필드 이하 typed port로 주입되고 composition root에는 projection 조립과 호환 위임만 남긴다.

### `ciel_runtime_support/prelaunch_terminal.py`

사전 실행 메뉴의 화면 렌더링, 다국어 cell 폭·ANSI 표현, 키 시퀀스 decoding, 선택 루프와 단일·다중행 TTY 입력을 담당하는 UI 어댑터. 렌더링 데이터, 텍스트·브랜드와 선택 서비스는 각각 10필드 이하 port로 분리하며 터미널 polling·복구 실패는 로그로 관측된다.

### `ciel_runtime_support/prompt_compaction.py`

Provider context budget을 넘는 Anthropic 및 Ollama/OpenAI chat history를 tool-result 경계가 안전한 tail, hard-cap, 분산 요약으로 축약하는 Prompt Compaction Service. 텍스트 projection과 token/LLM/runtime 관측 포트를 분리하고 wire 형식은 호출 Strategy가 명시한다.

### `ciel_runtime_support/context_compaction.py`

보조 요약 요청과 map/reduce 컨텍스트 축약을 조정하는 Context Compaction Application Service. 요약 가능 여부는 Provider Adapter capability로 판단하고, 전송·워크플로·projection을 각각 10필드 이하 포트로 분리하며 Provider 이름에는 의존하지 않는다.

### `ciel_runtime_support/context_summary_policy.py`

compact 요청 판정·text-only 변환, tool 입력 축약, persisted-output 판정, deterministic chunk 범위·summary, compact instruction 탐색, map/reduce prompt와 response codec을 소유하는 순수 Protocol/Domain Policy. token·content·JSON projection만 명시적 포트로 받는다.

`ContextSummaryCompatibilityApi`는 compact request 탐지·text-only 변환·chunk/reduce projection 공개 표면을 명시적 typed method로 연결하는 Adapter이다. facade에는 policy 조립과 호환 alias만 남긴다.

### `ciel_runtime_support/context_compaction_progress.py`

Bounded, versioned resumable map-progress journal. It stores prompt digests, split decisions and validated summaries only, with exact request identity, TTL, byte/count caps, quarantine and stale-writer rejection.

### `ciel_runtime_support/media_payload.py`

Protocol-scoped multimodal projection that replaces recognized image payload bytes with opaque digest markers for text-only map prompts while preserving the original request for native forwarding.

### `ciel_runtime_support/runtime_compaction_control.py`

Native compact 명령의 예약·제출·persisted checkpoint·다음 raw request 감소를 구분하는 복구 상태기계. private atomic state와 cross-process lock으로 자동 명령을 중복 예약하지 않으며, SSE 입력을 durable queue에 보존한 채 admission을 보류한다. 미확인 제출은 재전송하지 않고 실패·재시도는 bounded이다.

### `ciel_runtime_support/runtime_compaction_binding.py`

Launcher와 별도 router process가 같은 runtime/session/epoch/transcript를 확인하도록 private scope를 조립한다. Claude의 정확한 messaging socket pid metadata, main request identity 및 Codex app-server thread event를 사용하며 최신 workspace 세션을 추측하지 않는다. 원본 raw budget과 numeric upstream overflow를 control에 관측하고 subagent·다른 session·native-provider ownership을 분리한다.

### `ciel_runtime_support/runtime_compaction_rejection.py`

Claude 2.1.303에서 검증한 reactive-compaction HTTP400 contract를 사용하는 pre-upstream admission policy. 정확히 귀속된 routed main request의 local budget 초과만 거절하며 token count나 usage를 위조하지 않는다. Compact 요청·subagent·native Anthropic·remote bridge는 비침범이고 복구 반복을 제한한다.

### `ciel_runtime_support/runtime_adapters.py`

정규화된 `LaunchSpec`을 최종 `RuntimeCommand`로 변환하는 실제 CLI 런타임 어댑터.

### `ciel_runtime_support/runtime_compatibility.py`

Provider UI와 분리된 Runtime×Provider 호환성 정책. native Provider의 단일 Runtime affinity와 일반 upstream Provider가 사용할 수 있는 routed Runtime 집합을 선언하고, 실행 메뉴와 기본 launch 선택이 이 정책을 공유한다.

### `ciel_runtime_support/runtime_launch.py`

Claude, Codex, Codex App Server, AGY 프로세스 실행과 라우터·채널 수명주기를 조정하는 런타임 애플리케이션 서비스. Claude가 생성하는 greedy CLI option 집합과 각 런타임의 불변 launch 정책 상수 Factory도 이 경계에 두며, Codex와 App Server는 같은 기본 상수 구성을 공유한다.

### `ciel_runtime_support/streaming_anthropic.py`

Anthropic SSE 재배치와 thinking/tool-use 보존 정책을 실행하는 명시적 의존성 기반 스트리밍 서비스.

### `ciel_runtime_support/registry.py`

Provider, Runtime, Protocol, Tool 확장 지점에서 사용하는 이름·별칭 기반 typed factory registry.

### `ciel_runtime_support/tool_dialects.py`

Claude 도구 이름 dialect, MCP 서버 이름 정규화 및 Tool Dialect registry.

### `ciel_runtime_support/tool_request_projection.py`

강제 tool choice, 요청 내 tool 이름, synthetic Anthropic tool response와 세션별 Ultracode 상태를 투영하는 순수 Tool Request Policy. facade는 이 함수들을 직접 compatibility export하고 content codec만 `UltracodeSessionPolicy`에 주입한다.

### `ciel_runtime_support/tool_schema.py`

도구 schema registry, JSON Schema 기반 입력 보정, Cron/Task 별칭 변환 및 필수 필드 검증.

### `ciel_runtime_support/protocols/openai_responses.py`

전역 설정과 네트워크 의존성이 없는 OpenAI Responses ↔ Anthropic Messages 순수 변환.

### `ciel_runtime_support/protocols/anthropic_content.py`

Anthropic text·tool-result content block을 표시 가능한 평문으로 재귀 투영하는 순수 Protocol codec. facade와 provider codec의 중복 구현을 제거한다.

### `ciel_runtime_support/protocols/ollama_chat.py`

Anthropic system/tool schema를 Ollama `/api/chat` wire 구조로 투영하는 순수 Protocol codec.

### `ciel_runtime_support/mcp_config_reader.py`

Claude/Codex MCP JSON 설정의 root·project scope를 읽고 projector별 identity로 중복 제거하는 Configuration Reader. Claude passthrough `--mcp-config`, project ancestor와 home 후보 탐색·existing 필터, MCP server name의 channel spec 투영도 순수 Path/Discovery Policy가 소유한다. 파일 손상·권한 실패를 빈 설정과 구분해 경로가 포함된 경고로 남긴다.

### `ciel_runtime_support/managed_mcp_config.py`

Web search/fetch, Z.AI managed servers와 Ciel channel server의 MCP JSON projection·저장·비활성 정리를 소유하는 Configuration Service. 경로, 정적 endpoint 정책, executable/key/save/cursor 효과를 각각 6필드 이하 typed port로 분리한다.

### `ciel_runtime_support/managed_mcp_discovery.py`

런타임이 생성한 web-tools 및 MCP proxy artifact에서 native launch에 복원할 서버를 찾는 Discovery Service. proxy wrapper의 원본 server config를 복구하고 내부 notification-stream flag와 native router bridge를 제외한다. `NativeMcpConfigWriter`는 사용자 설정 우선 merge, 중복 진단과 정규화된 `mcpServers` artifact 저장을 담당하며 모든 효과를 typed port로 받는다.

### `ciel_runtime_support/managed_service_cleanup.py`

Runtime launch 전 idle router와 provider 관리 서비스를 정리하는 provider-independent Policy. native runtime 판정과 Provider Adapter의 `managed_service` 선언을 typed port로 받아 provider 이름 분기 없이 필요한 서비스만 보존한다.

### `ciel_runtime_support/mcp_transport.py`

채널 상태나 라우터 설정을 소유하지 않는 MCP SSE/Streamable HTTP 전송 codec과 split-proxy URL 규칙.

### `ciel_runtime_support/mcp_split_proxy_http.py`

Codex split MCP endpoint의 local GET hold, upstream request/header 투영, response streaming, HTTP 오류 변환과 SSE channel-notification 중복 억제를 소유하는 HTTP Adapter. 서버 설정 조회와 Router 응답·로그 효과는 7필드 typed port로 주입되며 composition root에는 호환 위임 함수만 남는다.

### `ciel_runtime_support/mcp_probe_codec.py`

MCP 채널 capability probe의 JSONL/LSP 프레임, SSE 이벤트 및 initialize 응답 판정을 담당하는 순수 codec.

### `ciel_runtime_support/mcp_probe_transport.py`

SSE와 Streamable HTTP MCP capability probe의 수명주기를 조정하는 Transport Application Service. codec, HTTP I/O, timeout 정책을 각각 6필드 이하 포트로 분리하고 reader·cleanup 실패를 구조화 로그로 노출한다.

### `ciel_runtime_support/mcp_stdio_probe.py`

stdio MCP server의 spawn, initialize framing, stdout/stderr 수집 및 종료 수명주기를 담당하는 Process Adapter. codec, process I/O, timeout·preview 정책 포트를 분리하며 모든 reader·write·cleanup 실패를 관측 가능하게 유지한다.

### `ciel_runtime_support/mcp_proxy_codec.py`

MCP 프록시의 JSON-RPC 오류·notification wait 응답과 대형 메시지 조회 결과 압축을 담당하는 codec. 전송 및 프로세스 수명주기와 분리되며 환경·로그·문자열 제한 규칙은 6필드 `McpProxyCodecPolicy` 포트로 주입된다.

### `ciel_runtime_support/mcp_notification_wait_policy.py`

MCP notification wait 도구를 식별하고 환경 기반 timeout clamp, 반복 호출의 강화된 cap, TTL dedupe 상태와 schema-aware 입력 투영을 담당하는 Tool Policy. 최근 호출 상태는 lock 기반 repository가 소유하고 schema·clock·log는 typed ports로 주입된다.

### `ciel_runtime_support/mcp_proxy_notifications.py`

MCP notification envelope의 chat payload projection, stable/semantic identity dedupe, TTL 상태와 chat persistence를 소유하는 Application Service. projection·effects·dedupe state를 각각 최대 5필드 typed port로 분리하며 stdio와 Streamable HTTP가 동일한 중복 제거 경로를 사용한다.

### `ciel_runtime_support/mcp_proxy_process.py`

MCP stdio의 Content-Length/JSONL framing, stdin/stdout/stderr 전달과 Streamable HTTP 요청 어댑터. `McpStdioProxyService`가 설정 검증, process spawn, daemon forwarding thread와 종료 수명주기를 소유하며 Config·Transport·Effects를 각각 7필드 이하 typed port로 주입받는다. notification 관찰·로그·HTTP 전송은 명시적으로 주입되어 채널 저장소 및 메인 composition root와의 숨은 결합을 만들지 않는다.

### `ciel_runtime_support/mcp_proxy_config.py`

Claude MCP 설정에서 stdio 및 강제 Streamable HTTP 서버를 선택하고 per-server config와 로컬 `mcp-proxy` command를 materialize하는 Configuration Service. 경로와 server 판정/read/save 효과를 각각 8필드 이하 typed port로 분리한다.

### `ciel_runtime_support/mcp_http_proxy.py`

Streamable HTTP MCP session의 initialize, notification GET stream 재연결, tool-call 전달을 조정하는 Application Service. 의존성을 최대 10필드의 `McpHttpProxyCodec`, `McpHttpProxyTransport`, `McpHttpProxyRuntime` 포트로 분리하고 최상위 서비스는 이 세 포트만 소유한다. initialized 직후 stdin이 닫히는 경우 bounded shutdown drain으로 이미 도착 중인 마지막 SSE notification 유실을 방지한다.

### `ciel_runtime_support/config_migrations.py`

파일 저장이나 런타임 I/O 없이 구성 schema migration을 순서대로 적용하는 Configuration policy.

### `ciel_runtime_support/configuration_cli.py`

Provider/base-URL/model/advisor/language/log-level/web 설정 명령과 휴대형 provider/language 선택 메뉴의 조회·변경·출력 흐름을 소유하는 CLI Application Controller. config, provider, model, display, I/O 포트를 각각 10필드 이하로 분리하며 Provider Adapter의 `uses_native_advisor` capability를 사용한다.

### `ciel_runtime_support/ollama_catalog_cli.py`

Ollama catalog 갱신 명령의 입력 옵션, provider catalog service 호출 및 요약 출력을 소유하는 Provider-specific CLI Application Controller.

### `ciel_runtime_support/provider_config_mutations.py`

CLI와 저장소에 의존하지 않고 Provider option의 검증·정규화·설정 변경을 수행하는 Configuration policy. 프로바이더 이름 분기 없이 각 Provider Adapter의 `ProviderConfigurationPolicy`가 Ollama mutation 전략, endpoint override, native 제한, route 지원 및 텍스트 option alias를 선언한다.

### `ciel_runtime_support/provider_query_policy.py`

강제 query-string 우선순위, inbound `beta=true` 검출·전파 및 설정 화면 상태 문구를 소유하는 Provider Query Policy. beta 전파 여부는 provider 이름 분기 대신 Adapter capability callback으로 결정한다.

### `ciel_runtime_support/provider_tool_policy.py`

기본·사용자 지정 blocked tool, Anthropic stream tool-use 정규화, passthrough 입력 보정 및 tool-choice 지원·정규화를 조정하는 Provider Tool Policy. 모든 기본 판정은 `ProviderAdapter` capability/strategy에 위임하고 facade에는 호환 wrapper만 남긴다.

### `ciel_runtime_support/provider_sampling_policy.py`

Provider 공통 sampling option 별칭을 정규화하고 `temperature`, `top_p`, `top_k` 범위를 검증하는 타입화된 Policy. 설정 변경 서비스가 메인 파사드의 느슨한 callback 대신 이 객체에 의존한다.

### `ciel_runtime_support/provider_configuration_service.py`

Provider endpoint 변경과 runtime status 출력을 담당하는 Configuration Application Service. endpoint 변경 시 model/cache/native-compat 전이를 한 transaction으로 조정하고, 상태 출력은 Provider Adapter의 configuration policy를 사용해 provider 이름 분기 없이 투영한다. Provider별 URL 정규화는 각 Adapter가 소유한다.

### `ciel_runtime_support/provider_endpoint_policy.py`

Provider Adapter가 선택한 wire protocol과 사용자별 model endpoint override를 정규화하고 지원 여부 및 UI label을 투영하는 Domain Policy. 모델 identity와 protocol 선택을 4필드 port로 주입해 OpenCode 계열 이름 분기를 제거하고, 기본 Factory가 표준 alias·label·지원 protocol 구성을 소유한다.

### `ciel_runtime_support/provider_option_status.py`

Provider Adapter가 선언한 context·presentation policy를 CLI/UI 상태 문자열로 투영하는 Presentation Service. `ProviderContextStatusProjection`은 model capacity, context window/reserve와 managed/Ollama 전략을 상태 문구로 변환하고 context token·parameter count 단위 formatting도 소유한다. 최대 10개 의존성의 명시적 포트를 사용하며 provider 이름 분기나 설정 저장 책임을 갖지 않는다.

### `ciel_runtime_support/provider_option_cli.py`

`ollama-native`, `ollama-options`, `provider-options` 명령의 선택·mutation orchestration·저장·cache invalidation·출력을 담당하는 CLI Controller. 설정 I/O, Ollama command, 일반 provider command를 각각 5필드 포트로 분리하며 실제 option mutation은 Provider policy에 위임한다.

### `ciel_runtime_support/advisor_client.py`

Advisor 검토·개선 요청의 provider 호출을 조정하는 Application Client. 전송 I/O와 재시도 정책을 명시적 포트로 분리한다.

### `ciel_runtime_support/advisor_refinement.py`

Advisor 피드백을 원 응답 주위에 적용하는 bounded refinement decorator. 반복 횟수, 텍스트 추출, 실패 처리 정책을 호출부에서 주입받는다.

### `ciel_runtime_support/advisor_request_builder.py`

I/O 없이 provider별 Advisor 요청을 구성하고 응답을 해석하는 Request Builder. endpoint, budget, projection 책임을 분리된 포트로 표현한다. Advisor review prompt와 Anthropic OAuth 요청의 첫 identity block을 보존하면서 review/original/additional context 순서를 투영하는 불변 System Policy도 소유한다.

### `ciel_runtime_support/anthropic_response_writer.py`

로컬 Anthropic message 응답을 JSON 또는 SSE로 기록하는 HTTP Adapter. protocol framing과 handler 출력 책임을 캡슐화한다.

### `ciel_runtime_support/channel_cli.py`

Channel 설정·capability probe 명령을 조정하는 CLI Controller. parsing/presentation과 실제 command 수행을 view·command 포트로 분리한다.

### `ciel_runtime_support/channel_compact_request_repository.py`

채널 compact 요청의 단일 슬롯을 원자적으로 저장·소비하는 Repository. 파일 schema와 만료·claim 규칙을 composition root에서 격리한다.

### `ciel_runtime_support/channel_config_service.py`

지속 Channel 설정, builtin-first channel spec 정규화·중복 제거, passthrough import, native channel option 정규화와 delivery mode projection을 담당하는 Application Service. 저장 I/O는 명시적 포트 뒤에 둔다. `ChannelConfigApi`가 기존 공개 keyword/signature를 명시적으로 보존하며 late-bound service factory를 통해 facade wrapper를 제거한다.

### `ciel_runtime_support/channel_cursor_service.py`

MCP cursor와 resume 동작을 조정하는 Channel Application Service. cursor 저장소와 메시지 조회를 분리하며, HTTP 응답 상태와 delivery guard 확인 뒤에만 pending LLM cursor를 확정한다.

### `ciel_runtime_support/channel_mcp_discovery.py`

설정 파일에서 HTTP MCP channel transport를 발견·투영·시작하는 Discovery Service. 인증 환경 변수와 allow-list 정책을 경계 안에서 처리한다.

### `ciel_runtime_support/channel_mcp_ownership.py`

MCP notification stream 소유권 Repository와 router lifecycle을 제공한다. proxy 소유 server와 router 소유 worker의 중복 실행을 방지한다.

### `ciel_runtime_support/channel_probe_cache.py`

MCP channel capability probe 결과의 저장, 분류, refresh 결정을 담당하는 Repository와 Application Service.

`ChannelProbeCompatibilityApi`는 repository·projection·probe 조회 표면을 명시적 typed method로 제공한다. external discovery와 launch refresh의 monkeypatch 가능한 조립 포트는 composition root에 남겨 Adapter가 workflow 의존성을 고정하지 않는다.

### `ciel_runtime_support/codex_config.py`

Codex 설정 경로 발견과 TOML projection을 담당하는 Configuration Policy. 환경·파일 I/O와 순수 변환 규칙을 분리한다. 실행 프로필(`-p`, 최상위 `profile`)과 `model_reasoning_effort`가 최상위 또는 활성 프로필에 지정됐는지 판정한다.

### `ciel_runtime_support/codex_config_effort.py`

Codex 실행 직전에 실행용 `config.toml`(CODEX_HOME, 없으면 `CLI_ASSET_HOME/.codex`)의 최상위에 `model_reasoning_effort`가 없으면 `"medium"` 한 줄을 파일 맨 앞에 원자적으로 기록하는 Launch Preparation. 기존 내용·줄바꿈·BOM은 그대로 두고, 값이 있으면 건드리지 않으며, 실패는 WARN 로그만 남기고 실행을 계속한다. `CodexLaunchModelSettings`가 TUI·app-server·remote·desktop 공통 모델 설정 인자 직전에 이를 수행하고, desktop 전용 홈은 `codex_desktop_runtime.prepare_codex_home`이 같은 함수를 호출한다.

### `ciel_runtime_support/codex_channel_sse_launch.py`

Codex MCP channel의 SSE 시작을 조정하는 Application Service. channel 명시 소유권과 native bridge를 제외하고 capability가 확인된 미소유 server만 시작하며, 조회 정책과 실행 효과를 각각 최대 5필드의 typed port로 분리한다.

### `ciel_runtime_support/codex_mcp_integration.py`

Codex MCP server 발견, 보안 JSON artifact 저장, channel capability source 필터링과 split HTTP proxy 인수 생성을 조정하는 Application Service. 설정 저장·capability 조회·이름 및 TOML projection을 각각 최대 5필드의 typed port로 분리한다.

### `ciel_runtime_support/codex_launch_policy.py`

Codex 명령행 인수를 결정하는 순수 Launch Policy. process 실행이나 전역 설정 mutation을 수행하지 않는다.

### `ciel_runtime_support/codex_launch_configuration.py`

Codex alternate-screen 호환, routed provider 설정, 현재 모델 인수와 version-matched model catalog 생성을 조정하는 Configuration Application Service. `runtime_config_args(router_base, env_key=...)`와 `runtime_model_catalog_args(..., model_slug=...)`는 기본값이 router 모드와 같고, 직접 게이트웨이 경로에서만 gateway 루트·`CIEL_RUNTIME_GATEWAY_API_KEY`·upstream slug를 받는다. policy·model·catalog·effects를 각각 최대 5필드 typed port로 분리하며 filesystem과 환경 접근은 composition adapter로 격리한다. 기본 Factory가 routed provider 상수와 Codex config projection 정책을 소유한다. 네이티브 Codex 실행에서 실행 인자·config 어디에도 effort가 없으면 `model_reasoning_effort="medium"`을 모델 설정 인자에 더하고, 라우팅 provider는 자기 effort(`effort_level` 또는 카탈로그 기본값)를 `-c`로 명시해 config 최상위 기본값보다 우선시킨다(TUI와 app-server 공통, remote TUI는 서버 `-c`를 물려받음).

### `ciel_runtime_support/codex_model_catalog.py`

Codex bundled model catalog를 투영하고 원자적으로 저장하는 Catalog Repository.

### `ciel_runtime_support/codex_session_repository.py`

Codex 로컬 resume index를 조회하는 read-only Repository. SQLite와 filesystem 세부사항을 호출부에서 격리한다.

### `ciel_runtime_support/codex_session_selection.py`

Codex resume database 위치 결정, 세션 조회, UI 행 projection과 선택 흐름을 조정하는 Application Service. SQLite 조회는 Repository Port, 터미널 출력과 선택은 Presentation Port로 분리한다.

### `ciel_runtime_support/provider_request_builder.py`

정규화된 Anthropic message를 각 provider wire request로 변환하는 Request Builder. Ollama/OpenAI option projection과 token budget을 포트로 분리한다.

### `ciel_runtime_support/provider_request_access.py`

Provider request model alias, stream 요구사항, API-key 복구와 outbound header 생성을 소유하는 Application Service. Anthropic OAuth/inbound credential 처리는 provider 이름 분기 대신 Adapter의 `credential_strategy` 선언으로 선택하고, adapter header 및 credential 효과는 최대 5필드 typed port로 주입한다.

### `ciel_runtime_support/provider_launch_endpoint.py`

runtime과 provider·model 조합에 맞는 Anthropic/OpenAI 호환 endpoint 선호도를 결정하는 Policy Strategy. 기본 Factory가 선언형 provider 그룹을 소유하며, 자동 탐지와 model별 endpoint 판정은 typed query port로 분리한다.

### `ciel_runtime_support/provider_endpoint_probe.py`

provider의 Anthropic/OpenAI endpoint 존재 여부를 확인하는 HTTP Adapter와 native compatibility 탐지·상태 보고를 수행하는 Policy. network 효과, URL projection, header fallback query를 작은 typed port로 분리한다.

### `ciel_runtime_support/provider_runtime_modes.py`

Claude/AGY/Codex native·routed·direct mode와 provider native-Anthropic compatibility 그룹을 선언형 mapping으로 판정하는 Domain Policy. 기본 Factory가 runtime/provider 및 compatibility family mapping을 소유하며, 실제 native compatibility는 Provider Adapter의 `router_native_anthropic_enabled` 전략에 위임한다.

### `ciel_runtime_support/pseudo_tool_parser.py`

Provider가 텍스트로 출력한 pseudo tool-call envelope를 해석하는 Parser Strategy. JSON·tag 형식 정규화를 protocol layer에 한정한다.

### `ciel_runtime_support/session_import.py`

다른 runtime transcript를 발견·읽기·변환하는 Repository와 Application Service. runtime별 형식과 import orchestration을 분리한다.

### `ciel_runtime_support/stream_chunk_policy.py`

단어 경계를 유지하면서 streaming buffer를 분할하는 순수 Chunking Policy.

### `ciel_runtime_support/upstream_error_policy.py`

Upstream failure를 분류하고 사용자 메시지로 투영하는 순수 Error Policy. 전송과 HTTP 응답 기록을 소유하지 않는다.

### `ciel_runtime_support/upstream_stream_io.py`

취소 가능한 upstream response stream을 읽는 Socket Adapter. readiness polling, timeout, cancellation을 stream projection에서 분리한다.

### `ciel_runtime_support/agent_router.py`

런타임 HTTP 라우터 공통 계약:
- `RuntimeRouter` 프로토콜
- `RouterCapability`
- `COMMON_RUNTIME_ROUTER_CAPABILITIES`
- 라우터 capability matrix / gap 검사

→ [[Architecture]]

### `ciel_runtime_support/claude_router.py`

Claude Code용 HTTP 라우터:
- `/v1/messages`
- `/v1/messages/count_tokens`
- Anthropic Messages 기반 SSE, 채널 주입, 토큰 카운트 경로 소유

→ [[Architecture]]

### `ciel_runtime_support/codex_router.py`

Codex용 HTTP 라우터:
- `/backend-api/codex/*`
- `/backend-api/codex/responses`
- `/v1/responses`
- native Codex auth passthrough, Responses SSE proxy, 채널 주입 경로 소유
- `CodexChannelContextProjector`가 Responses input 변환, pending/tool-result context 추가와 upstream metadata 제거를 copy-on-write로 수행

→ [[Architecture]]

### `ciel_runtime_support/observability.py`

이벤트 버스 및 HTML 렌더러:
- `EventBus` 클래스
- `EventConfig` 클래스
- `render_events_html()` 함수

→ [[Observability]]

### `ciel_runtime_support/sse_trace.py`

Anthropic SSE lifecycle event의 bounded 요약·선택적 raw payload, atomic last-trace snapshot, 회전 JSONL과 tool-call audit log를 소유하는 Observability Repository. trace enablement, payload truncation과 logging은 typed port로 주입한다.

### `ciel_runtime_support/rate_limit_repository.py`

Provider RPM timestamp, server 학습 limit, penalty와 hash-key 기반 API-key cooldown을 단일 lock 아래 영속화하는 Repository. facade와 rate policy는 JSON 파일 형식·원자적 상태 갱신을 직접 다루지 않는다.

### `ciel_runtime_support/runtime_logging.py`

log-level 파일·환경 우선순위, mtime cache, 설정 저장·reset과 router.log 회전을 소유하는 Repository/Infrastructure Adapter. `LogLevelApi`는 late-bound Repository factory를 쓰는 명시적 Adapter로 기존 공개 logging 계약을 투영하며, 메인 facade는 저장소와 file logger만 조립한다.

### `ciel_runtime_support/runtime_paths.py`

Windows/POSIX 사용자 경로, config artifact 위치와 사용자별 local router endpoint를 계산하는 Infrastructure Configuration 모듈. 표준 라이브러리에만 의존하며 facade는 기존 경로 상수와 helper를 compatibility export로 제공한다.

### `ciel_runtime_support/sandbox_profile.py`

샌드박스 홈(실행 디렉터리부터 사용자 프로필 아래까지 `.codex\state_*.sqlite` 또는 `.config\ciel-runtime\config.json`을 가진 첫 디렉터리)을 찾아, 비어 있는 `CODEX_HOME`/`CIEL_RUNTIME_CONFIG_DIR`을 프로세스 환경에 채우는 Infrastructure Configuration 모듈. `runtime_paths`가 `CONFIG_DIR` 계산 전에 한 번 호출하며 명시 환경변수가 항상 우선한다.

### `ciel_runtime_support/runtime_constants.py`

Provider alias, model/catalog 기본값, launch code, logging limit, tool policy, routed compatibility prompt와 launch endpoint provider group을 소유하는 immutable Data Configuration 모듈. 런타임 상태나 facade에 의존하지 않으며 entrypoint는 필요한 이름만 compatibility export한다.

### `ciel_runtime_support/router_process_lifecycle.py`

Router PID file 종료, health PID 보호, foreign-config 충돌 거부, 포트 교체 대기·종료 보장과 managed router spawn/reuse/version replacement를 조정하는 Process Lifecycle Application Service. 지연 self-exec 재시작과 이중 실패 stderr 진단도 이 경계가 소유한다. OS별 process 조회·signal, health repository, spawn effect와 clock은 typed port로 주입된다.

### `ciel_runtime_support/router_server_runtime.py`

Router HTTP server의 config/PID 준비, startup banner, server·watchdog 시작, managed channel thread 실행과 finally cleanup을 조정하는 Application Service. 상태 조회와 OS/HTTP/thread 효과를 각각 10필드 이하 typed port로 분리하며 facade의 `serve`는 composition과 호환 진입점만 담당한다.

### `ciel_runtime_support/router_access.py`

Router bind host, loopback 신뢰, bearer-token 비교와 external-debug 확인 정책을 소유하는 Security Policy. token의 환경 우선순위와 원자적 생성은 `RouterExternalTokenRepository`, 설정 변경은 typed port를 사용하는 `RouterAccessConfigService`, 401/403 JSON 거부 응답은 `RouterAccessHttpController`로 분리한다.

### `ciel_runtime_support/router_health_policy.py`

Router health 요약, version/source/user/config identity 일치 판정, foreign config 탐지와 PID 진단을 소유하는 불변 Health Policy. HTTP health 조회와 TCP 연결 진단은 callback으로 주입한다.

### `ciel_runtime_support/router_shortcuts.py`

Router debug, version, channel backlog, live LLM/API-key slash command의 local short-circuit workflow를 소유하는 Controller. request 판별, response/event 효과와 기능별 command port를 분리해 HTTP router와 facade에는 조립과 2줄 호환 wrapper만 남긴다.

### `ciel_runtime_support/codex_process_lifecycle.py`

Codex child PID JSON record의 생성·권한·해제와 tracked/untracked process 탐색·종료를 소유하는 Repository/Lifecycle Service. command/environment 판정, process inspection과 tree signal은 10필드 port로 주입하며 모든 발견 PID를 단락 없이 정리한다.

### `ciel_runtime_support/transcript_filter.py`

Claude Code 트랜스크립트 이벤트 필터:
- `is_claude_code_transcript_event()`
- `CLAUDE_CODE_TRANSCRIPT_EVENT_TYPES`

→ [[Observability]]

### `ciel_runtime_support/web_ui.py`

설정·파일·네트워크에 의존하지 않는 Router Web Chat HTML renderer.

### `ciel_runtime_support/web_ui_controller.py`

Router home metric view-model, web-chat view-model 및 `/ca/web/chat` GET 흐름을 소유하는 Web UI Application Controller. runtime projection, renderer, HTTP 효과와 상수는 각각 10필드 이하 typed port로 분리한다.

---

## 실행 스크립트

| 파일 | 용도 |
|------|------|
| `ciel-runtime` | Linux/macOS 메인 실행 셸 스크립트 |
| `ciel-runtime.cmd` | Windows CMD 래퍼 |
| `ciel-runtime.ps1` | Windows PowerShell 래퍼 |
| `ciel-runtimectl` | Linux/macOS 제어 CLI 셸 스크립트 |
| `ciel-runtimectl.cmd` | Windows CMD 래퍼 |
| `ciel-runtimectl.ps1` | Windows PowerShell 래퍼 |
| `ciel-runtime-stop` | Linux/macOS Router 종료 스크립트 |
| `ciel-runtime-stop.cmd` | Windows CMD 래퍼 |
| `ciel-runtime-stop.ps1` | Windows PowerShell 래퍼 |

---

## Python 보조 스크립트

| 파일 | 용도 |
|------|------|
| `ciel-runtime-menu.py` | 터미널 메뉴 UI (제공자/모델 선택) |
| `ciel-runtime-tool-guard.py` | Tool Guard 독립 스크립트 (Claude Code 훅) |

---

## npm 바이너리

| 파일 | 용도 |
|------|------|
| `npm-bin/ciel-runtime.js` | npm 글로벌 바이너리 (`ciel-runtime`) |
| `npm-bin/ciel-runtimectl.js` | npm 글로벌 바이너리 (`ciel-runtimectl`) |
| `npm-bin/ciel-runtime-stop.js` | npm 글로벌 바이너리 (`ciel-runtime-stop`) |
| `npm-bin/run-ciel-runtime.js` | Python 프로세스 실행 헬퍼 |

---

## 설치 스크립트

| 파일 | 용도 |
|------|------|
| `install.sh` | Linux/macOS 수동 설치 |
| `install.ps1` | Windows 수동 설치 |

---

## 설정 파일

| 파일 | 용도 |
|------|------|
| `package.json` | npm 패키지 메타데이터, 테스트/린트 스크립트 |
| `LICENSE` | MIT 라이선스 |
| `NOTICE` | 저작권 고지 |

---

## 스크립트 / 도구

| 파일 | 용도 |
|------|------|
| `scripts/diag_window_activity.py` | 윈도우 활동 진단 |
| `scripts/make_demo_assets.py` | 데모 에셋 생성 |
| `scripts/remote-cleanup.sh` | 원격 정리 스크립트 |
| `scripts/test-raw-term.py` | 터미널 원시 입력 테스트 |

---

### `ciel_runtime_support/oauth_token_store.py`

워크스페이스별 OAuth 토큰 관리소 저장 계층. `oauth-tokens.vault.json`에 access/refresh/id 토큰을 인증된 로컬 암호화(`COV1`, 워크스페이스 키)로, `oauth-tokens.state.json`에 라벨·관측 사용량·한도·갱신 상태·대화 고정을 둔다. 모든 읽기-수정-쓰기는 `exclusive_file_lock` 아래에서 원자적으로 교체한다. 자격 증명 필드가 공용 `config.json`으로 옮겨지는 설정 저장소를 피하려고 별도 파일을 쓴다.

### `ciel_runtime_support/oauth_usage_signals.py`

Codex(`x-codex-{primary,secondary}-*`, 429 `usage_limit_reached`/`resets_at`)와 Claude(`anthropic-ratelimit-unified-*`, `status: rejected`) 응답을 사용률 창·한도·리셋 시각의 `UsageObservation`으로 바꾼다. 헤더 이름과 단위는 설치된 codex.exe/claude.exe에서 확인한 값이다.

### `ciel_runtime_support/oauth_token_pool.py`

토큰 선택 정책. 대화는 사용량이 남는 동안 같은 토큰을 유지하고, 임계치에 닿은 토큰(draining)은 다음 사용자 턴에서만 떠나며, 사용 한도로 거부된 토큰은 리셋까지 빠졌다가 복구된다. 새 대화는 저장 순서로 채운다.

### `ciel_runtime_support/oauth_token_endpoints.py`

Codex·Claude OAuth 상수(client, authorize/token URL, scope), 토큰 요청(Codex 폼, Claude JSON), JWT 클레임, Codex `auth.json`·Claude `.credentials.json` 가져오기. `CIEL_RUNTIME_OAUTH_TOKEN_URL_<PROVIDER>`로 토큰 엔드포인트를 옮길 수 있다.

### `ciel_runtime_support/oauth_token_refresh.py`

토큰별 잠금 파일 안에서 자격 증명을 다시 읽은 뒤 갱신해 1회용 refresh 토큰의 중복 사용을 막는 `OAuthTokenRefresher`와, 60초마다 한도 복구·만료 임박 갱신을 하는 라우터 감시 스레드 `OAuthTokenWatcher`.

### `ciel_runtime_support/oauth_import_sync.py`

CLI 자격 증명 파일(Claude `.credentials.json`, Codex `auth.json`)에서 가져온(`import:`) 토큰을 그 파일과 맞춘다. 갱신 잠금 안에서 CLI가 먼저 갱신한 자격 증명(파일의 refresh 토큰이 다름)을 채택하고, 라우터가 갱신하면 새 토큰을 파일의 해당 필드에만 원자적으로 다시 쓴다(sarah-ai 2026-10-04: 공유 로그인 갱신 뒤 Claude Code 자격 증명이 비어 "Login expired").

### `ciel_runtime_support/oauth_login.py`

브라우저 PKCE 로그인(`prompt=login`, loopback 콜백, state 검증)으로 CLI와 갱신 계보가 분리된 토큰을 관리소에 추가한다.

### `ciel_runtime_support/oauth_token_cli.py`

`ciel-runtime tokens list|login|import|refresh|enable|disable|remove`.

### `ciel_runtime_support/remote_management_http.py`

관리 전용 REST API. `GET /ca/manage/state`는 provider·현재 모델·provider별 API 키(마스크와 지문만)·OAuth 토큰 상태를, `POST /ca/manage/apply`는 provider·모델·API 키(replace/append/remove/clear, 여러 개면 round-robin)·OAuth 토큰(추가·활성/비활성·삭제·갱신)을 한 변경 묶음으로 받는다. 모두 검증한 뒤 적용하고, 도중에 실패하면 설정을 원래대로 되돌린다. 인증은 라우터 기본 검사(loopback, 관리자 bearer 토큰, 웹 세션)이며 외부 접근이 켜진 라우터에는 관리자 토큰으로만 들어온다. 변경마다 `management-audit.jsonl`에 지문만 기록한다. 라우터가 요청마다 설정과 토큰 저장소를 다시 읽으므로 API 키와 OAuth 토큰은 실행 중인 세션의 다음 요청부터 쓰인다. 모델은 `model_scope: running`(기본)이면 `model_override`의 `forced_model`로 실행 중 세션의 요청 모델까지 바꾸고, `launch`면 새 실행에만 적용하며 강제를 해제한다.

### `ciel_runtime_support/upstream_overload_retry.py`

Codex routed 업스트림이 폭주(5xx, 폭주 문구의 429)로 답하면 라우터가 Codex에 넘기기 전에 2·4·8·16·30초 간격(`Retry-After` 우선)으로 요청당 예산(기본 60초, `CIEL_RUNTIME_CODEX_OVERLOAD_RETRY_SECONDS`) 안에서 재시도한다. 사용 한도·할당량 오류는 재시도하지 않는다. 예산을 다 쓰면 오류 메시지 앞에 재시도 횟수와 시간을 붙여 전달하고 `codex_overload_exhausted`를 ERROR로 남긴다.

### `ciel_runtime_support/model_override.py`

provider 설정의 `forced_model`. 라우터의 요청 모델 결정(`resolve_requested_model`, Codex routed `forward_json`)이 이 값을 요청 모델보다 우선한다. 메뉴·CLI에서 모델을 고르면 해제된다.

### `ciel_runtime_support/oauth_routing.py`

Codex routed(`router_http.forward_json`)와 Anthropic routed(`claude_router`) 요청 경로 연결부. 요청마다 토큰을 고르고 `Authorization`/`ChatGPT-Account-ID`(Claude는 Bearer와 `oauth-2025-04-20` 베타)를 바꾸며, 응답 사용량을 기록하고, 출력 전에 사용 한도 429는 다음 토큰으로, 401은 한 번 갱신 후 재시도한다. 최종 401은 424로 돌려 CLI의 자체 재로그인을 막는다. 라우터 서비스 그래프가 요청마다 다시 만들어지므로 관리소와 감시 스레드는 프로세스 단위로 캐시하고 첫 사용 때 시작한다.

## 관련 문서
- [[Architecture]] — 아키텍처 상세
- [[Router]] — RouterHandler 상세
- [[Observability]] — 관찰성 모듈

### `ciel_runtime_support/agent_turn_events.py`

에이전트 턴 단위 종료(`agent.turn_ended`: turn_id, runtime, ended_at, reason `end_turn|interrupted|error|max_tokens`, by_user_input, stop_check_blocked). Claude transcript(`end_turn`·`max_tokens`·interrupt·API error·`turn_duration`)와 Codex rollout(`task_complete`·`turn_aborted`)을 따라가는 `TranscriptTurnTracker`, app-server `turn/completed`용 `AppServerTurnTracker`, 라우터로 보내는 `RouterTurnPoster`(재시도 5회 후 WARN)를 소유한다. 대화 본문은 담지 않는다. 터미널 실행은 `transcript_delta_delivery`의 감시 스레드가, codex-desktop·app-server·remote는 `codex_desktop_injection`이 보고한다. `transcript_delta_delivery`는 턴 종료 읽기 위치를 `transcript-event-cursors.json`의 `agent_turn_sources`에 저장해 라우터 재시작 뒤 이어 읽고, 처음 보는 transcript는 실행 뒤 생성된 것(파일 생성 시각, 없으면 첫 레코드 timestamp)만 처음부터, 나머지는 끝에서 시작한다. NUL 구간과 `max_record_bytes`를 넘는 줄은 한 번 WARN(`transcript_record_skipped` path·offset·length·reason)하고 건너뛴다(Walkie 48926). `stop_check_blocked`는 Stop hook 자기 점검이 구현되지 않아 항상 false다.

### `ciel_runtime_support/event_delivery_ack.py`

CloudEvent의 `data.delivery_ack`(Walkie 49269 §3.4)에 이벤트별 수신 확인을 보낸다(56190 재요청). `ExternalEventReceiverService.delivery_ack`로 붙어 있을 때만 SSE GET이 `Ciel-Receiver-Features: event-ack/1`을 보내고, `receiver_client_header`가 `Walkie-Client` 값을 만든다. 입력 큐에 새 행이 생기면 `stage: queued`(outcome queued), 같은 CloudEvent id나 재전송의 `redelivery_of.event_id`가 이미 큐에 있으면 다시 넣지 않고 `already_queued`, 큐가 다른 이벤트의 행을 남겼으면 `rejected`. `runtime-input-status.jsonl`에 그 행이 `submitted`/`replied`로 기록되면 `stage: injected`. SSE URL과 같은 scheme·host·port에만, SSE의 Authorization으로 보내고 redirect는 따르지 않는다. 실패하면 1·2·4·8·16초 뒤 재시도(timeout 10초), 못 보낸 ack는 라우터 재시작·스트림 재연결 때 다시 보낸다(24시간까지). 단계마다 `event-acks.jsonl`(본문·자격 증명 없음, 14일)에 남기고, 메뉴의 external event 패널 "Delivery acks (event-ack/1)" 행이 집계를 보여 준다.

### `ciel_runtime_support/company_prompt_reload.py`

Walkie 이벤트의 `data.agent_context.company_prompt {version, sha8}`가 이 워크스페이스의 instruction 파일이 받은 회사 프롬프트(`remote_instructions.held_company_prompt`: 동기화 상태의 `X-Walkie-Company-Prompt-*` 헤더 값, 없으면 파일의 `<!-- company-prompt -->` 주석)와 다르면 라우터가 이어가기 재시작을 한 번 요청한다(Walkie 53255). 요청은 `wait_turn`이라 진행 중인 turn을 시간 제한 없이 기다리고, 런처는 재실행 직전에 instruction 파일을 다시 받는다(`runtime_launch.prepare_restart` → `SessionRestartPorts.prepare`). `runtime_input_gateway.EXTERNAL_EVENT_LISTENERS`로 이벤트를 받고, 같은 프롬프트는 30분에 한 번만 요청한다(`company-prompt-reload.json`). 설정 `remote_instructions.auto_reload`(Remote instructions가 켜져 있으면 기본 켜짐), 메뉴 11번 패널의 "Reload session when the company prompt changes" 행.

### `ciel_runtime_support/agent_runtime_event_push.py`

라우터가 발행하는 `agent.turn_ended`(`tui_observation.TURN_ENDED_LISTENERS`)를 Walkie `POST /api/agent-runtime-events`로 직접 보낸다(Walkie 48926 F3). 에이전트 PC마다 설치된 status observer 버전에 기대지 않기 위해서다. CloudEvents 1.0 단건(`application/cloudevents+json`), type `ai.oneciel.ciel-runtime.agent.turn_ended`, source `urn:ciel-runtime:workspace:<id>`, data는 턴 필드만(본문 없음). id는 턴마다 고정(sha256(source, type, turn_id))이고 `Idempotency-Key`도 같은 값이라 재전송·재시도·observer 보고가 Walkie에서 한 번만 처리된다. 자격증명은 새로 저장하지 않고 Walkie 알림 스트림 수신기(`/api/notification-delivery/stream`)의 vault 값(`external-event-secrets.vault.json`)을 `Authorization: Bearer`로 쓰며 로그에 남기지 않는다(로그는 scheme·host·port만). 설정 `agent_runtime_events`(`enabled` 기본 true, `url`, `credential_receiver`, `timeout_seconds`); `url`이 없으면 그 수신기와 같은 origin의 `/api/agent-runtime-events`. 라우터 요청 스레드는 큐에만 넣고 전송은 별도 스레드: 네트워크 오류·408·425·429·5xx는 1·2·4·8·16초 backoff로 최대 6회, 그 밖의 4xx는 재시도 없이 WARN.

### `ciel_runtime_support/dangerous_rm_auto_allow.py`

메인 메뉴 `17. Dangerous delete prompt` 옵션(설정 키 `claude_dangerous_rm_auto_allow`, 기본 꺼짐). Claude Code는 bypassPermissions에서도 critical-path(드라이브 루트와 그 바로 아래 폴더, 작업 폴더와 상위 폴더) 삭제를 묻고 2분 뒤 스스로 거부한다. 옵션이 켜지면 Claude 실행 환경에 `CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM=1`을 넣고, 꺼지면 상속된 값도 지운다. 응답은 `ciel-runtime-tool-guard.py`의 `handle_dangerous_rm_permission`이 한다: 이 값, `permission_mode=bypassPermissions`, Bash/PowerShell, 삭제 동사(`rm`·`rmdir`·`rd`·`del`·`erase`·`ri`·`Remove-Item`)가 모두 맞을 때만 `PermissionRequest`에 `allow`(updatedInput 없음)를 낸다. Codex는 Ciel의 승인 정책 `never`에서 위험 명령을 묻지 않고 거부하므로 대상이 아니다.

Claude Code 2.1.330은 셸이 명령을 어떻게 읽을지 확신하지 못할 때도 묻는다("can't rule out a dangerous removal", circuit breaker `dangerousRemoval`, rule `unparsed_line`). 이 질문에는 삭제 동사가 없을 수 있어 guard의 응답 조건에 걸리지 않는다. 2.1.330 배포본은 bypassPermissions에서 이 질문을 자체 스위치 `CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS`로만 건너뛰고, 그것도 classic `PermissionRequest` 훅이 하나도 없을 때만이다. 그래서 옵션이 켜지면 런처가 이 스위치도 넣고(`WAIVER_ENV_NAME`), guard의 `PermissionRequest` 처리기는 설치하지 않는다(`install_tool_guard_hooks(without_permission_request=True)`; 사람이 넣은 다른 처리기는 그대로 둔다). 꺼지면 두 값을 모두 지우고 처리기를 다시 넣는다. bypass의 계획 종료 자동 허용은 `PreToolUse` 경로가 계속 맡는다. 시작 화면에 Claude Code의 경고 한 줄("…is set, so dangerous rm commands can run without a prompt…")이 뜬다. 기록: [removal-waiver](journal/2026/11/23/fixes/dangerous-removal-waiver/record.md). 2026-12-10부터 이 옵션(`claude_dangerous_rm_auto_allow`)은 기본 켜짐이다(무인 호스트가 확인 대기로 멈추지 않게, 명시적 `false`만 끈다). 메뉴 17, Work·SSE 설정, REST `settings-update`, 웹 설정 탭, `ciel-runtimectl work set`이 같은 키를 쓴다.

### `ciel_runtime_support/session_backup_store.py`

세션 백업 스냅샷 형식. 파일을 8 MiB 고정 청크로 잘라 SHA-256 이름(`blobs/<aa>/<sha>`, zlib)으로 한 번만 저장하고, 스냅샷은 `snapshots/<workspace>/<id>.json` manifest다(마지막에 써서 완료 표시). 계속 덧붙는 transcript/rollout은 바뀐 끝 청크만 새로 올라간다. `LocalTarget`(폴더·UNC 공유), `ChunkWriter`, `find_snapshot`/`list_snapshots`. `ChunkWriter(targets, jobs)`: 해시는 호출 스레드에서 순서대로, 압축·중복 확인·저장은 `jobs`개 작업 스레드(동시에 최대 2×jobs 청크, 기본 8, 메뉴 `Parallel transfers`·CLI `--jobs`), manifest 전에 `drain()`. 압축 안 되는 청크(64 KiB 샘플)는 zlib stored(level 0)로 저장 - 형식·복원 동일.

### `ciel_runtime_support/session_backup_collect.py`

실행 중인 세션 수집. 루트: `cwd`, `claude`(CLAUDE_CONFIG_DIR 또는 ~/.claude), `home`(~/.claude.json), `codex`(CODEX_HOME), `ciel`(CONFIG_DIR), `ciel_ws`(workspace 상태). Claude는 `projects/<cwd key>`의 transcript와 `<sid>/`(subagents·tool-results), file-history·todos, 설정 파일; Codex는 이 cwd의 threads(`state_*.sqlite`, `\\?\` 경로 형식 포함)의 rollout과 설정·prompts·skills; Ciel은 workspace 상태 전체와 config/launch-state. 작업 폴더는 기본 제외(node_modules, .npm-global, 캐시 등)와 다른 루트를 뺀다. jsonl은 그 순간 크기까지·마지막 불완전 줄 제외, sqlite는 backup API로 일관되게 복사한다. 파일은 8 MiB(청크 크기) 단위로, 남은 크기만큼만 읽는다(작은 파일에 8 MiB read를 하면 매번 8 MiB를 할당해 느려짐). 메뉴에서 고른 1단계 폴더 제외(`skip_top`)와 git worktree 모드(`off`/`inside`/`all`, 밖의 worktree는 `worktree-N` 루트)를 따른다.

### `ciel_runtime_support/session_backup_secrets.py`

자격증명 분리·암호화. CLI 로그인 파일, Ciel vault와 `.key`, JSON 설정의 자격증명 필드는 평문 청크로 저장하지 않고 하나의 번들로 모아 백업 키(`CIEL_RUNTIME_BACKUP_KEY` 또는 `--key-file`, 백업에 저장 안 함)로 scrypt + HMAC-SHA256 스트림/태그 암호화한다. 키가 없으면 이름만 기록하고 뺀다.

### `ciel_runtime_support/session_backup_targets.py`

원격 대상: `ssh`(`sftp -b`, 키/agent 인증, `known_hosts` 옵션), `s3`(S3 호환, SigV4, path-style, 키는 `${ENV}` 참조만 허용), `rclone`(아무 rclone remote). ssh·rclone은 새 청크를 모아 한 번에 보내고(`flush`), manifest는 항상 청크 다음에 간다.

### `ciel_runtime_support/session_backup_ops.py` / `session_backup_remap.py`

스냅샷 생성·검증(`verify`)·복원·보존 정리(`prune_snapshots`: 최근 N개 + 날짜별 최신, 남은 스냅샷이 안 쓰는 청크만 삭제). 복원은 같은 경로 또는 루트별 새 경로로 쓰고, 실행 중인 세션(launch-state pid)이 있으면 거부, 덮어쓰기 전 현재 상태를 자동 백업한다. 다른 경로·사용자·머신이면 Claude `projects/<cwd key>` 폴더 이름, `~/.claude.json` projects 키, Codex threads의 cwd/rollout_path(원래 `\\?\` 형식 유지), config.toml의 `[projects."<cwd>"]`, launch-state 키를 새 경로로 옮긴다. 대화 기록 본문의 과거 경로는 그대로 둔다.

### `ciel_runtime_support/session_backup_service.py` / `session_backup_cli.py` / `session_backup_menu.py`

`ciel-runtime backup create|list|show|verify|restore|prune|schedule|status|target`(cli_dispatch에서 지연 import). 설정은 `CONFIG_DIR/session-backup.json`(대상, 기본 대상, `schedule`), 마지막 실행은 `session-backup-state.json`. 자동 백업은 모두 `backup create --prune` 자식 프로세스로 workspace별 하나씩(pid 잠금) 돈다: 라우터의 `BackupScheduler`(주기·변화 있을 때만, `tui_observation.TURN_ENDED_LISTENERS`로 턴 종료 후), `runtime_launch`의 CLI 종료 직후(재시작 전 `before_restart`, 세션 종료 `on_session_end`), 라우터 MCP 도구 `session_backup`(create/list/status; 복원은 로컬 명령만), 메인 메뉴 `18. Session backup` 패널. 모든 트리거는 기본 꺼짐.

### `ciel_runtime_support/session_backup_synology.py`

Synology NAS 백업 대상(`type: synology`). File Station Web API(공식 가이드: SYNO.API.Info, SYNO.API.Auth login/logout, SYNO.FileStation.Upload/Download/List/Delete)로 청크·매니페스트를 `/공유폴더/...` 아래에 쓴다. `address`가 QuickConnect ID면 global.quickconnect.to `get_server_info` → DDNS(`https://<ddns>:<port>`) 먼저, 안 되면 `request_tunnel`의 relay(`https://<id>.<region>.quickconnect.to`, pingpong 쿠키 후)로 붙는다(Synology 비공개 방식, 2026-10-10 실측). TLS 검증 항상. 주소 후보는 동시에 확인해 먼저 답한 곳을 쓴다(닿지 않는 DDNS가 매번 8초를 먹던 것, 9.8초→1.8초). 업로드 본문은 조각으로 보내며 `bytes_sent`를 세어 진행 표시가 청크 안에서도 움직인다. 비밀번호는 설정에 쓰지 않는다: 메뉴가 Windows DPAPI로 `CONFIG_DIR/backup-credentials/<name>.dpapi`에 저장(`password_file`)하거나 `${ENV}` 참조. 모든 실패는 OSError(`SynologyError`, DSM 코드 포함)라 백업이 이유와 함께 멈춘다. CLI 명령이 끝나면 `session_backup_cli`가 연 대상의 `close()`(로그아웃)를 부른다. 메뉴 18 패널: 대상 추가(입력 숨김), 테스트, 사용 on/off, 비밀번호 변경, 제거(자격 파일 삭제).

### `ciel_runtime_support/provider_failover.py` / `provider_failover_menu.py`

Provider 폴백. 현재 provider가 429/사용량 한도(키·토큰 로테이션으로도 남은 게 없을 때)를 돌려주면, 인증값이 저장된 백업 provider로 **같은 요청**을 다시 보낸다(`router_http._dispatch_with_failover`; 429 지점 `claude_router` native relay, `openai_forwarding`, `openai_responses_router`의 HTTPError/UpstreamFailure가 `maybe_fail_over` → `FailoverRequested`, 클라이언트에 아무것도 쓰기 전만). 활성 폴백은 Retry-After/리셋 헤더 시각(없으면 `default_cooldown_minutes`)까지 유지되고, 그 뒤 **턴 시작 요청에서만** 원래 provider로 돌아간다(`anthropic_turn_start`/`codex_turn_start`). 설정·활성 상태·이력은 `<workspace state>/provider-failover.json`(config.json에 쓰지 않음). Claude/Codex OAuth 풀이 전부 limited면 먼저 CLI 자체 로그인으로 한 번 시도(`oauth_routing.OAuthRequestRun.cli_login_headers`, 설정 `cli_login_first`, 풀 `all_limited`). UI: 메뉴 19 패널(자동 on/off, CLI 로그인 먼저, 기본 쿨다운, 백업 추가/순서/모델/제거, 지금 전환, 지금 복귀, 이력), Claude 상태줄 `⇄ backup/model until HH:MM`, `/fallback` 슬래시 명령, router MCP 도구 `provider_fallback`, 이벤트 `router.fallback`. 기본 꺼짐.

### `ciel_runtime_support/cielairouter_gateway_overlay.py`

CielAiRouter 요청별 gateway base URL 덮어쓰기. `router_http._dispatch_with_failover`가 LLM 경로에서 provider 폴백(`failover.effective`)으로 응답할 provider를 고른 **뒤**(폴백 재시도 후에도 다시) `gateway_overlay().apply(provider, pcfg)`를 부른다. provider가 `cielairouter`일 때만 `cielairouter_gateways.CielAiRouterGatewayService`(첫 CielAiRouter 요청에서 지연 생성, 내부 single-flight·sticky 선택)에 설정된 `base_url`(중앙 discovery base)·첫 라우터 키·`current_model`을 넘기고, 후보가 고른 gateway면 provider 설정의 **deep copy**에 `base_url=<gateway>`, `ciel_gateway_discovery_base_url=<중앙>`을 넣는다. 자격 증명은 그대로, config.json·로드된 config는 바꾸지 않는다. 모듈이 없거나 실패하거나 후보가 없으면 그 요청은 기존 base로 간다. 모델 목록 조회(`provider_models.fetch_upstream_model_ids`)와 모델 캐시 키(`provider_model_metadata_context.cache_key`)는 `discovery_provider_config`로 중앙 base를 쓴다. 진단: 선택이 바뀔 때만 `cielairouter_gateway_selected`/`cielairouter_gateway_central`/`cielairouter_gateway_select_failed`/`cielairouter_gateway_selector_unavailable` 로그, 요청마다 DEBUG `cielairouter_gateway_route`, provider가 cielairouter일 때 router `/health`의 `cielairouter_gateway`(selector 상태·마지막 경로·세션 수·`CielAiRouterGatewayService.status()`, 키 없음).

세션 고정: 요청의 세션 키(Claude `x-claude-code-session-id`, Codex `prompt_cache_key`/세션 헤더, `oauth_routing`)마다 처음 고른 gateway를 계속 쓰고, 새 세션의 첫 요청은 `select(..., fresh=True)`로 다시 순위를 매긴다. 그 gateway가 cooldown 중이면 그 세션만 다시 고른다. `gateway_selection: "off"`이면 덮어쓰지 않는다.

실패 반영: 덮어쓴 설정에는 `ciel_gateway_route` 토큰이 붙고, `provider_network.provider_urlopen`이 그 토큰이 있는 요청을 `observed_gateway_open`으로 연다. URL이 선택된 gateway 아래일 때만 `cielairouter_gateway_transport`로 응답을 감싸, 연결 오류·시간 초과·5xx·완료 이벤트 없는 스트림 종료를 `CielAiRouterGatewayService.record_failure`에 알린다(`cielairouter_gateway_failure` WARN). 그 요청은 재전송하지 않는다. 응답 바이트·예외는 그대로 전달한다.

실행 시점 선택: `select_launch_gateway(pcfg)`는 `gateway_data_path=direct` 실행에서 런처가 CLI 시작 직전에 한 번 부른다. 같은 `_load_selector`(`CielAiRouterGatewayService`)로 `select(..., fresh=True)`하고, 정상·비 degraded·중앙 base가 아닌 gateway만 `launch_data_path.LaunchGateway`(endpoint, node, upstream 모델 = `forced_model` 또는 `[1m]` 뺀 `current_model`, 첫 전송 가능 키)로 돌려준다. `gateway_selection: off`, 키 없음, 중앙/degraded 결과, selector 예외는 endpoint 없이 사유만 담는다(키·원격 응답 본문 없음). `CielAiRouterConfigurationPolicy.launch_gateway`가 이것을 위임한다.

### `ciel_runtime_support/launch_data_path.py`

provider 중립 실행 데이터 경로. provider 옵션 `gateway_data_path`(`router` 기본, `direct` opt-in)를 읽고, provider 설정 정책(`ProviderConfigurationPolicy.supports_gateway_data_path`/`launch_gateway`, 현재 CielAiRouter만 True)에 gateway를 물어 `LaunchDataPath`(configured/active, endpoint, node, central origin, reason, upstream model; `api_key`는 repr·기록·텍스트에서 제외)를 만든다. `LaunchDataPathResolver`는 `runtime_launch`의 Claude(`ClaudeLaunchConfig.launch_data_path`)·Codex TUI·app-server/codex-remote(`CodexLaunchServices.data_path`/`CodexAppServerLaunchServices.data_path`) 포트로 들어가며, router 설정이면 선택·로그·출력을 하지 않는다. direct에서 HTTPS 또는 루프백 HTTP·키·모델이 모두 있을 때만 active=direct이고, 그 밖에는 router로 유지하며 `launch_data_path ... active=router reason=...` WARN 한 줄. 결과는 `<workspace state>/launch-data-path.json`에 CLI별로 기록되고(키 없음) `status_lines`가 `gateway-status`에 보여 준다. 재시작 보조: `claude_restart_environment`(ANTHROPIC_BASE_URL/AUTH_TOKEN), `codex_provider_command`(provider 블록 base_url/env_key 교체). Codex 키 환경 변수는 `CIEL_RUNTIME_GATEWAY_API_KEY`.

### `ciel_runtime_support/cielairouter_gateways.py`

게이트웨이 선택기. discovery 문서(`protocol_version: 1`)를 검증하고(서버 시계 차이는 `generated_at` 기준으로 보정, 하루 넘게 어긋나면 거부), 엔드포인트를 정규화한다(`/v1` 접미사 제거, userinfo·query·fragment 거부, 평문 http는 루프백만). `/healthz`를 인증 없이 최대 4개 병렬·2초로 측정하고 `nodeId`·`role`·`ready`를 확인한다. 순위는 utilization → backlog → RTT(혼잡도가 90초보다 오래되면 무시). 범위(중앙 URL·키 지문·모델)마다 single-flight로 탐색하고, 실패한 엔드포인트는 60초 cooldown. discovery 401/403은 키 문제로 보고 노드를 돌지 않는다. 리다이렉트는 따르지 않는다.

### `ciel_runtime_support/cielairouter_gateway_transport.py`

관찰 전용 응답 래퍼. 바이트·예외·타이밍을 바꾸지 않고, Anthropic `message_stop`, Responses `response.completed|incomplete|failed`, Chat `[DONE]`/`finish_reason`이 오기 전에 스트림이 끝나면 `eof_before_terminal`, 읽기 오류는 `timeout`/`connection_reset`/`eof`/`network_error`로 한 번만 알린다. 의도적 `close()`·클라이언트 끊김은 실패로 치지 않는다. SSE 파서는 버퍼 크기가 제한되어 있다.

### `ciel_runtime_support/event_receiver_connection.py`

SSE 수신 연결 관리. 줄 단위 활동(heartbeat 주석 포함)을 기록하고, heartbeat를 본 뒤로 `idle_timeout_seconds`(기본 60초, 1–300) 동안 아무 줄도 오지 않으면 소켓을 끊어 `ExternalEventReceiverService`가 같은 인증·cursor로 다시 연결하게 한다. receiver마다 reader 하나만 두고, `reconnect(receiver_id)`로 즉시 재연결한다.

### `ciel_runtime_support/transcript_public_projection.py`

`transcript_events` 직접 전송의 공개용 투영. Walkie relay(`server/agent-transcript-relay.py` `public_records`)와 같은 결과를 PC 안에서 만든다: 사용자 본문은 Walkie 라우팅 티켓(`wkp_`)만, 툴은 이름만, assistant는 Codex commentary와 Claude 텍스트만, 턴 끝마다 `task_complete`. reasoning과 툴 인자·결과는 버린다. `transcript_events.content_filter`(기본 `public_only`, 명시적 `raw`)를 `transcript_delta_delivery`가 적용한다.

Direct launch safety boundary: launchers pass `channel=launch_data_path.ChannelDelivery(terminal_wake, whole_message)` to `resolve`; `ChannelDelivery.router_reason()` keeps a launch on the router, before any gateway selection, when its LLM-delivery wakes are typed `[ciel-wake]` markers and it has no whole-message transport (`CHANNEL_MARKER_REASON`). `run_codex` declares `terminal_wake=channel_delivery_mode(cfg) == "llm"` with no transport (plain Codex TUI stays router at launch and restart), `run_claude` declares `whole_message="session_socket"` only when a messaging socket target exists, and `run_codex_app_server` declares `whole_message="app_server"`. No runtime-name branch; `resolve_requested_model` resolves upstream identity. Direct app-server provider id is `ciel-runtime-gateway`. `CIEL_RUNTIME_DIRECT_GATEWAY_ACTIVE` is launch-scoped in the supervisor: channel_pending_injection delivers whole socket/TTY bodies and codex_desktop_injection uses RPC instead of waiting for router model HTTP. Restart rebuilds the Claude model/env snapshot or app-server model/provider/catalog snapshot. Direct mode has no request-level TUI response observations; transcript turn-end survives.
