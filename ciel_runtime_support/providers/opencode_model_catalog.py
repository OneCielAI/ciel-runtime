"""OpenCode catalog schema projection, without upstream URL or name inference."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping
from urllib.parse import urlsplit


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


def translated_protocol(info: Mapping[str, Any], base_url: str) -> str | None:
    native = catalog_protocol(info)
    origin = urlsplit(base_url)
    official = origin.scheme == "https" and origin.hostname == "opencode.ai" and origin.port in (None, 443)
    if native == "google_generative" and info.get("type") == "chat" and official:
        # OpenCode documents text translation across all its API surfaces.
        # This is not a claim that the router implements Google's native wire.
        return "anthropic_messages"
    return native


def model_capabilities(info: Mapping[str, Any], protocol: str | None = None) -> dict[str, Any]:
    raw = info.get("capabilities")
    result = deepcopy(dict(raw)) if isinstance(raw, Mapping) else {}
    api_name = {"anthropic_messages": "messages", "openai_chat": "chat-completions", "openai_responses": "responses"}.get(protocol)
    apis = info.get("api")
    api = apis.get(api_name) if isinstance(apis, Mapping) else None
    overrides = api.get("capabilities") if isinstance(api, Mapping) else None
    if isinstance(overrides, Mapping):
        for key, value in overrides.items():
            if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
                result[key] = {**result[key], **deepcopy(dict(value))}
            else:
                result[key] = deepcopy(value)
    return result


def reasoning_efforts(capabilities: Mapping[str, Any]) -> list[str]:
    reasoning = capabilities.get("reasoning")
    efforts = reasoning.get("effort") if isinstance(reasoning, Mapping) else None
    order = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
    return list(dict.fromkeys(value for value in efforts if isinstance(value, str) and value in order)) if isinstance(efforts, list) else []


def supported_effort(value: str, efforts: list[str]) -> str:
    order = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
    if value in efforts or not efforts:
        return value
    if value not in order:
        return efforts[0]
    lower = [candidate for candidate in order[:order.index(value) + 1] if candidate in efforts]
    return lower[-1] if lower else next(candidate for candidate in order if candidate in efforts)


def vision_support(info: Mapping[str, Any]) -> bool | None:
    modalities = info.get("modalities")
    inputs = modalities.get("input") if isinstance(modalities, Mapping) else None
    if not isinstance(inputs, list):
        return None
    return any(isinstance(value, str) and (value == "image" or value.startswith("image/")) for value in inputs)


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
        result["api"] = {
            key: {field: deepcopy(value[field]) for field in ("capabilities", "compatibility")
                  if isinstance(value, Mapping) and isinstance(value.get(field), Mapping)}
            for key, value in apis.items() if key in API_PROTOCOLS
        }
    for key in ("capabilities", "modalities"):
        if isinstance(raw.get(key), Mapping):
            result[key] = deepcopy(dict(raw[key]))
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
