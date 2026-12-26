"""Claude runtime HTTP router."""

from __future__ import annotations

import copy
import json
import os
import time
import urllib.error
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any, Callable

from .agent_request_routing import default_agent_routing, tools_not_loaded_text
from .agent_router import COMMON_RUNTIME_ROUTER_CAPABILITIES, RouterCapability
from .anthropic_response_writer import AnthropicResponseWriter
from . import fork_model_quota
from .provider_failover import FailoverRequested, failover_service, maybe_fail_over
from .oauth_routing import anthropic_request_run, open_with_oauth
from .protocols.openai_responses import strip_openai_responses_reasoning_envelopes
from .remote_bridge import is_remote_bridge_request
from .secret_command_redaction import redact_api_key_command_turns
from .transient_retry import owns_transient_retries, request_scope
from .context_compaction import no_output_context_rejection
from .upstream_error_policy import UpstreamFailure
from .streaming_anthropic import SemanticCompactionSSE
from .tool_response_names import client_tool_body, restore_message_tool_names
from .upstream_stream_io import UpstreamClientDisconnected, first_byte_timeout


@dataclass(frozen=True, slots=True)
class ClaudeRouterCore:
    event_bus: Any
    log: Callable[..., Any]
    try_write_json: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterCountTokens:
    estimate_tokens: Callable[..., Any]
    write_context_usage: Callable[..., Any]
    write_json: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterPipeline:
    update_tool_schema_registry: Callable[..., Any]
    router_event_message_preview: Callable[..., Any]
    dump_request_for_trace: Callable[..., Any]
    filter_blocked_tools: Callable[..., Any]
    normalize_tool_choice: Callable[..., Any]
    write_context_usage: Callable[..., Any]
    strip_advisor_tools: Callable[..., Any]
    inject_channel_context: Callable[..., Any]
    inject_tool_result_context: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterShortcuts:
    plan_mode: Callable[..., Any]
    router_debug: Callable[..., Any]
    version: Callable[..., Any]
    channel_clear: Callable[..., Any]
    import_session: Callable[..., Any]
    llm_options: Callable[..., Any]
    api_keys: Callable[..., Any]
    advisor: Callable[..., Any]
    # Optional: an older composition without /restart-session never matches it.
    restart_session: Callable[..., Any] = staticmethod(lambda *_args, **_kwargs: False)


@dataclass(frozen=True, slots=True)
class ClaudeRouterDelivery:
    begin: Callable[..., Any]
    commit: Callable[..., Any]
    mark_failed: Callable[..., Any]
    mark_success: Callable[..., Any]
    is_client_disconnect: Callable[..., Any]
    write_activity: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterRouting:
    forward_ollama: Callable[..., Any]
    forward_openai: Callable[..., Any]
    forward_responses: Callable[..., Any]
    select_protocol: Callable[..., Any]
    request_policy: Callable[..., Any]
    resolve_model: Callable[..., Any]
    provider_labels: Mapping[str, str]
    write_json: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterNativeNormalization:
    normalize_provider_wire: Callable[..., Any]
    normalize_thinking: Callable[..., Any]
    normalize_system_roles: Callable[..., Any]
    cap_body: Callable[..., Any]
    apply_request_options: Callable[..., Any]
    rehydrate_thinking: Callable[..., Any]
    ncp_model_id: Callable[..., Any]
    resolve_tool_models: Callable[..., Any]
    normalize_model_options: Callable[..., Any]
    strip_internal_metadata: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterTransport:
    provider_endpoint: Callable[..., Any]
    upstream_query: Callable[..., Any]
    provider_headers: Callable[..., Any]
    apply_rate_limit: Callable[..., Any]
    open_request: Callable[..., Any]
    request_timeout: Callable[..., Any]
    idle_timeout: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterResponse:
    rebatch_sse: Callable[..., Any]
    preserves_thinking: Callable[..., Any]
    normalize_stream_tool_use: Callable[..., Any]
    set_stream_timeout: Callable[..., Any]
    normalize_thinking: Callable[..., Any]
    append_tasklist: Callable[..., Any]
    prepend_text: Callable[..., Any]
    rate_limit_notice: Callable[..., Any]
    register_key_cooldown: Callable[..., Any]
    key_from_headers: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeRouterContextRecovery:
    recover_output_budget: Callable[..., Any]
    observe_request: Callable[..., Any] = lambda *_args: None
    observe_failure: Callable[..., Any] = lambda *_args: None
    # Returns an error payload to send as HTTP 400 before upstream, or None.
    reject_request: Callable[..., Any] = lambda *_args: None
    # The main-session scope a streamed request starts in (None outside it),
    # then (that scope, metadata) once the stream broke before message_stop.
    stream_scope: Callable[..., Any] = lambda *_args: None
    observe_stream_failure: Callable[..., Any] = lambda *_args: None
    # (that scope, the request's model, the model message_start named): an
    # alias answered by another model name, for the 90% compact safeguard.
    observe_native_model: Callable[..., Any] = lambda *_args: None


