from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .protocols.anthropic_content import project_tool_references


@dataclass(frozen=True, slots=True)
class ProviderWireServices:
    normalize_model_id: Callable[..., Any]
    openai_chat_reasoning_passback_enabled_for_body: Callable[..., Any]
    preserves_anthropic_thinking_contract: Callable[..., Any]
    provider_supports_tool_choice: Callable[..., Any]
    resolve_requested_model: Callable[..., Any]
    select_provider_protocol: Callable[..., Any]
    forwards_anthropic_thinking_control: Callable[..., bool]


def resolve_provider_wire_profile(provider: str, pcfg: dict[str, Any], body: dict[str, Any] | None = None,
    *,
    services: ProviderWireServices,
) -> dict[str, str]:
    """Return the active provider/base-url wire profile for this request.

    The same model id can travel through different protocol adapters depending
    on provider and base URL. Keep this provider-scoped; model metadata only
    supplies limits and hints.
    """

    normalize_model_id = services.normalize_model_id
    openai_chat_reasoning_passback_enabled_for_body = services.openai_chat_reasoning_passback_enabled_for_body
    preserves_anthropic_thinking_contract = services.preserves_anthropic_thinking_contract
    provider_supports_tool_choice = services.provider_supports_tool_choice
    resolve_requested_model = services.resolve_requested_model
    select_provider_protocol = services.select_provider_protocol
    request_model = str((body or {}).get("model") or pcfg.get("current_model") or "")
    try:
        model = resolve_requested_model(provider, pcfg, request_model)
    except Exception:
        model = normalize_model_id(provider, request_model)

    selected_protocol = select_provider_protocol(provider, pcfg, "anthropic_messages", model)
    upstream_format = str(selected_protocol).replace("_", "-")
    endpoint_family = upstream_format

    if preserves_anthropic_thinking_contract(provider, pcfg):
        thinking_policy = "preserve"
    elif upstream_format == "anthropic-messages" and services.forwards_anthropic_thinking_control(provider, pcfg, body or {}):
        thinking_policy = "forward-control"
    elif (
        upstream_format == "openai-chat"
        and body is not None
        and openai_chat_reasoning_passback_enabled_for_body(provider, pcfg, body)
    ):
        thinking_policy = "openai-reasoning-passback"
    else:
        thinking_policy = "strip"

    return {
        "provider": provider,
        "model": model,
        "endpoint_family": endpoint_family,
        "upstream_format": upstream_format,
        "thinking_policy": thinking_policy,
        "tool_choice_policy": "forward" if provider_supports_tool_choice(provider, pcfg, body or {}) else "strip",
        "metadata_policy": "strip-internal-upstream-only",
    }


@dataclass(frozen=True, slots=True)
class ProviderRequestServices:
    apply_provider_adapter_request_policy: Callable[..., Any]
    normalize_anthropic_system_role_messages: Callable[..., Any]
    normalize_anthropic_tool_turns_for_provider: Callable[..., Any]
    normalize_thinking_for_non_anthropic_provider: Callable[..., Any]
    normalize_tool_choice_for_provider: Callable[..., Any]
    provider_wire_profile: Callable[..., Any]
    sanitize_assistant_pseudo_tool_text_history: Callable[..., Any]
    sanitize_invalid_anthropic_tool_history: Callable[..., Any]
    accepts_anthropic_tool_reference: Callable[[str, dict[str, Any]], bool] = lambda provider, pcfg: True
    log: Callable[[str, str], Any] = lambda level, message: None


def normalize_provider_request(provider: str, pcfg: dict[str, Any], body: dict[str, Any],
    *,
    services: ProviderRequestServices,
) -> dict[str, Any]:
    """Normalize a Claude Code /v1/messages request for the active provider wire profile."""

    apply_provider_adapter_request_policy = services.apply_provider_adapter_request_policy
    normalize_anthropic_system_role_messages = services.normalize_anthropic_system_role_messages
    normalize_anthropic_tool_turns_for_provider = services.normalize_anthropic_tool_turns_for_provider
    normalize_thinking_for_non_anthropic_provider = services.normalize_thinking_for_non_anthropic_provider
    normalize_tool_choice_for_provider = services.normalize_tool_choice_for_provider
    provider_wire_profile = services.provider_wire_profile
    sanitize_assistant_pseudo_tool_text_history = services.sanitize_assistant_pseudo_tool_text_history
    sanitize_invalid_anthropic_tool_history = services.sanitize_invalid_anthropic_tool_history
    profile = provider_wire_profile(provider, pcfg, body)
    out = normalize_thinking_for_non_anthropic_provider(provider, pcfg, body)
    selected_protocol = str(profile.get("upstream_format") or "").replace("-", "_")
    out = apply_provider_adapter_request_policy(
        provider,
        pcfg,
        out,
        selected_protocol or None,
    )
    out = normalize_tool_choice_for_provider(provider, pcfg, out)
    out = sanitize_invalid_anthropic_tool_history(out)
    out = sanitize_assistant_pseudo_tool_text_history(out)
    out = normalize_anthropic_tool_turns_for_provider(provider, pcfg, out)
    if profile.get("upstream_format") == "anthropic-messages":
        out = normalize_anthropic_system_role_messages(provider, pcfg, out)
        if not services.accepts_anthropic_tool_reference(provider, pcfg):
            out, projected = project_tool_references(out)
            if projected:
                services.log(
                    "INFO",
                    f"projected tool_reference parts as tool names for provider={provider} parts={projected}",
                )
    return out


__all__ = ["ProviderRequestServices", "ProviderWireServices", "normalize_provider_request", "resolve_provider_wire_profile"]
