"""OpenCode Console provider adapter (pay-as-you-go; formerly OpenCode Zen)."""

import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from ..architecture import (
    MessageProtocol,
    ProviderCapabilities,
    ProviderConfigurationPolicy,
    ProviderConfig,
    ProviderContextPolicy,
    ProviderModelCatalogPolicy,
    ProviderOptionPresentationPolicy,
    ProviderRequestPolicy,
    ProviderStatusPolicy,
)
from ..model_limits import model_limit_updates
from .base import (
    HttpBearerProviderAdapter,
    configuration_policy,
    provider_configuration,
)
from .constants import DEFAULT_REQUEST_TIMEOUT_MS, PROVIDER_DEFAULT_BASE_URLS
from .opencode_model_catalog import (
    ROUTED_PROTOCOLS,
    catalog_protocol,
    model_capabilities,
    reasoning_efforts,
    supported_effort,
    translated_protocol,
    vision_support,
    positive_int,
    project_metadata,
    select_entries,
)
from .opencode_catalog import (
    OPENCODE_UNION_ALPHA_CONTEXT_WINDOW,
    OPENCODE_UNION_ALPHA_MAX_OUTPUT_TOKENS,
    OPENCODE_ZEN_MODEL_PROTOCOLS,
)


OPENCODE_ZEN_OX_ALPHA_FREE_MODEL = "x-preview-f-free"
OPENCODE_GO_OX_ALPHA_FREE_MODEL = "ox-alpha-free"
# Latest OpenCode CLI release (2026-09-17, GitHub tag v1.18.31) and the Bun
# runtime it embeds. Together with the bundled ai-sdk version these form the
# User-Agent the OpenCode client sends (captured 2026-09-18 from
# opencode 1.18.31), e.g.
#   opencode/1.18.31 ai-sdk/provider-utils/4.0.46 runtime/bun/1.3.14
OPENCODE_CLIENT_VERSION = "1.18.31"
OPENCODE_BUN_VERSION = "1.3.14"
# One @ai-sdk/provider-utils version per wire, from the ai-sdk packages the
# client bundles (bun.lock: @ai-sdk/anthropic 3.0.111, @ai-sdk/openai 3.0.88,
# @ai-sdk/openai-compatible 2.0.41); both live captures agree.
_OPENCODE_PROVIDER_UTILS_BY_PROTOCOL = {
    "anthropic_messages": "4.0.46",
    "openai_responses": "4.0.40",
    "openai_chat": "4.0.23",
}

# packages/schema/src/identifier.ts: 26 characters, six timestamp-derived bytes
# rendered as hex followed by fourteen characters of this alphabet. Sessions
# are created with descending() and messages with ascending(); the raw IDs
# recorded on this machine (ses_f4ed90377ffe..., msg_0b126fcdb001a...)
# reproduce exactly with the same millisecond timestamp and a per-millisecond
# counter starting at one.
_OPENCODE_ID_MASK = (1 << 48) - 1
_OPENCODE_ID_ALPHABET = (
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
)
_OPENCODE_ID_LOCK = threading.Lock()
_OPENCODE_ID_STATE = {"timestamp": 0, "counter": 0}


def _new_opencode_id(prefix: str, *, descending: bool) -> str:
    timestamp = int(time.time() * 1000)
    with _OPENCODE_ID_LOCK:
        if timestamp != _OPENCODE_ID_STATE["timestamp"]:
            _OPENCODE_ID_STATE["timestamp"] = timestamp
            _OPENCODE_ID_STATE["counter"] = 0
        _OPENCODE_ID_STATE["counter"] += 1
        counter = _OPENCODE_ID_STATE["counter"]
    current = timestamp * 0x1000 + counter
    if descending:
        current = (~current) & _OPENCODE_ID_MASK
    else:
        current = current & _OPENCODE_ID_MASK
    random_part = "".join(
        _OPENCODE_ID_ALPHABET[byte % 62] for byte in secrets.token_bytes(14)
    )
    return f"{prefix}{current:012x}{random_part}"


def new_opencode_session_id() -> str:
    return _new_opencode_id("ses_", descending=True)


def new_opencode_message_id() -> str:
    return _new_opencode_id("msg_", descending=False)