@dataclass(frozen=True, slots=True)
class ClaudeRouterServices:
    core: ClaudeRouterCore
    count_tokens: ClaudeRouterCountTokens
    pipeline: ClaudeRouterPipeline
    shortcuts: ClaudeRouterShortcuts
    delivery: ClaudeRouterDelivery
    routing: ClaudeRouterRouting
    normalization: ClaudeRouterNativeNormalization
    transport: ClaudeRouterTransport
    response: ClaudeRouterResponse
    context_recovery: ClaudeRouterContextRecovery


TRANSIENT_RETRY_MESSAGE_LIMIT = 2000


def with_transient_retry_note(payload: dict[str, Any], exc: BaseException) -> dict[str, Any]:
    """Append the open-time retry note (transient_retry) to a client error message.

    The note holds only fixed words and numbers.  Type and status stay as
    they are; without a note the payload is returned unchanged.
    """

    note = getattr(exc, "_ciel_transient_retry_note", "")
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(note, str) or not note or not isinstance(error, dict):
        return payload
    suffix = f" ({note[:500]})"
    base = str(error.get("message") or "")
    room = TRANSIENT_RETRY_MESSAGE_LIMIT - len(suffix)
    if len(base) > room:
        # Shorten the upstream part, never the note, so the message still ends with it.
        base = base[: max(0, room - 1)] + "…"
    return {**payload, "error": {**error, "message": base + suffix}}


def handle_claude_count_tokens_post(
    services: ClaudeRouterServices,
    handler: Any,
    provider: str,
    pcfg: dict[str, Any],
    body: dict[str, Any],
) -> None:
    count = services.count_tokens
    tokens = count.estimate_tokens(body)
    count.write_context_usage(provider, pcfg, body, "count_tokens")
    count.write_json(handler, {"input_tokens": tokens})


def _context_window_recovery_body(
    provider: str,
    pcfg: dict[str, Any],
    upstream_body: dict[str, Any],
    error: urllib.error.HTTPError,
    raw_error: bytes,
    local_request: bool,
    cap_body: Callable[..., dict[str, Any]],
) -> dict[str, Any] | None:
    """Chunk the rejected history and retry once, when the rejection is provable.

    Only a no-output context-window rejection authorizes this: the upstream
    then stated that nothing was generated, so replaying a compacted request
    cannot duplicate a partial answer.
    """
    if not local_request or getattr(error, "code", None) != 400:
        return None
    failure = UpstreamFailure.from_http_error(
        provider, str(upstream_body.get("model") or ""), error, raw_error,
        output_started=False,
    )
    if not no_output_context_rejection(failure):
        return None
    compacted = cap_body(
        provider,
        {**pcfg, "_context_compact_context_rejected": True,
         "_context_compact_native_over_window": True},
        upstream_body,
    )
    if not isinstance(compacted, dict) or compacted is upstream_body:
        return None
    return compacted


