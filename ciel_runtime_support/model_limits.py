"""Context and output limits for the selected model.

A value the person typed stays. Otherwise the model's catalog decides, and a
provider default or a preset number only fills what the catalog does not say.
"""

from __future__ import annotations

from typing import Any, Mapping

# Up to this window the small-window output ratio applies (provider_context).
SMALL_CONTEXT_TOKENS = 262_144
LARGE_CONTEXT_TOKENS = 800_000
MID_CONTEXT_OUTPUT_TOKENS = 64_000
LARGE_CONTEXT_OUTPUT_TOKENS = 128_000
# Claude Code's output limit for a model id it does not know.
CLIENT_DEFAULT_OUTPUT_TOKENS = 32_000
MINIMUM_OUTPUT_TOKENS = 1_024
# Sizes provider defaults and presets write. A stored window of another size
# was typed, even when it predates the explicit mark.
MACHINE_CONTEXT_SIZES = frozenset({
    32_768, 65_536, 128_000, 131_072, 200_000, 262_144, 307_200,
    524_288, 655_360, 786_432, 1_000_000, 1_048_576,
})


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def context_output_limit(context: int | None) -> int | None:
    """Output to ask for when the catalog states no output limit.

    ``None`` for windows the small-window ratio already covers.
    """

    if not context or context <= SMALL_CONTEXT_TOKENS:
        return None
    return LARGE_CONTEXT_OUTPUT_TOKENS if context >= LARGE_CONTEXT_TOKENS else MID_CONTEXT_OUTPUT_TOKENS


def gateway_output_limit(context: int | None, declared: int | None) -> int | None:
    """Output limit of a gateway alias: a very large window takes the large limit."""

    if context and context >= LARGE_CONTEXT_TOKENS:
        return max(declared or 0, LARGE_CONTEXT_OUTPUT_TOKENS)
    return declared or context_output_limit(context)


def context_window_updates(
    options: Mapping[str, Any],
    model_context: int | None,
    default_context: int | None,
) -> dict[str, Any]:
    """The window to store for a model whose catalog states ``model_context``."""

    stored = _positive_int(options.get("context_window"))
    previous = _positive_int(options.get("catalog_context_window"))
    updates: dict[str, Any] = {"catalog_context_window": model_context}
    if not model_context:
        # A window taken from the previous model's catalog does not describe this one.
        if previous and stored == previous and not options.get("context_window_explicit"):
            updates["context_window"] = default_context
        return updates
    updates["max_model_len"] = model_context
    typed = stored is not None and stored < model_context and (
        bool(options.get("context_window_explicit"))
        or stored not in (previous, default_context, *MACHINE_CONTEXT_SIZES)
    )
    updates["context_window"] = stored if typed else model_context
    return updates


def output_limit_updates(
    options: Mapping[str, Any],
    context: int | None,
    declared: int | None,
    default_output: int | None,
) -> dict[str, Any]:
    """The output limit to store unless the person typed one.

    Claude Code asks for at most 128K, and a larger stored value only takes
    input room away. A value derived from the window keeps the previous one as
    the fallback for an upstream that refuses it.
    """

    if options.get("output_tokens_explicit"):
        return {"model_output_default": None, "catalog_output_fallback_tokens": None}
    current = _positive_int(options.get("max_output_tokens"))
    written = _positive_int(options.get("model_output_default"))
    # Keep the fallback while the value it backs up is still the stored one.
    fallback = _positive_int(options.get("catalog_output_fallback_tokens")) if written and current == written else None
    if declared:
        value = min(declared, LARGE_CONTEXT_OUTPUT_TOKENS)
        if context:
            # The router keeps this much of the window free for the answer.
            value = min(value, max(MINIMUM_OUTPUT_TOKENS, context // 4))
    else:
        # A value this rule wrote for the previous model is not a base.
        base = default_output if written and current == written else current or default_output
        derived = context_output_limit(context)
        if derived:
            value = max(derived, base or 0)
            if value > (base or 0):
                fallback = base or CLIENT_DEFAULT_OUTPUT_TOKENS
        elif written and current == written:
            return {"max_output_tokens": default_output, "model_output_default": None,
                    "catalog_output_fallback_tokens": None}
        else:
            return {"model_output_default": None, "catalog_output_fallback_tokens": None}
    return {"max_output_tokens": value, "model_output_default": value,
            "catalog_output_fallback_tokens": fallback}


def model_limit_updates(
    options: Mapping[str, Any],
    *,
    model_context: int | None,
    declared_output: int | None,
    default_context: int | None,
    default_output: int | None,
) -> dict[str, Any]:
    """Configuration updates for the selected model; ``None`` removes a key."""

    updates = context_window_updates(options, model_context, default_context)
    window = (
        _positive_int(updates.get("context_window"))
        or _positive_int(options.get("context_window"))
    )
    updates["catalog_max_output_tokens"] = declared_output
    updates.update(output_limit_updates(options, window or model_context, declared_output, default_output))
    return updates


def apply_limit_updates(config: dict[str, Any], updates: Mapping[str, Any]) -> None:
    for key, value in updates.items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value


def limits_notice(model: str, updates: Mapping[str, Any]) -> str:
    stated = _positive_int(updates.get("catalog_context_window"))
    context = _positive_int(updates.get("context_window"))
    output = _positive_int(updates.get("max_output_tokens"))
    applied = []
    if context:
        applied.append(f"context window {context:,}")
    if output:
        applied.append(f"output limit {output:,}")
    lead = f"Model context size from provider specs: {stated:,} tokens. " if stated else ""
    return f"{lead}Model limits applied for {model}: {', '.join(applied) or 'unchanged'}."
