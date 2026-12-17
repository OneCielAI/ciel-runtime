"""Provider-native Ollama thinking-level policy.

Ollama's structured ``/api/show`` response can publish accepted ``think``
values and a default. Model-scoped discovered contracts take precedence over
historical architecture fallbacks. Without that metadata, unknown thinking
architectures retain the generic boolean behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


INTERNAL_REASONING_EFFORT_KEY = "ciel_runtime_reasoning_effort"


@dataclass(frozen=True, slots=True)
class OllamaReasoningProfile:
    native_levels: tuple[str, ...]
    codex_levels: tuple[str, ...]
    default_native: str
    default_codex: str
    always_on: bool = False


def _codex_level_description(level: str) -> str:
    return {
        "low": "Low reasoning effort",
        "medium": "Medium reasoning effort",
        "high": "High reasoning effort",
        "xhigh": "Maximum reasoning effort (sent to Ollama as max)",
    }.get(level, f"{level.title()} reasoning effort")


def discovered_thinking_value(
    spec: Mapping[str, Any], options: Mapping[str, Any], request: Mapping[str, Any]
) -> bool | str | None:
    """Resolve only values advertised by /api/show, preserving boolean defaults."""
    levels = spec.get("levels") or []
    allows_off = spec.get("allows_disable") is True
    allows_on = spec.get("allows_boolean") is True
    if not levels and not allows_off and not allows_on:
        return None
    effort = request_effort(request)
    disabled = thinking_disabled(request) or effort in {"none", "off", "disabled"}
    if not effort and options.get("think_explicit") and options.get("think") is False:
        disabled = True
    if disabled:
        return False if allows_off else (levels[0] if levels else True)
    selected: Any = effort or options.get("effort_level") or spec.get("default")
    if not effort and options.get("think_explicit") and options.get("think") is True:
        if allows_on:
            return True
        if selected is False:
            selected = levels[0] if levels else None
    if isinstance(selected, bool):
        if selected is False and allows_off:
            return False
        if selected is True and allows_on:
            return True
        selected = None
    if selected in levels:
        return selected
    if not levels:
        return True if allows_on else False
    aliases = {"minimal": "low", "minimum": "low", "light": "low", "ultra": "max", "maximum": "max"}
    selected = aliases.get(selected, selected)
    if selected == "xhigh" and "xhigh" not in levels and "max" in levels:
        return "max"
    if selected in levels:
        return selected
    order = ("low", "medium", "high", "xhigh", "max")
    if selected in order:
        return next((level for level in order[order.index(selected):] if level in levels), levels[-1])
    default = spec.get("default")
    return default if default in levels else levels[0]


def discovered_reasoning_profile(spec: Mapping[str, Any]) -> OllamaReasoningProfile | None:
    levels = tuple(spec.get("levels") or ())
    if not levels:
        return None
    codex = tuple("xhigh" if level == "max" and "xhigh" not in levels else level for level in levels)
    default = spec.get("default")
    native_default = default if isinstance(default, str) and default in levels else ""
    codex_default = codex[levels.index(native_default)] if native_default else codex[0]
    return OllamaReasoningProfile(levels, codex, native_default, codex_default,
                                 always_on=spec.get("allows_disable") is not True)


def official_model_card_url(model_id: str) -> str:
    model = normalized_model_id(model_id)
    base = model.split(":", 1)[0]
    return f"https://ollama.com/library/{base}" if base else ""


def ollama_cloud_reasoning_profile(
    model_id: str,
    *,
    architecture: str = "",
    capabilities: tuple[str, ...] | list[str] = (),
    configured_levels: tuple[str, ...] | list[str] = (),
    thinking_spec: Mapping[str, Any] | None = None,
) -> OllamaReasoningProfile | None:
    model = normalized_model_id(model_id)
    discovered = str(architecture or "").strip().lower()
    capability_set = {
        str(item).strip().lower() for item in capabilities if str(item).strip()
    }
    levels = tuple(
        str(item).strip().lower() for item in configured_levels if str(item).strip()
    )
    if capability_set and "thinking" not in capability_set:
        return None
    if thinking_spec is not None:
        return discovered_reasoning_profile(thinking_spec)
    if discovered == "deepseek4" or model.startswith("deepseek-v4-"):
        default_native = (
            "max" if model == "deepseek-v4-flash:0731" else "high"
        )
        return OllamaReasoningProfile(
            native_levels=("high", "max"),
            codex_levels=("low", "high", "xhigh"),
            default_native=default_native,
            default_codex="xhigh" if default_native == "max" else "high",
        )
    if discovered == "gptoss" or model.startswith("gpt-oss"):
        return OllamaReasoningProfile(
            native_levels=("low", "medium", "high"),
            codex_levels=("low", "medium", "high"),
            default_native="medium",
            default_codex="medium",
            always_on=True,
        )
    if discovered == "glm5.2" or model == "glm-5.2":
        return OllamaReasoningProfile(
            native_levels=("high", "max"),
            codex_levels=("high", "xhigh"),
            default_native="high",
            default_codex="high",
            always_on=True,
        )
    if discovered == "glm5_next" or model == "glm-5.3-flash":
        return OllamaReasoningProfile(
            native_levels=("low", "high", "max"),
            codex_levels=("low", "high", "xhigh"),
            default_native="high",
            default_codex="high",
            always_on=True,
        )
    if discovered == "glm_dsa_moe" or model == "glm-5.3":
        return OllamaReasoningProfile(
            native_levels=("low", "high", "max"),
            codex_levels=("low", "high", "xhigh"),
            default_native="max",
            default_codex="xhigh",
            always_on=True,
        )
    if discovered == "kimi-k3" or model == "kimi-k3":
        return OllamaReasoningProfile(
            native_levels=("low", "high", "max"),
            codex_levels=("low", "high", "xhigh"),
            default_native="max",
            default_codex="xhigh",
            always_on=True,
        )
    if levels:
        native_default = "medium" if "medium" in levels else levels[0]
        codex_levels = tuple("xhigh" if level == "max" else level for level in levels)
        return OllamaReasoningProfile(
            native_levels=levels,
            codex_levels=codex_levels,
            default_native=native_default,
            default_codex="xhigh" if native_default == "max" else native_default,
        )
    return None


def ollama_cloud_model_config_updates(
    model_id: str,
    *,
    architecture: str = "",
    capabilities: tuple[str, ...] | list[str] = (),
    context_window: int | None = None,
    thinking_spec: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_capabilities = tuple(
        dict.fromkeys(
            str(item).strip().lower()
            for item in capabilities
            if str(item).strip()
        )
    )
    profile = ollama_cloud_reasoning_profile(
        model_id,
        architecture=architecture,
        capabilities=normalized_capabilities,
        thinking_spec=thinking_spec,
    )
    model = normalized_model_id(model_id)
    card_url = official_model_card_url(model)
    detail_parts = []
    if context_window:
        detail_parts.append(f"{context_window:,}-token context")
    if normalized_capabilities:
        detail_parts.append(", ".join(normalized_capabilities))
    detail = f" ({'; '.join(detail_parts)})" if detail_parts else ""
    description = f"Ollama Cloud {model}{detail}."
    if card_url:
        description += f" Official model card: {card_url}"
    codex_levels = profile.codex_levels if profile else ()
    catalog = {
        "description": description,
        "input_modalities": [
            "text",
            *(["image"] if "vision" in normalized_capabilities else []),
        ],
        "supports_image_detail_original": False,
        "supports_search_tool": False,
        "supported_reasoning_levels": [
            {
                "effort": level,
                "description": _codex_level_description(level),
            }
            for level in codex_levels
        ],
        "default_reasoning_level": (
            profile.default_codex if profile else "medium"
        ),
    }
    supported = ["effort"] if profile else []
    if profile and "xhigh" in profile.codex_levels:
        supported.append("xhigh_effort")
    if profile and "max" in profile.native_levels:
        supported.append("max_effort")
    if profile or "thinking" in normalized_capabilities:
        supported.append("thinking")
    default_think = profile is not None or "thinking" in normalized_capabilities
    if thinking_spec is not None and isinstance(thinking_spec.get("default"), bool):
        default_think = thinking_spec["default"]
    return {
        "think": default_think,
        "ollama_thinking_spec": dict(thinking_spec) if thinking_spec is not None else None,
        "claude_code_supported_capabilities": supported or None,
        "effort_level": profile.default_native if profile else "",
        "ollama_think_levels": list(profile.native_levels) if profile else [],
        "ollama_thinking_always_on": bool(profile and profile.always_on),
        "ollama_model_card_url": card_url,
        "codex_model_catalog": catalog,
    }


def normalized_model_id(model_id: str) -> str:
    model = str(model_id or "").strip().lower()
    prefix = "ciel-runtime-ollama-cloud-"
    if model.startswith(prefix):
        model = model[len(prefix) :]
    if model.endswith("[1m]"):
        model = model[:-4]
    if model.endswith("-cloud") and ":" in model:
        model = model[:-6]
    elif model.endswith(":cloud"):
        model = model[:-6]
    return model


def request_effort(request: Mapping[str, Any]) -> str:
    for key in ("thinking", "output_config", "reasoning"):
        value = request.get(key)
        if isinstance(value, Mapping) and value.get("effort") is not None:
            return str(value["effort"]).strip().lower()
    metadata = request.get("metadata")
    if isinstance(metadata, Mapping):
        value = metadata.get(INTERNAL_REASONING_EFFORT_KEY)
        if value is not None:
            return str(value).strip().lower()
    return ""


def thinking_disabled(request: Mapping[str, Any]) -> bool:
    thinking = request.get("thinking")
    return isinstance(thinking, Mapping) and str(
        thinking.get("type") or ""
    ).strip().lower() in {"disabled", "none", "off", "false"}


@dataclass(frozen=True, slots=True)
class OllamaThinkingPolicy:
    """Resolve Claude/Codex effort into an Ollama model's native mode."""

    def architecture(self, options: Mapping[str, Any], model_id: str) -> str:
        model = normalized_model_id(model_id)
        metadata_model = normalized_model_id(
            str(options.get("ollama_model_metadata_model") or "")
        )
        discovered = str(options.get("ollama_model_architecture") or "").lower()
        if discovered and metadata_model == model:
            return discovered
        if model.startswith("deepseek-v4-"):
            return "deepseek4"
        if model.startswith("gpt-oss"):
            return "gptoss"
        if model in {"glm-5.2", "glm-5.2:cloud"}:
            return "glm5.2"
        if model in {"glm-5.3", "glm-5.3:cloud"}:
            return "glm_dsa_moe"
        return ""

    def value(
        self,
        options: Mapping[str, Any],
        model_id: str,
        request: Mapping[str, Any],
    ) -> bool | str | None:
        architecture = self.architecture(options, model_id)
        effort = request_effort(request)
        metadata_model = normalized_model_id(
            str(options.get("ollama_model_metadata_model") or "")
        )
        model_matches_metadata = (
            not metadata_model or metadata_model == normalized_model_id(model_id)
        )
        spec = options.get("ollama_thinking_spec")
        if (
            isinstance(spec, Mapping)
            and metadata_model
            and metadata_model == normalized_model_id(model_id)
        ):
            return discovered_thinking_value(spec, options, request)

        if architecture == "gptoss":
            # Ollama documents that GPT-OSS ignores booleans and cannot fully
            # disable thinking; only low, medium, and high are accepted.
            if not effort:
                effort = str(options.get("effort_level") or "medium").lower()
            if effort in {"medium"}:
                return "medium"
            if effort in {"high", "xhigh", "max", "ultra", "maximum"}:
                return "high"
            return "low"

        if architecture == "glm5.2":
            # The Ollama model card documents two effort levels: High and Max.
            if not effort:
                effort = str(options.get("effort_level") or "high").lower()
            return "max" if effort in {
                "max",
                "xhigh",
                "ultra",
                "maximum",
            } else "high"

        if architecture == "deepseek4":
            if thinking_disabled(request):
                return False
            if not effort and not bool(options.get("think", True)):
                return False
            if not effort:
                default = (
                    "max"
                    if normalized_model_id(model_id) == "deepseek-v4-flash:0731"
                    else "high"
                )
                effort = str(options.get("effort_level") or default).lower()
            if effort in {
                "none",
                "off",
                "disabled",
                "minimal",
                "minimum",
                "low",
                "light",
            }:
                return False
            if effort in {"max", "xhigh", "ultra", "maximum"}:
                return "max"
            return "high"

        scoped_capabilities = (
            tuple(options.get("ollama_model_capabilities") or ())
            if model_matches_metadata
            else ()
        )
        scoped_levels = (
            tuple(options.get("ollama_think_levels") or ())
            if model_matches_metadata
            else ()
        )
        profile = ollama_cloud_reasoning_profile(
            model_id,
            architecture=architecture,
            capabilities=scoped_capabilities,
            configured_levels=scoped_levels,
        )
        if profile is not None:
            if thinking_disabled(request):
                if profile.always_on:
                    return profile.native_levels[0]
                return False
            if options.get("think_explicit") and not bool(options.get("think", False)):
                return False
            selected = effort or str(
                options.get("effort_level") or profile.default_native
            ).strip().lower()
            if selected in {"xhigh", "ultra", "maximum"}:
                selected = "max"
            elif selected in {"minimal", "minimum", "light"}:
                selected = "low"
            if selected in profile.native_levels:
                return selected
            if selected == "medium" and "high" in profile.native_levels:
                return "high"
            if selected == "max" and "high" in profile.native_levels:
                return "high"
            return profile.native_levels[0]

        capabilities = {
            str(item).strip().lower()
            for item in scoped_capabilities
        }
        if options.get("think_explicit"):
            return bool(options.get("think", False))
        if "thinking" in capabilities:
            if thinking_disabled(request):
                return False
            return True
        return None


__all__ = [
    "INTERNAL_REASONING_EFFORT_KEY",
    "OllamaReasoningProfile",
    "OllamaThinkingPolicy",
    "normalized_model_id",
    "official_model_card_url",
    "ollama_cloud_model_config_updates",
    "ollama_cloud_reasoning_profile",
    "request_effort",
    "thinking_disabled",
]