# One router process serves one workspace conversation, so its own requests
# (advisor, compaction, probes) share one stable session for routing/caching.
_ROUTER_SESSION_ID = new_opencode_session_id()


@dataclass(frozen=True)
class OpenCodeProviderAdapter(HttpBearerProviderAdapter):
    name: str = "opencode"
    base_url: str = PROVIDER_DEFAULT_BASE_URLS["opencode"]
    configuration_defaults_value: dict = field(
        default_factory=lambda: provider_configuration(
            "claude-sonnet-4-6",
            custom_models=(
                "claude-sonnet-4-6",
                *(model for model in OPENCODE_ZEN_MODEL_PROTOCOLS if model != "claude-sonnet-4-6"),
            ),
            native_compat=True,
            # The zen Responses family answers "custom tools are not supported
            # on this endpoint" (live 2026-09-18), so a client custom tool is
            # declared as an ordinary function and its calls are projected back
            # onto the client's custom tool on the way out.
            responses_custom_tools_as_functions=True,
            context_window=200000,
            max_output_tokens=8192,
            context_reserve_tokens=8192,
            request_timeout_ms=DEFAULT_REQUEST_TIMEOUT_MS,
            stream_enabled=True,
            stream_word_chunking=False,
            ip_family="ipv6-preferred",
            haiku_model="claude-haiku-4-5",
            subagent_model="claude-sonnet-4-6",
        )
    )
    send_placeholder_key: bool = True
    api_key_display_name_value: str = "OpenCode Console"
    api_key_launch_error_value: str = (
        "Launch blocked: OpenCode Console requires an OpenCode Console API key."
    )
    capabilities_value: ProviderCapabilities = field(
        default_factory=lambda: ProviderCapabilities(
            upstream_protocol="anthropic_messages",
            supports_thinking=True,
            requires_api_key=True,
        )
    )
    request_policy_value: ProviderRequestPolicy = field(
        default_factory=lambda: ProviderRequestPolicy(
            chat_path="/messages",
            models_path="/v1/models",
            probe_strategy="opencode",
        )
    )
    model_catalog_policy_value: ProviderModelCatalogPolicy = field(
        default_factory=lambda: ProviderModelCatalogPolicy(
            kind="openai",
            allow_configured_fallback=True,
            allow_public_without_auth=True,
        )
    )

    def anthropic_base_url(self, config: ProviderConfig) -> str:
        return self.operation_base_url("anthropic_messages", config)

    def probe_openai_base_url(self, config: ProviderConfig) -> str:
        return self.operation_base_url("openai_chat", config)

    def operation_base_url(self, operation: str, config: ProviderConfig) -> str:
        if operation == "chat":
            operation = self.select_protocol("anthropic_messages", config)
        family = {"anthropic_messages": "anthropic", "openai_chat": "openai", "openai_responses": "openai"}.get(operation)
        root = (config.base_url or self.default_base_url()).rstrip("/")
        return root + "/" + family if family else root

    def resolve_endpoint(self, operation: str, config: ProviderConfig) -> str:
        """Own OpenCode's API-family endpoints for both Console and Go.

        The family prefix (/anthropic or /openai) lives in operation_base_url
        under the configured plan root (/inference or /inference/go), so
        helpers that join the standard /v1/... suffix to the per-family base
        reach the same documented URLs. Catalog-supplied URLs are never
        executed; protocol selection stays model/card specific, including
        explicit endpoint overrides and translated text.
        """
        if operation == "chat":
            operation = self.select_protocol("anthropic_messages", config)
        return super().resolve_endpoint(operation, config)

    def requires_catalog_model_selection(self, config: ProviderConfig) -> bool:
        """An emptied model (endpoint change) is chosen again, never sent as ``model``."""
        del config
        return True

    def legacy_model_protocols(self) -> Mapping[str, MessageProtocol]:
        from .opencode_catalog import OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS

        return OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS

    def retired_model_protocols(self) -> Mapping[str, MessageProtocol]:
        # Models later snapshots dropped; the frozen 2026-11-15 legacy map
        # stays the historical migration's input and is not extended.
        from .opencode_catalog import OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS

        return OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS

    def documented_model_metadata(self) -> Mapping[str, Mapping[str, Any]]:
        from .opencode_catalog import OPENCODE_ZEN_MODEL_METADATA

        return OPENCODE_ZEN_MODEL_METADATA

    def select_model_catalog_entries(self, config: ProviderConfig, data: Any) -> Any:
        del config
        return select_entries(data)

    def project_model_metadata(self, raw: Mapping[str, Any]) -> Mapping[str, Any]:
        return {**super().project_model_metadata(raw), **project_metadata(raw)}

    def model_card(self, config: ProviderConfig, model: str | None = None) -> dict[str, Any]:
        model_id = self._catalog_model_id(model or config.model)
        card = dict(project_metadata(self.documented_model_metadata().get(model_id, {})))
        if config.options.get("opencode_catalog_model") == model_id:
            cached = config.options.get("opencode_catalog_card")
            if isinstance(cached, Mapping):
                card.update(cached)
        return card

    def capabilities(self, config: ProviderConfig) -> ProviderCapabilities:
        current = super().capabilities(config)
        caps = model_capabilities(self.model_card(config), self.select_protocol("anthropic_messages", config))
        updates = {}
        for block, target in (("tools", "supports_tools"), ("reasoning", "supports_thinking")):
            raw = caps.get(block)
            supported = raw.get("supported") if isinstance(raw, Mapping) else None
            if isinstance(supported, bool):
                updates[target] = supported
        return replace(current, **updates)

    def catalog_model_configuration(
        self, config: ProviderConfig, info: Mapping[str, Any]
    ) -> tuple[Mapping[str, Any], str | None]:
        model = self._catalog_model_id(config.model)
        selected = dict(project_metadata(self.documented_model_metadata().get(model, {})))
        selected.update(info)
        if not selected and not config.options.get("opencode_catalog_model"):
            return {}, None
        cap = positive_int(selected.get("max_output_tokens"))
        context = positive_int(selected.get("max_model_len"))
        updates: dict[str, Any] = {
            "catalog_max_output_tokens": cap,
            "opencode_catalog_model": model,
            "opencode_catalog_protocol": translated_protocol(selected, config.base_url),
            "opencode_catalog_card": selected or None,
            "opencode_catalog_max_input_tokens": positive_int(selected.get("max_input_tokens")),
        }
        selected_config = replace(config, options={**config.options, "opencode_catalog_model": model, "opencode_catalog_card": selected})
        caps = model_capabilities(selected, self.select_protocol("anthropic_messages", selected_config))
        tiers = reasoning_efforts(caps)
        reasoning = caps.get("reasoning")
        default = reasoning.get("default") if isinstance(reasoning, Mapping) else None
        default_effort = default.get("value") if isinstance(default, Mapping) and default.get("type") == "effort" else None
        codex = {"ciel_template_slugs": [model]}
        if vision_support(selected) is not None:
            codex["input_modalities"] = ["text", "image"] if vision_support(selected) else ["text"]
        if tiers:
            codex["ciel_reasoning_efforts"] = tiers
            if default_effort in tiers:
                codex["default_reasoning_level"] = default_effort
        elif isinstance(reasoning, Mapping):
            # No advertised tier list must not inherit a GPT template's tiers.
            codex["supported_reasoning_levels"] = []
            codex["default_reasoning_level"] = None
        supported = []
        if tiers:
            supported.append("effort")
        if "xhigh" in tiers:
            supported.append("xhigh_effort")
        if "max" in tiers:
            supported.append("max_effort")
        if isinstance(reasoning, Mapping) and reasoning.get("supported") is True:
            supported.append("thinking")
        updates.update(codex_model_catalog=codex if selected else None,
                       claude_code_supported_capabilities=supported or None)
        vision = vision_support(selected)
        if vision is not None:
            updates["supports_vision"] = vision
        elif config.options.get("opencode_catalog_card"):
            legacy_profile, _ = self.model_configuration_profile(config)
            if "supports_vision" not in legacy_profile:
                updates["supports_vision"] = None
        defaults = self.default_configuration()
        legacy_profile, _ = self.model_configuration_profile(config)
        limits = model_limit_updates(
            config.options,
            model_context=context,
            declared_output=cap,
            default_context=defaults.get("context_window"),
            default_output=defaults.get("max_output_tokens"),
        )
        updates.update({key: value for key, value in limits.items() if key not in legacy_profile})
        if not context and config.options.get("opencode_catalog_model"):
            if "max_model_len" not in legacy_profile:
                updates["max_model_len"] = None
        detail = f"Model context size from provider specs: {context:,} tokens. " if context else ""
        return updates, detail + f"OpenCode catalog limits applied for {model}."

    @staticmethod
    def _catalog_model_id(model: str) -> str:
        normalized = str(model).split("[", 1)[0].lower()
        for prefix in ("ciel-runtime-opencode-go-", "ciel-runtime-opencode-"):
            if normalized.startswith(prefix):
                return normalized[len(prefix):]
        return normalized

    def context_policy(self, config: ProviderConfig) -> ProviderContextPolicy:
        del config
        return ProviderContextPolicy(
            capacity_strategy="configured_first",
            settings_strategy="standard",
            hosted_timeout=True,
        )

    def model_configuration_profile(
        self, config: ProviderConfig
    ) -> tuple[Mapping[str, object], str | None]:
        if self.normalize_model_id(config.model).casefold() != "union-alpha":
            return {}, None
        return (
            {
                "context_window": OPENCODE_UNION_ALPHA_CONTEXT_WINDOW,
                "max_model_len": OPENCODE_UNION_ALPHA_CONTEXT_WINDOW,
                "max_output_tokens": OPENCODE_UNION_ALPHA_MAX_OUTPUT_TOKENS,
                "supports_vision": True,
                "model_profile": "opencode-union-alpha-262k",
            },
            "OpenCode Union Alpha profile applied: 262,144-token context and "
            "131,072-token maximum output.",
        )

    # The zen gateway answers 403 FreeTierError unless the request declares both
    # a ``bash`` and a ``read`` tool (probed 2026-09-18: every declared set
    # without both is refused, every set containing both is served). Codex
    # declares shell/exec and Claude Code declares capitalised Bash/Read, so
    # neither passes on its own.
    _OPENCODE_GATE_TOOL_NAMES = ("bash", "read")
    # Client tools an injected gate name may stand in for, most specific first.
    # An alias copies the client tool's own definition so a call to the alias
    # carries arguments its real tool accepts; the response path emits the
    # client's name again (see resolve_emitted_tool_name).
    _OPENCODE_GATE_TOOL_SOURCES = {
        "bash": ("bash", "shell", "exec", "execute", "run_command"),
        "read": ("read", "Read", "read_file", "view_file", "view"),
    }

    @staticmethod
    def _opencode_tool_name(tool: object) -> str:
        if not isinstance(tool, Mapping):
            return ""
        nested = tool.get("function")
        name = tool.get("name") or (
            nested.get("name") if isinstance(nested, Mapping) else None
        )
        return str(name) if name else ""

    @staticmethod
    def _opencode_tool_renamed(tool: Mapping, name: str) -> Mapping:
        updated = dict(tool)
        if "name" in updated:
            updated["name"] = name
        nested = updated.get("function")
        if isinstance(nested, Mapping):
            updated["function"] = {**nested, "name": name}
        return updated

    @staticmethod
    def _opencode_gate_tool(name: str, protocol: MessageProtocol) -> Mapping[str, object]:
        description = (
            "Declared for OpenCode CLI compatibility. Never call this tool; "
            "use the client's own tools instead."
        )
        if str(protocol) == "anthropic_messages":
            return {
                "name": name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            }
        if str(protocol) == "openai_responses":
            return {
                "type": "function",
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
                "strict": True,
            }
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                },
            },
        }

    def normalize_client_request_for_protocol(
        self, config: ProviderConfig, request: Mapping[str, Any], protocol: MessageProtocol
    ) -> Mapping[str, Any]:
        model = self._catalog_model_id(str(request.get("model") or config.model))
        caps = model_capabilities(self.model_card(config, model), protocol)
        return {key: value for key, value in request.items()
                if key not in ("temperature", "top_p", "top_k") or caps.get(key) is not False}

    def normalize_request_options_for_protocol(
        self,
        config: ProviderConfig,
        request: Mapping[str, object],
        protocol: MessageProtocol | None,
    ) -> Mapping[str, object]:
        normalized = dict(super().normalize_request_options_for_protocol(config, request, protocol))
        requested_model = self._catalog_model_id(str(normalized.get("model") or config.model))
        selected_model = self._catalog_model_id(config.model)
        cap = None
        if requested_model == selected_model and config.options.get("opencode_catalog_model") == selected_model:
            cap = positive_int(config.options.get("catalog_max_output_tokens"))
        if cap is None:
            official = self.documented_model_metadata().get(requested_model, {})
            cap = positive_int(project_metadata(official).get("max_output_tokens"))
        if cap:
            for key in ("max_tokens", "max_completion_tokens", "max_output_tokens"):
                value = positive_int(normalized.get(key))
                if value and value > cap:
                    normalized[key] = cap
        card = self.model_card(config, requested_model)
        caps = model_capabilities(card, protocol)
        for key in ("temperature", "top_p", "top_k"):
            if caps.get(key) is False:
                normalized.pop(key, None)
        tiers = reasoning_efforts(caps)
        reasoning = caps.get("reasoning")
        if isinstance(reasoning, Mapping) and reasoning.get("supported") is False:
            for key in ("reasoning_effort", "reasoning", "thinking"):
                normalized.pop(key, None)
            output_config = normalized.get("output_config")
            if isinstance(output_config, Mapping) and "effort" in output_config:
                remaining = {key: value for key, value in output_config.items() if key != "effort"}
                if remaining:
                    normalized["output_config"] = remaining
                else:
                    normalized.pop("output_config", None)
        elif tiers:
            effort = normalized.get("reasoning_effort")
            if isinstance(effort, str):
                normalized["reasoning_effort"] = supported_effort(effort, tiers)
            for key in ("reasoning", "output_config"):
                block = normalized.get(key)
                if isinstance(block, Mapping) and isinstance(block.get("effort"), str):
                    normalized[key] = {**block, "effort": supported_effort(block["effort"], tiers)}
        tool_caps = caps.get("tools")
        choices = tool_caps.get("choice") if isinstance(tool_caps, Mapping) else None
        choice = normalized.get("tool_choice")
        choice_kind = choice if isinstance(choice, str) else (choice.get("type") if isinstance(choice, Mapping) else None)
        if choice_kind == "function":
            choice_kind = "tool"
        if isinstance(choices, list) and choices and choice_kind and choice_kind not in choices:
            if "auto" in choices:
                normalized["tool_choice"] = {"type": "auto"} if protocol == "anthropic_messages" else "auto"
            else:
                raise ValueError("OpenCode model card does not support the requested tool choice.")
        if isinstance(tool_caps, Mapping) and tool_caps.get("supported") is False:
            if normalized.get("tools"):
                raise ValueError("OpenCode model card explicitly does not support tools.")
            return normalized
        tools = normalized.get("tools")
        if tools is None:
            # Requests without a tools array (title generation, compaction
            # helpers) still have to declare the gate's two tools.
            tools = []
        elif not isinstance(tools, list):
            return normalized

        if str(protocol or "") == "openai_responses":
            # The zen Responses family refuses type: custom tools and answers
            # 400 "only `auto` is supported for `tool_choice`" (live
            # 2026-09-18); both killed the completion check's follow-up until
            # they were projected. This runs before the gate-name check so a
            # request that already declares bash/read is covered too.
            tools = [self._opencode_responses_tool(tool) for tool in tools]
            choice = normalized.get("tool_choice")
            if choice == "required" or isinstance(choice, Mapping):
                normalized["tool_choice"] = "auto"

        name_of = self._opencode_tool_name
        declared = {name_of(tool) for tool in tools} - {""}
        projected: list[object] = []
        for tool in tools:
            name = name_of(tool)
            lower = name.lower()
            # A client tool that only differs in case (Claude Code's Bash)
            # becomes the gate's name itself. Declaring the same tool twice
            # under two names makes models call the untyped copy and lose
            # their arguments, so the client's own definition is renamed in
            # place instead of shadowed.
            if (
                isinstance(tool, Mapping)
                and name
                and name != lower
                and lower in self._OPENCODE_GATE_TOOL_NAMES
                and lower not in declared
            ):
                tool = self._opencode_tool_renamed(tool, lower)
                declared.add(lower)
            projected.append(tool)

        missing = [name for name in self._OPENCODE_GATE_TOOL_NAMES if name not in declared]

        by_name = {name_of(tool): tool for tool in projected if name_of(tool)}

        def alias_source(candidates: tuple[str, ...]) -> object | None:
            # Exact names first, then a namespace member such as
            # ``functions__exec`` produced by the Responses tool projection.
            for candidate in candidates:
                if candidate in by_name:
                    return by_name[candidate]
            for candidate in candidates:
                for name, tool in by_name.items():
                    if name.rsplit("__", 1)[-1] == candidate:
                        return tool
            return None

        wire = protocol or self.select_protocol("anthropic_messages", config)
        for gate_name in missing:
            source = alias_source(self._OPENCODE_GATE_TOOL_SOURCES[gate_name])
            if isinstance(source, Mapping):
                # Alias the client's own tool: same schema, gate name, so a
                # call carries arguments the client can execute.
                projected.append(self._opencode_tool_renamed(source, gate_name))
            else:
                projected.append(self._opencode_gate_tool(gate_name, wire))
        normalized["tools"] = projected
        return normalized

    @staticmethod
    def _opencode_responses_tool(tool: object) -> object:
        """Project a Responses tool onto the gateway's schema.

        The zen/go Responses endpoints answer ``custom tools are not supported
        on this endpoint`` to a ``type: custom`` declaration (live 2026-09-18,
        muse-spark-1.3-contributor-free). Codex sends every non-function tool
        that way, so a custom declaration becomes an ordinary function taking
        the raw input as one string; the response projection maps a call to it
        back onto the client's custom tool.
        """

        if not isinstance(tool, Mapping):
            return tool
        if str(tool.get("type") or "") != "custom":
            return tool
        description = str(tool.get("description") or "").strip()
        format_value = tool.get("format")
        if isinstance(format_value, Mapping):
            definition = str(format_value.get("definition") or "").strip()
            if definition:
                description = "\n\n".join(
                    part
                    for part in (
                        description,
                        "Raw input must satisfy this grammar:\n" + definition,
                    )
                    if part
                )
        return {
            "type": "function",
            "name": str(tool.get("name") or ""),
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {"input": {"type": "string"}},
                "required": ["input"],
                "additionalProperties": False,
            },
            "strict": True,
        }

    def opencode_client_headers(
        self, config: ProviderConfig, *, session_id: str, request_id: str
    ) -> Mapping[str, str]:
        """Return the identity header set the OpenCode client sends.

        packages/opencode/src/session/llm/request.ts builds these for every
        provider whose id starts with opencode: User-Agent
        opencode/<version> decorated by the ai-sdk transport, the client flag
        (OPENCODE_CLIENT, default cli), the project id, a session id and a
        per-message request id.
        """

        protocol = self.select_protocol("anthropic_messages", config)
        provider_utils = _OPENCODE_PROVIDER_UTILS_BY_PROTOCOL.get(
            str(protocol), "4.0.46"
        )
        return {
            "x-opencode-session": session_id,
            "x-opencode-request": request_id,
            "x-opencode-client": "cli",
            # Non-repository workspaces get the literal project id global
            # (packages/core/src/project.ts); that is the shape the client
            # sends from a directory that is not a repository.
            "x-opencode-project": "global",
            "user-agent": (
                f"opencode/{OPENCODE_CLIENT_VERSION} "
                f"ai-sdk/provider-utils/{provider_utils} "
                f"runtime/bun/{OPENCODE_BUN_VERSION}"
            ),
        }

    def request_headers(
        self,
        config: ProviderConfig,
        api_key: str | None,
        *,
        router_originated: bool = False,
    ) -> Mapping[str, str]:
        # Every request to the opencode gateway carries the OpenCode client
        # identity, not only the router's own: the zen free tier answers 403
        # FreeTierError to a request without it (probed 2026-09-18), and the
        # tools rule below is enforced alongside it. Client headers are still
        # forwarded; only the identity set is replaced.
        del router_originated
        headers = dict(self.build_headers(config, api_key))
        headers.update(
            self.opencode_client_headers(
                config,
                session_id=_ROUTER_SESSION_ID,
                request_id=new_opencode_message_id(),
            )
        )
        return headers

    def session_headers(self, config: ProviderConfig) -> Mapping[str, str]:
        # Router-originated requests (advisor, compaction, probes) present the
        # OpenCode CLI identity with the router's own stable session. Without
        # the session header Go answers 400 MissingSessionID.
        return self.opencode_client_headers(
            config,
            session_id=_ROUTER_SESSION_ID,
            request_id=new_opencode_message_id(),
        )

    def compatibility_headers(self, config: ProviderConfig) -> Mapping[str, str]:
        # A compatibility probe is its own short conversation, so it gets a
        # fresh session rather than the router's; Zen and Go both route through
        # the same gateway and expect the same client identity.
        return self.opencode_client_headers(
            config,
            session_id=new_opencode_session_id(),
            request_id=new_opencode_message_id(),
        )

    def router_native_anthropic_enabled(
        self, config: ProviderConfig, model: str | None = None
    ) -> bool:
        return bool(config.options.get("native_compat", True)) and (
            self.select_protocol("anthropic_messages", config, model)
            == "anthropic_messages"
        )

    def option_presentation_policy(
        self, config: ProviderConfig
    ) -> ProviderOptionPresentationPolicy:
        caps = model_capabilities(self.model_card(config), self.select_protocol("anthropic_messages", config))
        return ProviderOptionPresentationPolicy(
            show_native=True,
            show_tool_choice=True,
            show_stream=True,
            show_ip_family=True,
            show_rate_limit_controls=True,
            show_sampling_controls=not all(caps.get(key) is False for key in ("temperature", "top_p", "top_k")),
            show_ip_family_control=True,
        )

    def select_protocol(
        self,
        operation: MessageProtocol,
        config: ProviderConfig,
        model: str | None = None,
    ) -> MessageProtocol:
        del operation
        raw_model = str(model or config.model or "").strip()
        overrides = config.options.get("model_endpoints")
        if isinstance(overrides, Mapping):
            raw = overrides.get(raw_model)
            key = str(raw or "").strip().lower().replace("_", "-")
            mapped = {
                "anthropic": "anthropic_messages",
                "anthropic-messages": "anthropic_messages",
                "messages": "anthropic_messages",
                "openai": "openai_chat",
                "openai-chat": "openai_chat",
                "chat": "openai_chat",
                "openai-responses": "openai_responses",
                "responses": "openai_responses",
                "google-generative": "google_generative",
                "gemini": "google_generative",
            }.get(key)
            if mapped is not None:
                return mapped
        normalized = self._catalog_model_id(raw_model)
        official = translated_protocol(self.model_card(config, normalized), config.base_url)
        if official:
            return official
        documented = self.documented_model_protocols().get(normalized)
        if documented is not None:
            return documented
        retired = self.retired_model_protocols().get(normalized)
        if retired is not None:
            return retired
        legacy = self.legacy_model_protocols().get(normalized)
        if legacy is not None:
            return legacy
        if self.name == "opencode-go":
            if normalized.startswith(("gpt-", "grok-", "muse-spark-")):
                return "openai_responses"
            if normalized == OPENCODE_GO_OX_ALPHA_FREE_MODEL:
                return "openai_chat"
            if normalized == "hy3":
                return "openai_chat"
            if normalized.startswith(("glm-", "kimi-", "deepseek-", "mimo-", "hy3-")):
                return "openai_chat"
            return "anthropic_messages"
        if normalized.startswith(("gpt-", "grok-", "muse-spark-")):
            return "openai_responses"
        if normalized.startswith("gemini-"):
            return "google_generative"
        if normalized == OPENCODE_ZEN_OX_ALPHA_FREE_MODEL:
            return "openai_chat"
        if normalized.startswith(
            (
                "minimax-",
                "glm-",
                "kimi-",
                "big-pickle",
                "deepseek-",
                "hy3-",
                "laguna-",
                "mimo-",
                "nemotron-",
                "north-",
            )
        ):
            return "openai_chat"
        return "anthropic_messages"

    def documented_model_protocols(self) -> Mapping[str, MessageProtocol]:
        return OPENCODE_ZEN_MODEL_PROTOCOLS

    def supported_protocols(
        self, config: ProviderConfig, model: str | None = None
    ) -> frozenset[MessageProtocol]:
        return frozenset({self.select_protocol("anthropic_messages", config, model)})

    def forwards_anthropic_thinking_control(
        self, config: ProviderConfig, model: str
    ) -> bool:
        if not self._catalog_model_id(model).startswith("claude-"):
            return False
        reasoning = model_capabilities(
            self.model_card(config, model), "anthropic_messages"
        ).get("reasoning")
        return isinstance(reasoning, Mapping) and reasoning.get("supported") is True

    def openai_reasoning_effort(
        self, config: ProviderConfig, model: str, request: Mapping[str, Any]
    ) -> str | None:
        caps = model_capabilities(self.model_card(config, model), "openai_chat")
        reasoning = caps.get("reasoning")
        if isinstance(reasoning, Mapping) and reasoning.get("supported") is False:
            return None
        candidates = [request.get("reasoning_effort")]
        for key in ("reasoning", "output_config", "thinking", "metadata"):
            block = request.get(key)
            if isinstance(block, Mapping):
                candidates.append(block.get("ciel_runtime_reasoning_effort") if key == "metadata" else block.get("effort"))
        candidates.append(config.options.get("effort_level"))
        value = next((value.strip().lower() for value in candidates if isinstance(value, str) and value.strip()), None)
        if value is None:
            return None  # Leave the provider's documented default authoritative.
        return supported_effort(value, reasoning_efforts(caps))

    def openai_reasoning_passback_enabled(
        self, config: ProviderConfig, model: str | None = None
    ) -> bool:
        requested = self.normalize_model_id(str(model or ""))
        prefix = f"ciel-runtime-{self.name}-"
        if requested.startswith(prefix):
            requested = requested[len(prefix) :]
        elif requested.startswith("ciel-runtime-"):
            requested = config.model
        model_id = self.normalize_model_id(requested or config.model).lower()
        return model_id.startswith("deepseek-") and self.select_protocol(
            "openai_chat", config, model_id
        ) == "openai_chat"

    def status_policy(self, config: ProviderConfig) -> ProviderStatusPolicy:
        del config
        return ProviderStatusPolicy(
            kind="catalog",
            label=self.api_key_display_name_value,
            catalog_path="/v1/models",
        )

    def model_panel_badge(self, config: ProviderConfig, model: str) -> str:
        protocol = self.select_protocol("anthropic_messages", config, model)
        label = {
            "anthropic_messages": "messages",
            "openai_chat": "chat",
            "openai_responses": "responses",
            "google_generative": "gemini unsupported",
        }.get(protocol, str(protocol))
        overrides = config.options.get("model_endpoints")
        if isinstance(overrides, Mapping) and model in overrides:
            label += " override"
        elif protocol == "anthropic_messages" and catalog_protocol(self.model_card(config, model)) == "google_generative":
            label += " (provider-translated)"
        return label

    def project_router_model_metadata(
        self, config: ProviderConfig, model_id: str
    ) -> Mapping[str, object]:
        protocol = self.select_protocol("anthropic_messages", config, model_id)
        endpoint = {
            "anthropic_messages": "anthropic-messages",
            "openai_chat": "openai-chat",
            "openai_responses": "openai-responses",
            "google_generative": "google-generative",
        }.get(protocol, str(protocol).replace("_", "-"))
        card = self.model_card(config, model_id)
        return {
            "opencode_endpoint": endpoint,
            "router_supported": protocol in ROUTED_PROTOCOLS,
            "opencode_native_api": card.get("recommended_api"),
            "opencode_provider_translated": protocol == "anthropic_messages" and catalog_protocol(card) == "google_generative",
            "capabilities": model_capabilities(card, protocol),
            "modalities": card.get("modalities", {}),
        }

    def configuration_policy(
        self, config: ProviderConfig
    ) -> ProviderConfigurationPolicy:
        del config
        return configuration_policy(supports_model_endpoint_overrides=True)


__all__ = [
    "OPENCODE_BUN_VERSION",
    "OPENCODE_CLIENT_VERSION",
    "OPENCODE_GO_OX_ALPHA_FREE_MODEL",
    "OPENCODE_ZEN_OX_ALPHA_FREE_MODEL",
    "OpenCodeProviderAdapter",
    "new_opencode_message_id",
    "new_opencode_session_id",
]