def handle_claude_messages_post(
    services: ClaudeRouterServices,
    handler: Any,
    cfg: dict[str, Any],
    provider: str,
    pcfg: dict[str, Any],
    path: str,
    body: dict[str, Any],
) -> None:
    core = services.core
    pipeline = services.pipeline
    shortcuts = services.shortcuts
    delivery = services.delivery
    routing = services.routing
    normalization = services.normalization
    transport = services.transport
    response = services.response
    context_recovery = services.context_recovery
    _rebatch_anthropic_sse_text = response.rebatch_sse
    _update_tool_schema_registry = pipeline.update_tool_schema_registry
    append_synthetic_tasklist_to_message = response.append_tasklist
    apply_provider_request_options = normalization.apply_request_options
    apply_router_rate_limit = transport.apply_rate_limit
    begin_pending_channel_delivery = delivery.begin
    body_with_channel_tool_result_context = pipeline.inject_tool_result_context
    body_with_pending_channel_messages = pipeline.inject_channel_context
    body_without_ciel_runtime_internal_metadata = normalization.strip_internal_metadata
    cap_anthropic_body_for_provider = normalization.cap_body
    commit_pending_channel_delivery_cursors = delivery.commit
    dump_request_for_trace = pipeline.dump_request_for_trace
    event_bus = core.event_bus
    filter_blocked_tools = pipeline.filter_blocked_tools
    forward_ollama_api_chat = routing.forward_ollama
    forward_openai_compatible_chat = routing.forward_openai
    forward_anthropic_via_responses = routing.forward_responses
    is_client_disconnect_error = delivery.is_client_disconnect
    key_from_request_headers = response.key_from_headers
    mark_pending_channel_delivery_failed = delivery.mark_failed
    mark_pending_channel_delivery_success = delivery.mark_success
    maybe_handle_advisor_request = shortcuts.advisor
    maybe_handle_channel_clear_request = shortcuts.channel_clear
    maybe_handle_import_session_request = shortcuts.import_session
    maybe_handle_live_api_keys_request = shortcuts.api_keys
    maybe_handle_live_llm_options_request = shortcuts.llm_options
    maybe_handle_plan_mode_tool_choice = shortcuts.plan_mode
    maybe_handle_router_debug_request = shortcuts.router_debug
    maybe_handle_version_request = shortcuts.version
    maybe_handle_restart_session_request = shortcuts.restart_session
    ncp_model_id_for_nvidia_hosted = normalization.ncp_model_id
    normalize_anthropic_model_request_options = normalization.normalize_model_options
    normalize_anthropic_system_role_messages = normalization.normalize_system_roles
    normalize_request_for_provider_wire = normalization.normalize_provider_wire
    normalize_response_thinking_for_non_anthropic_provider = response.normalize_thinking
    normalize_thinking_for_non_anthropic_provider = normalization.normalize_thinking
    normalize_tool_choice_for_provider = pipeline.normalize_tool_choice
    open_provider_request_with_key_retry = transport.open_request
    prepend_anthropic_text = response.prepend_text
    preserves_anthropic_thinking_contract = response.preserves_thinking
    provider_headers = transport.provider_headers
    provider_labels = routing.provider_labels
    provider_request_policy = routing.request_policy
    provider_request_timeout_seconds = transport.request_timeout
    provider_stream_idle_timeout_seconds = transport.idle_timeout
    rate_limit_notice = response.rate_limit_notice
    register_api_key_cooldown = response.register_key_cooldown
    rehydrate_suppressed_thinking_passback = normalization.rehydrate_thinking
    resolve_requested_model = routing.resolve_model
    select_provider_protocol = routing.select_protocol
    resolve_tool_model_references = normalization.resolve_tool_models
    router_event_message_preview = pipeline.router_event_message_preview
    router_log = core.log
    set_upstream_stream_read_timeout = response.set_stream_timeout
    should_normalize_anthropic_stream_tool_use = response.normalize_stream_tool_use
    strip_autonomous_advisor_server_tools = pipeline.strip_advisor_tools
    try_write_json = core.try_write_json
    upstream_messages_query = transport.upstream_query
    write_context_usage = pipeline.write_context_usage
    write_json = routing.write_json
    write_router_activity = delivery.write_activity

    self = handler
    local_request = not is_remote_bridge_request(handler)
    headers = getattr(handler, "headers", {})
    agent_request = bool(str(headers.get("x-claude-code-agent-id") or "").strip()) or str(
        headers.get("x-claude-code-request-class") or "").strip().lower() in (
            "subagent", "workflow", "auxiliary", "side_reply")
    channel_request = local_request and not agent_request
    # Per-agent model and resumed-fork tool handling; one per router process.
    agents = default_agent_routing()
    if local_request:
        # An agent's summary/compaction runs on its own turns' model (agent_request_routing).
        agent_model = agents.model_for(headers, body)
        if agent_model:
            router_log("INFO", f"agent request model: class={str(headers.get('x-claude-code-request-class') or '')[:20]} "
                               f"agent={str(headers.get('x-claude-code-agent-id') or '')[:12]} "
                               f"{str(body.get('model') or '')[:120]} -> {agent_model[:120]}")
            body = {**body, "model": agent_model}
    raw_body = copy.deepcopy(body) if local_request else body
    # SSE side events are native forks: their requests already carry main's
    # inherited history and pass through unchanged. A legacy side envelope that
    # appears anywhere in that history never changes routing.
    if local_request:
        _update_tool_schema_registry(raw_body.get("tools"))
    request_id = f"{os.getpid()}-{time.time_ns()}"
    event_bus.publish(
        level="info",
        category="router.request",
        message="Anthropic messages request received",
        request_id=request_id,
        provider=provider,
        model=str(body.get("model") or ""),
        data={
            "path": path,
            "messages": len(body.get("messages") or []),
            "tools": len(body.get("tools") or []),
            **router_event_message_preview(body, cfg),
        },
    )
    dump_request_for_trace(provider, path, body)
    if local_request and maybe_handle_plan_mode_tool_choice(self, provider, pcfg, body):
        event_bus.publish(level="info", category="plan_mode.short_circuit", message="plan mode tool choice handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request:
        body = filter_blocked_tools(provider, pcfg, body)
        body = normalize_tool_choice_for_provider(provider, pcfg, body)
        write_context_usage(provider, pcfg, body, "messages")
    if local_request and maybe_handle_router_debug_request(self, body):
        event_bus.publish(level="info", category="router_debug.short_circuit", message="router debug request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_version_request(self, body):
        event_bus.publish(level="info", category="version.short_circuit", message="version request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_restart_session_request(self, body):
        event_bus.publish(level="info", category="restart_session.short_circuit", message="session restart request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_channel_clear_request(self, body):
        event_bus.publish(level="info", category="channel_clear.short_circuit", message="channel backlog clear request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_import_session_request(self, body, client_runtime="claude"):
        event_bus.publish(level="info", category="import_session.short_circuit", message="ImportSession request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_live_llm_options_request(self, body):
        event_bus.publish(level="info", category="llm_options.short_circuit", message="live LLM options request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_live_api_keys_request(self, body):
        event_bus.publish(level="info", category="api_keys.short_circuit", message="live API key request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    if local_request and maybe_handle_advisor_request(self, provider, pcfg, body):
        event_bus.publish(level="info", category="advisor.short_circuit", message="advisor request handled locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        return
    # A resumed Work fork turn declaring none of its Work tools ends here once;
    # decided on the client's own tool list (agent_request_routing).
    if local_request and agents.tools_not_loaded(headers, raw_body, cfg):
        event_bus.publish(level="warning", category="work_fork.tools_not_loaded", message="resumed Work fork turn without its Work tools answered locally", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
        router_log("WARNING", f"work fork tools not loaded: agent={str(headers.get('x-claude-code-agent-id') or '')[:12]} "
                              f"tools={len(raw_body.get('tools') or [])}; answered locally once")
        AnthropicResponseWriter(write_json).text(self, str(body.get("model") or ""), tools_not_loaded_text(),
                                                 bool(body.get("stream")))
        return
    if local_request:
        body = strip_autonomous_advisor_server_tools(provider, body)
        # The local shortcuts above have seen the raw turn; an earlier
        # `/api-key KEY` turn replayed in history goes no further.
        body = redact_api_key_command_turns(body)
        raw_body = redact_api_key_command_turns(raw_body)
    stream_scope = None
    if local_request:
        context_recovery.observe_request(provider, pcfg, raw_body, "claude", getattr(self, "headers", None))
        stream_scope = context_recovery.stream_scope(getattr(self, "headers", None), raw_body)
        # SSE side events run as native forks that inherit main's live context,
        # so main requests are no longer captured to disk for side projection.
        # Decided on the unmodified request, before pending input or the
        # outbound guard could change it; Claude Code compacts natively and
        # retries this same turn.
        rejection = context_recovery.reject_request(provider, pcfg, raw_body, "claude", getattr(self, "headers", None))
        if isinstance(rejection, Mapping):
            event_bus.publish(level="warning", category="context_recovery.local_rejection", message="over-budget request rejected before upstream", request_id=request_id, provider=provider, model=str(body.get("model") or ""))
            write_json(self, dict(rejection), 400)
            return
        if channel_request:
            body = body_with_pending_channel_messages(body)
            body = body_with_channel_tool_result_context(body)
            begin_pending_channel_delivery(self, body)
    responses_projection_body = body
    # Provider wire normalization may rename the client's tools for the
    # upstream (OpenCode: Bash/Read -> bash/read). Calls coming back must carry
    # the names the client declared, so responses resolve against this body.
    client_declared_body = {"tools": copy.deepcopy(body["tools"])} if "tools" in body else {}
    early_sse: SemanticCompactionSSE | None = None
    compact_config = pcfg

    def check_compaction_client() -> None:
        if early_sse is not None:
            early_sse.check_cancelled()

    def open_final_request(attempt_headers: dict[str, str], config: dict[str, Any]) -> Any:
        # The heartbeat stays alive through this potentially blocking open.
        check_compaction_client()
        try:
            # Semantic work may outlive dispatch's pre-output retry budget.
            # This already-committed stream gets one independent final open,
            # like the existing confirmed-context recovery path (no replay).
            committed = early_sse is not None and early_sse.started
            final_config = {**config, "gateway_retries": 0} if committed else config
            scope = request_scope(final_config, provider, inherit_arrival=False) if committed else nullcontext()
            with scope:
                # A model whose account reports its quota used up is replaced by
                # the configured model until the reset (fork_model_quota).
                upstream_response = fork_model_quota.screened_open(
                    lambda request_body, request_model: open_provider_request_with_key_retry(
                        url,
                        request_body,
                        attempt_headers,
                        provider_request_timeout_seconds(final_config),
                        provider,
                        final_config,
                        request_model,
                        stream=bool(body.get("stream", stream_enabled)),
                    ),
                    provider, upstream_body, upstream_model,
                    fallback=(
                        resolve_requested_model(provider, final_config, None)
                        if provider == fork_model_quota.PROVIDER else ""
                    ),
                    stream=bool(body.get("stream", stream_enabled)), log=router_log,
                    # Same client request (arrival time kept), new retry operation.
                    fallback_scope=lambda: request_scope(final_config, provider),
                )
        except Exception:
            # A disconnected client wins over upstream error classification.
            check_compaction_client()
            raise
        try:
            check_compaction_client()
        except Exception:
            upstream_response.close()
            raise
        return upstream_response

    try:
        upstream_model = resolve_requested_model(provider, pcfg, body.get("model"))
        selected_protocol = select_provider_protocol(provider, pcfg, "anthropic_messages", upstream_model)
        provider_label = provider_labels.get(provider, provider)
        # Responses-family models (zen muse-spark, ...) have no Anthropic
        # endpoint of their own, so a Claude Code request is converted to the
        # Responses wire and its answer back to Anthropic instead of being
        # refused (user request, 2026-09-18). Providers that do expose an
        # Anthropic endpoint still select it in select_provider_protocol.
        if selected_protocol == "openai_responses":
            event_bus.publish(
                level="info",
                category="upstream.request",
                message=f"forwarding to {provider_label} Responses provider",
                request_id=request_id,
                provider=provider,
                model=upstream_model,
            )
            forward_anthropic_via_responses(
                self,
                provider,
                pcfg,
                responses_projection_body,
                upstream_model,
                # Calls come back under the names a local client declared.
                *((client_declared_body,) if local_request and client_declared_body.get("tools") else ()),
            )
            return
        body = strip_openai_responses_reasoning_envelopes(body)
        if local_request:
            body = normalize_request_for_provider_wire(provider, pcfg, body)
        router_log("DEBUG", f"POST {path} provider={provider} model={body.get('model')} tools={len(body.get('tools') or [])} msgs={len(body.get('messages') or [])}")
        if selected_protocol == "ollama_chat":
            event_bus.publish(level="info", category="upstream.request", message="forwarding to Ollama-compatible provider", request_id=request_id, provider=provider, model=upstream_model)
            forward_ollama_api_chat(self, provider, pcfg, body,
                                    source_body=client_tool_body(body, client_declared_body) if local_request else body)
            if channel_request:
                commit_pending_channel_delivery_cursors(body, self)
            return
        if selected_protocol == "openai_chat":
            if provider_request_policy(provider, pcfg).stream_required and not bool(
                body.get("stream", False)
            ):
                write_json(
                    self,
                    {
                        "type": "error",
                        "error": {
                            "type": "unsupported_feature",
                            "message": (
                                f"{provider_label} requires upstream streaming; "
                                "use /v1/responses for a non-streaming compatible response"
                            ),
                        },
                    },
                    status=501,
                )
                return
            event_bus.publish(
                level="info",
                category="upstream.request",
                message=f"forwarding to {provider_label} chat-compatible provider",
                request_id=request_id,
                provider=provider,
                model=upstream_model,
            )
            forward_openai_compatible_chat(
                self, provider, pcfg, body,
                source_body=client_tool_body(body, client_declared_body) if local_request else body,
            )
            if channel_request:
                commit_pending_channel_delivery_cursors(body, self)
            return
        if selected_protocol != "anthropic_messages":
            endpoint = str(selected_protocol).replace("_", "-")
            write_json(
                self,
                {
                    "type": "error",
                    "error": {
                        "type": "unsupported_model_endpoint",
                        "message": (
                            f"{provider_label} model {upstream_model!r} uses the {endpoint} endpoint family. "
                            f"ciel-runtime cannot project that endpoint family onto this request."
                        ),
                    },
                },
                400,
            )
            return
        body = normalize_thinking_for_non_anthropic_provider(provider, pcfg, body)
        body = normalize_anthropic_system_role_messages(provider, pcfg, body)
        if (
            local_request
            and provider != "anthropic"
            and bool(pcfg.get("stream_enabled", True))
            and body.get("stream") is True
        ):
            early_sse = SemanticCompactionSSE(self)
            # Request-local only: shared provider config and upstream JSON
            # never receive these callables. The hook fires solely when the
            # semantic workflow admits its first billable generation.
            compact_config = {
                **pcfg,
                "_context_compact_on_semantic_start": early_sse.start,
                "_context_compact_cancelled": early_sse.cancelled,
                "_context_compact_cancel_event": early_sse.cancel_event,
                # Exact main-session scope, or None: only then may completed
                # map summaries be journaled for an identical retry.
                "_context_compact_scope": (
                    stream_scope.payload() if hasattr(stream_scope, "payload") else None
                ),
            }
        body = cap_anthropic_body_for_provider(provider, compact_config, body)
        check_compaction_client()
        body = apply_provider_request_options(provider, pcfg, body)
        if local_request:
            body = rehydrate_suppressed_thinking_passback(provider, pcfg, body)
        upstream_model = resolve_requested_model(provider, pcfg, body.get("model"))
        if provider_request_policy(provider, pcfg).model_alias_strategy == "ncp":
            upstream_model = ncp_model_id_for_nvidia_hosted(upstream_model)
        body["model"] = upstream_model
        body = resolve_tool_model_references(provider, pcfg, body)
        body = normalize_anthropic_model_request_options(provider, pcfg, body, upstream_model)
        stream_enabled = bool(pcfg.get("stream_enabled", True))
        word_chunking = bool(pcfg.get("stream_word_chunking", False))
        if local_request and not stream_enabled:
            body["stream"] = False
        upstream_body = body_without_ciel_runtime_internal_metadata(
            body,
            remote_bridge=not local_request,
        )
        url = transport.provider_endpoint(provider, pcfg, "anthropic_messages")
        upstream_query = upstream_messages_query(pcfg, self.path, provider)
        if upstream_query:
            url = f"{url}?{upstream_query}"
        headers = provider_headers(
            provider, pcfg, self.headers, "anthropic_messages"
        )
        # Anthropic routed mode with stored Claude OAuth tokens: pick, rotate
        # and refresh them per request (oauth_routing).
        oauth_run = anthropic_request_run(provider, headers, self.headers, upstream_body, router_log)
        waited, rpm_used, rpm_limit = apply_router_rate_limit(provider, pcfg, upstream_model)
        try:
            event_bus.publish(level="info", category="upstream.request", message="forwarding to Anthropic-compatible provider", request_id=request_id, provider=provider, model=upstream_model, data={"url": url, "stream": bool(body.get("stream", stream_enabled))})
            try:
                resp = open_with_oauth(
                    oauth_run,
                    headers,
                    lambda attempt_headers: open_final_request(attempt_headers, pcfg),
                )
            except urllib.error.HTTPError as initial_error:
                check_compaction_client()
                raw_error = initial_error.read()
                recovered_body = (
                    context_recovery.recover_output_budget(
                        upstream_body, raw_error, pcfg
                    )
                    if local_request and initial_error.code == 400
                    else None
                )
                if recovered_body is None:
                    initial_error.ciel_runtime_body = raw_error
                    # A context-window rejection is the only proof that the
                    # history no longer fits; compact it (chunked) and retry
                    # once instead of handing the 400 back to the client.
                    compacted = _context_window_recovery_body(
                        provider, compact_config, upstream_body, initial_error, raw_error,
                        local_request, cap_anthropic_body_for_provider,
                    )
                    if compacted is None:
                        raise
                    upstream_body = compacted
                    recovery_config = (
                        {**pcfg, "gateway_retries": 0}
                        if owns_transient_retries(provider)
                        else pcfg
                    )
                    router_log(
                        "WARN",
                        "context_window_recovery "
                        f"provider={provider} model={upstream_model} "
                        f"bytes={len(json.dumps(compacted, ensure_ascii=False).encode('utf-8'))}",
                    )
                    write_router_activity(
                        "retry", provider, upstream_model, code=400,
                        reason="context_window_recovery",
                    )
                    recovery_scope = (
                        request_scope(recovery_config, provider)
                        if owns_transient_retries(provider)
                        else nullcontext()
                    )
                    with recovery_scope:
                        resp = open_with_oauth(
                            oauth_run,
                            headers,
                            lambda attempt_headers: open_final_request(
                                attempt_headers, recovery_config
                            ),
                        )
                else:
                    previous_output = upstream_body.get("max_tokens")
                    upstream_body = recovered_body
                    body["max_tokens"] = recovered_body["max_tokens"]
                    router_log(
                        "WARN",
                        "native_context_output_retry "
                        f"provider={provider} model={upstream_model} "
                        f"max_tokens={previous_output}->{recovered_body['max_tokens']}",
                    )
                    write_router_activity(
                        "retry",
                        provider,
                        upstream_model,
                        code=400,
                        reason="context_output_budget",
                        max_tokens=recovered_body["max_tokens"],
                    )
                    # A changed output budget is one semantic recovery attempt,
                    # not another transient retry window after the terminal 400.
                    recovery_config = (
                        {**pcfg, "gateway_retries": 0}
                        if owns_transient_retries(provider)
                        else pcfg
                    )
                    recovery_scope = (
                        request_scope(recovery_config, provider)
                        if owns_transient_retries(provider)
                        else nullcontext()
                    )
                    with recovery_scope:
                        resp = open_with_oauth(
                            oauth_run,
                            headers,
                            lambda attempt_headers: open_final_request(
                                attempt_headers, recovery_config
                            ),
                        )
            stream_idle_timeout = provider_stream_idle_timeout_seconds(pcfg)
            if bool(body.get("stream", stream_enabled)):
                # The idle timeout applies between events; the wait for the
                # first one (a long prefill) is the request timeout.
                set_upstream_stream_read_timeout(resp, first_byte_timeout(
                    provider_request_timeout_seconds(pcfg), stream_idle_timeout))
            status = getattr(resp, "status", 200)
            ctype = resp.headers.get("content-type", "application/json")
            if not local_request:
                self.send_response(status)
                self.send_header("content-type", ctype)
                self.end_headers()
                first_chunk = True
                while chunk := resp.read(65_536):
                    if first_chunk:
                        first_chunk = False
                        if bool(body.get("stream", stream_enabled)):
                            set_upstream_stream_read_timeout(resp, stream_idle_timeout)
                    self.wfile.write(chunk)
                    self.wfile.flush()
                return
            if early_sse is not None and early_sse.started:
                # Single-writer handoff: the heartbeat is joined before the
                # relay writes. Anything but upstream SSE fails closed, since
                # the committed 200 event-stream cannot carry JSON.
                try:
                    if status != 200 or "text/event-stream" not in ctype:
                        raise RuntimeError(
                            "upstream answered non-SSE after semantic compaction started"
                        )
                    early_sse.handoff()
                except BaseException:
                    resp.close()
                    raise
            if stream_enabled and "text/event-stream" in ctype:
                if early_sse is None or not early_sse.started:
                    self.send_response(status)
                    self.send_header("content-type", ctype)
                    self.send_header("cache-control", "no-cache")
                    self.send_header("connection", "close")
                    self.end_headers()
                _rebatch_anthropic_sse_text(
                    self,
                    resp,
                    upstream_model,
                    word_chunking=word_chunking,
                    source_body=client_tool_body(body, client_declared_body) if local_request else body,
                    preserve_thinking=preserves_anthropic_thinking_contract(provider, pcfg),
                    normalize_tool_use=should_normalize_anthropic_stream_tool_use(provider, pcfg),
                    provider=provider,
                    stream_failure_observer=lambda metadata: context_recovery.observe_stream_failure(
                        stream_scope, metadata
                    ),
                    **({"stream_model_observer": lambda native_model: context_recovery.observe_native_model(
                        stream_scope, raw_body.get("model") if isinstance(raw_body, Mapping) else None, native_model
                    )} if stream_scope is not None else {}),
                    on_first_line=lambda: set_upstream_stream_read_timeout(resp, stream_idle_timeout),
                )
            else:
                self.send_response(status)
                self.send_header("content-type", ctype)
                self.end_headers()
                raw_resp = resp.read()
                notice = rate_limit_notice(waited, rpm_used, rpm_limit, bool(pcfg.get("rate_limit_status", False)))
                if "application/json" in ctype:
                    try:
                        payload = json.loads(raw_resp.decode("utf-8", errors="replace"))
                        if isinstance(payload, dict):
                            payload = normalize_response_thinking_for_non_anthropic_provider(provider, pcfg, payload, upstream_model)
                            if local_request:
                                payload = restore_message_tool_names(payload, client_tool_body(body, client_declared_body))
                            payload = append_synthetic_tasklist_to_message(payload, upstream_model, body, "native_json", provider=provider)
                            if notice:
                                payload = prepend_anthropic_text(payload, notice)
                            raw_resp = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
                        router_log(
                            "WARN",
                            "anthropic_response_normalization_skipped "
                            f"provider={provider} model={upstream_model} error={type(exc).__name__}: {exc}",
                        )
                self.wfile.write(raw_resp)
                self.wfile.flush()
                mark_pending_channel_delivery_success(self, "anthropic_json")
            if channel_request:
                # The relay owns disconnect accounting once it took over; a
                # client closing after message_stop is a normal end of stream.
                commit_pending_channel_delivery_cursors(body, self)
        except urllib.error.HTTPError as e:
            err = getattr(e, "ciel_runtime_body", None)
            if err is None:
                err = e.read()
            if local_request:
                context_recovery.observe_failure(provider, pcfg, raw_body, err, "claude", getattr(self, "headers", None))
            committed = early_sse is not None and early_sse.started
            if e.code == 429:
                register_api_key_cooldown(provider, pcfg, key_from_request_headers(headers), e.headers)
                # Failover replays through another provider's headers; after
                # the early SSE commit that would be a second status line.
                if not committed:
                    failover_service(router_log, event_bus.publish)
                    maybe_fail_over(self, provider, status=e.code, headers=e.headers, reason=err)
            event_bus.publish(level="error", category="upstream.error", message=f"upstream HTTP {e.code}", request_id=request_id, provider=provider, model=upstream_model, data={"status": e.code})
            if committed and early_sse is not None:
                mark_pending_channel_delivery_failed(self, f"compaction_upstream_http:{e.code}")
                early_sse.fail(
                    UpstreamFailure.from_http_error(provider, upstream_model, e, err).anthropic_payload()
                )
                return
            self.send_response(e.code)
            self.send_header("content-type", e.headers.get("content-type", "application/json"))
            self.end_headers()
            self.wfile.write(err)
    except FailoverRequested:
        raise
    except Exception as exc:
        if local_request and isinstance(exc, (urllib.error.HTTPError, UpstreamFailure)):
            if isinstance(exc, urllib.error.HTTPError):
                reason = getattr(exc, "ciel_runtime_body", None)
                if reason is None:
                    reason = exc.read()
                    exc.ciel_runtime_body = reason
            else:
                reason = exc.body or exc.message
            context_recovery.observe_failure(provider, pcfg, raw_body, reason, "claude", getattr(self, "headers", None))
        early_committed = early_sse is not None and early_sse.started
        if (
            is_client_disconnect_error(exc)
            or isinstance(exc, UpstreamClientDisconnected)
            or (early_committed and early_sse is not None and early_sse.cancelled())
        ):
            if early_sse is not None:
                # Join the heartbeat; a disconnected client gets no write.
                early_sse.finish()
            if local_request:
                mark_pending_channel_delivery_failed(
                    self, f"client_disconnected:{type(exc).__name__}"
                )
            write_router_activity(
                "cancel",
                provider,
                str(body.get("model") or ""),
                error=type(exc).__name__,
                stream=bool(body.get("stream", True)),
            )
            router_log(
                "WARN",
                f"router_client_disconnected provider={provider} model={body.get('model')} error={type(exc).__name__}: {exc}",
            )
            event_bus.publish(
                level="warning",
                category="router.client_disconnected",
                message=f"client disconnected: {type(exc).__name__}",
                request_id=request_id,
                provider=provider,
                model=str(body.get("model") or ""),
            )
            return
        event_bus.publish(level="error", category="router.error", message=str(exc), request_id=request_id, provider=provider, model=str(body.get("model") or ""), data={"error_type": type(exc).__name__})
        if early_committed and early_sse is not None:
            # The 200 event-stream is committed: one typed SSE error, never a
            # second status line and never a success.
            mark_pending_channel_delivery_failed(
                self, f"compaction_error:{type(exc).__name__}"
            )
            if isinstance(exc, UpstreamFailure):
                payload = exc.anthropic_payload()
            elif isinstance(exc, urllib.error.HTTPError):
                payload = UpstreamFailure.from_http_error(
                    provider, str(body.get("model") or ""), exc
                ).anthropic_payload()
            else:
                payload = {"type": "error", "error": {"type": "api_error", "message": str(exc)}}
            payload = with_transient_retry_note(payload, exc)
            router_log(
                "ERROR",
                "anthropic_route_error_after_compaction_sse "
                f"provider={provider} model={body.get('model')} "
                f"error={type(exc).__name__}: {str(exc)[:300]}",
            )
            early_sse.fail(payload)
            return
        response_status = getattr(self, "_ciel_runtime_response_status", None)
        if isinstance(response_status, int):
            self.close_connection = True
            router_log(
                "ERROR",
                "anthropic_route_error_after_response_started "
                f"provider={provider} model={body.get('model')} "
                f"status={response_status} error={type(exc).__name__}: {exc}",
            )
            return
        failure = exc if isinstance(exc, UpstreamFailure) else None
        if failure is None:
            transport = UpstreamFailure.from_transport_error(
                provider, str(body.get("model") or ""), exc
            )
            failure = transport
        if failure is not None:
            router_log(
                "ERROR",
                f"anthropic_route_error provider={provider} model={body.get('model')} "
                f"status={failure.status_code} "
                f"error={type(exc).__name__}: {str(exc)[:300]}",
            )
            try_write_json(self, with_transient_retry_note(failure.anthropic_payload(), exc), failure.status_code)
            return
        router_log(
            "ERROR",
            f"anthropic_route_error provider={provider} model={body.get('model')} status=500 error={type(exc).__name__}: {str(exc)[:300]}",
        )
        try_write_json(self, with_transient_retry_note({"type": "error", "error": {"type": "api_error", "message": str(exc)}}, exc), 500)
    finally:
        if early_sse is not None:
            early_sse.finish()


class ClaudeRouter:
    name = "claude"
    runtime = "claude-code"
    protocol = "anthropic_messages"
    request_paths = ("/v1/messages", "/v1/messages/count_tokens")
    capabilities = tuple(
        RouterCapability(name, description)
        for name, description in (
            ("auth_forwarding", "Provider/API-key headers are prepared for Anthropic-compatible upstreams."),
            ("sse_stream_proxy", "Anthropic SSE streams are proxied and normalized for Claude Code."),
            ("channel_context_injection", "Pending external channel messages are injected before upstream calls."),
            ("pending_delivery_ack", "Injected channel cursors are committed after successful delivery."),
            ("request_observability", "Requests are traced and published to the runtime event bus."),
            ("upstream_error_mapping", "Upstream HTTP and client disconnect errors are mapped for the runtime."),
            ("token_count", "Claude Code token-count requests are handled locally."),
            ("tool_choice_short_circuit", "Runtime management tool choices can be handled locally."),
        )
    )

    def __init__(
        self,
        *,
        services: ClaudeRouterServices | None = None,
        handle_count_tokens_post: Callable[[Any, str, dict[str, Any], dict[str, Any]], None] | None = None,
        handle_messages_post: Callable[[Any, dict[str, Any], str, dict[str, Any], str, dict[str, Any]], None] | None = None,
    ) -> None:
        if services is not None:
            self._handle_count_tokens_post = (
                lambda handler, provider, pcfg, body: handle_claude_count_tokens_post(
                    services,
                    handler,
                    provider,
                    pcfg,
                    body,
                )
            )
            self._handle_messages_post = (
                lambda handler, cfg, provider, pcfg, path, body: handle_claude_messages_post(
                    services,
                    handler,
                    cfg,
                    provider,
                    pcfg,
                    path,
                    body,
                )
            )
            return
        if handle_count_tokens_post is None or handle_messages_post is None:
            raise TypeError("ClaudeRouter requires services or both post handlers")
        self._handle_count_tokens_post = handle_count_tokens_post
        self._handle_messages_post = handle_messages_post

    def can_handle_get(self, path: str, provider: str, pcfg: dict[str, Any]) -> bool:
        del path, provider, pcfg
        return False

    def handle_get(self, handler: Any, path: str, provider: str, pcfg: dict[str, Any]) -> bool:
        del handler, path, provider, pcfg
        return False

    def can_handle_post(self, path: str, provider: str, pcfg: dict[str, Any]) -> bool:
        del provider, pcfg
        return path in self.request_paths

    def handle_post(
        self,
        handler: Any,
        cfg: dict[str, Any],
        provider: str,
        pcfg: dict[str, Any],
        path: str,
        body: dict[str, Any],
    ) -> bool:
        if path == "/v1/messages/count_tokens":
            self._handle_count_tokens_post(handler, provider, pcfg, body)
            return True
        if path == "/v1/messages":
            self._handle_messages_post(handler, cfg, provider, pcfg, path, body)
            return True
        return False


assert all(any(capability.name == required for capability in ClaudeRouter.capabilities) for required in COMMON_RUNTIME_ROUTER_CAPABILITIES)


__all__ = [
    "ClaudeRouter",
    "ClaudeRouterContextRecovery",
    "ClaudeRouterCore",
    "ClaudeRouterCountTokens",
    "ClaudeRouterDelivery",
    "ClaudeRouterNativeNormalization",
    "ClaudeRouterPipeline",
    "ClaudeRouterResponse",
    "ClaudeRouterRouting",
    "ClaudeRouterServices",
    "ClaudeRouterShortcuts",
    "ClaudeRouterTransport",
    "handle_claude_count_tokens_post",
    "handle_claude_messages_post",
]
