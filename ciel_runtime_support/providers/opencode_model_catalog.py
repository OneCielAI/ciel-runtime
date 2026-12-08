"""OpenCode catalog schema projection, without upstream URL or name inference."""

from __future__ import annotations

from typing import Any, Mapping


from .opencode_catalog import OPENCODE_API_PROTOCOLS as API_PROTOCOLS
ROUTED_PROTOCOLS = frozenset({"anthropic_messages", "openai_chat", "openai_responses"})


def positive_int(value: Any) -> int | None:
    # bool, floats and strings are not integer limits in the published schema.
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def catalog_protocol(info: Mapping[str, Any]) -> str | None:
    apis = info.get("api")
    if not isinstance(apis, Mapping):
        return None
    recommended = str(info.get("recommended_api") or "")
    preferred = API_PROTOCOLS.get(recommended) if recommended in apis else None
    if preferred in ROUTED_PROTOCOLS:
        return preferred
    for api in ("messages", "chat-completions", "responses"):
        if api in apis:
            return API_PROTOCOLS[api]
    if preferred:
        return preferred
    for api in ("generate-content", "interactions"):
        if api in apis:
            return API_PROTOCOLS[api]
    return None


def project_metadata(raw: Mapping[str, Any]) -> dict[str, Any]:
    result = {key: raw[key] for key in ("name", "type") if isinstance(raw.get(key), str)}
    limits = raw.get("limit")
    if isinstance(limits, Mapping):
        for source, target in (("context", "max_model_len"), ("input", "max_input_tokens"), ("output", "max_output_tokens")):
            value = positive_int(limits.get(source))
            if value:
                result[target] = value
    apis = raw.get("api")
    if isinstance(apis, Mapping):
        # Only names participate in routing. Catalog-provided base URLs are
        # untrusted and must not replace the configured provider origin.
        result["api"] = {key: {} for key in apis if key in API_PROTOCOLS}
    recommended = raw.get("recommended_api")
    if isinstance(recommended, str):
        result["recommended_api"] = recommended
    return result


def select_entries(data: Any) -> Any:
    if isinstance(data, Mapping):
        key = next((key for key in ("data", "models", "model") if key in data), None)
        if key is None:
            return data
        rows = data[key]
    else:
        key, rows = None, data
    if not isinstance(rows, list):
        return data
    selected, excluded = [], {}
    for row in rows:
        kind = row.get("type") if isinstance(row, Mapping) else None
        if kind and kind != "chat":
            model = str(row.get("id") or row.get("name") or "")
            if model:
                excluded[model] = f"OpenCode model type {kind!r} is not a chat model."
        else:
            selected.append(row)
    if key is None:
        return selected
    result = {**data, key: selected}
    if excluded:
        previous = data.get("excluded_models")
        result["excluded_models"] = {**(previous if isinstance(previous, Mapping) else {}), **excluded}
    return result
