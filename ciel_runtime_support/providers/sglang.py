"""SGLang provider adapter.

SGLang (sgl-project/sglang) serves one loaded model behind an Anthropic Messages
endpoint (``/v1/messages``, registered on every server without a flag), OpenAI
Chat Completions and ``/v1/models``, whose card carries ``max_model_len``.
The server checks ``--api-key`` only as ``Authorization: Bearer`` and accepts any
key when it runs without one (docs.sglang.io, Anthropic-Compatible API).
"""

from dataclasses import dataclass, field, replace
from typing import Any, Literal, Mapping

from ..architecture import (
    ProviderCapabilities,
    ProviderConfig,
    ProviderContextPolicy,
    ProviderStatusPolicy,
)
from .base import OpenAICompatibleProviderAdapter, explicit_chat_effort, provider_configuration
from .constants import DEFAULT_REQUEST_TIMEOUT_MS, PROVIDER_DEFAULT_BASE_URLS


@dataclass(frozen=True)
class SglangProviderAdapter(OpenAICompatibleProviderAdapter):
    name: str = "sglang"
    base_url: str = PROVIDER_DEFAULT_BASE_URLS["sglang"]
    configuration_defaults_value: dict = field(
        default_factory=lambda: provider_configuration(
            "",
            native_compat=True,
            context_window=32768,
            max_output_tokens=4096,
            temperature=0.7,
            top_p=0.8,
            context_reserve_tokens=1024,
            request_timeout_ms=DEFAULT_REQUEST_TIMEOUT_MS,
            stream_enabled=True,
            stream_word_chunking=False,
        )
    )
    # SGLang reads only the bearer header; a server without --api-key accepts
    # any value, so a placeholder keeps clients that require one working.
    include_x_api_key: bool = False
    send_placeholder_key: bool = True
    capabilities_value: ProviderCapabilities = field(
        default_factory=lambda: ProviderCapabilities(
            upstream_protocol="openai_chat", local=True,
            forwards_anthropic_thinking_control=True,
            # Its Messages endpoint answers a tool_reference part with 400
            # "unsupported content part type" (router log, 2026-12-17/18).
            accepts_anthropic_tool_reference=False,
        )
    )

    def openai_reasoning_effort(
        self, config: ProviderConfig, model: str, request: Mapping[str, Any]
    ) -> str | None:
        del config, model
        return explicit_chat_effort(request)

    def requires_catalog_model_selection(self, config: ProviderConfig) -> bool:
        del config
        return True

    def anthropic_system_role_strategy(
        self, config: ProviderConfig
    ) -> Literal["hoist_top_level"]:
        # SGLang renders the model's own chat template; templates such as
        # Qwen's reject a system message after the first turn.
        del config
        return "hoist_top_level"

    def context_policy(self, config: ProviderConfig) -> ProviderContextPolicy:
        del config
        return ProviderContextPolicy(
            capacity_strategy="remote_first",
            settings_strategy="standard",
            status_capacity_strategy="openai_budget",
        )

    def status_policy(self, config: ProviderConfig) -> ProviderStatusPolicy:
        return replace(
            super().status_policy(config),
            unreachable_hint=(
                "Start the SGLang server (sglang serve / python -m sglang.launch_server, "
                "default port 30000) and set its root URL as the Base URL."
            ),
        )


__all__ = ["SglangProviderAdapter"]
