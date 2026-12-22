"""Remote Anthropic Messages projection for Responses-only providers."""

from __future__ import annotations

import json
import urllib.error
from dataclasses import dataclass
from typing import Any, Callable

from .protocols.claude_client_responses import localize_for_responses
from .remote_bridge import REMOTE_BRIDGE_CONFIG_MARKER
from .tool_response_names import restore_message_tool_names
from .upstream_error_policy import UpstreamFailure, anthropic_error_type_for_status


@dataclass(frozen=True, slots=True)
class AnthropicResponsesProjectionPorts:
    to_responses: Callable[..., dict[str, Any]]
    to_anthropic: Callable[..., dict[str, Any]]
    normalize_model: Callable[[str, dict[str, Any], str], str]
    normalize_options: Callable[..., dict[str, Any]]
    normalize_client: Callable[..., dict[str, Any]] | None = None


@dataclass(frozen=True, slots=True)
class AnthropicResponsesTransportPorts:
    endpoint: Callable[[str, dict[str, Any], str], str]
    headers: Callable[..., dict[str, str]]
    post_json: Callable[..., Any]
    open_request: Callable[..., Any]
    timeout_seconds: Callable[[dict[str, Any]], float]


@dataclass(frozen=True, slots=True)
class AnthropicResponsesOutputPorts:
    write_message: Callable[..., None]
    write_json: Callable[..., None]
    stream_response: Callable[..., None]


@dataclass(frozen=True, slots=True)
class AnthropicResponsesBridgePorts:
    projection: AnthropicResponsesProjectionPorts
    transport: AnthropicResponsesTransportPorts
    output: AnthropicResponsesOutputPorts


class AnthropicResponsesBridge:
    """Buffer one Responses call and emit an Anthropic JSON/SSE response."""

    def __init__(self, ports: AnthropicResponsesBridgePorts) -> None:
        self._ports = ports

    @staticmethod
    def _http_error_message(raw: bytes, fallback: str) -> str:
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            return fallback
        if not isinstance(payload, dict):
            return fallback
        error = payload.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("type") or fallback)
        return str(payload.get("message") or fallback)

    def _write_error(self, handler: Any, status: int, message: str) -> None:
        self._ports.output.write_json(
            handler,
            {
                "type": "error",
                "error": {
                    "type": anthropic_error_type_for_status(status),
                    "message": message,
                },
            },
            status=status,
        )

    def forward(
        self,
        handler: Any,
        provider: str,
        config: dict[str, Any],
        body: dict[str, Any],
        model: str,
        client_tools: dict[str, Any] | None = None,
    ) -> None:
        """``client_tools`` carries the local client's declared tools: a provider
        may rename them upstream, and calls must come back under those names."""
        projection = self._ports.projection
        transport = self._ports.transport
        output = self._ports.output
        upstream_model = projection.normalize_model(provider, config, model)
        try:
            client_body = projection.normalize_client(provider, config, body, "openai_responses") if projection.normalize_client else body
            # A remote client is told what cannot be carried; local Claude Code is not.
            if config.get(REMOTE_BRIDGE_CONFIG_MARKER) is not True:
                client_body = localize_for_responses(client_body)
            request = projection.to_responses(
                client_body,
                upstream_model,
                strict=True,
            )
        except (TypeError, ValueError) as exc:
            self._write_error(handler, 400, str(exc))
            return
        request["model"] = upstream_model
        client_stream = bool(body.get("stream", False))
        request["stream"] = client_stream
        request = projection.normalize_options(
            provider,
            config,
            request,
            "openai_responses",
        )
        url = transport.endpoint(provider, config, "openai_responses")
        headers = transport.headers(
            provider,
            config,
            handler.headers,
            "openai_responses",
        )
        try:
            if client_stream:
                response = transport.open_request(
                    url,
                    request,
                    headers,
                    transport.timeout_seconds(config),
                    provider,
                    config,
                    upstream_model,
                    stream=True,
                )
                try:
                    output.stream_response(handler, response, upstream_model,
                                           **({"client_tools": client_tools} if client_tools else {}))
                finally:
                    response.close()
                return
            payload = transport.post_json(
                url, request, headers, transport.timeout_seconds(config),
                provider, config, upstream_model,
            )
        except urllib.error.HTTPError as exc:
            raw = getattr(exc, "ciel_runtime_body", None)
            if raw is None:
                raw = exc.read()
            message = self._http_error_message(
                bytes(raw or b""),
                f"upstream HTTP {exc.code}",
            )
            self._write_error(handler, int(exc.code), message)
            return
        except UpstreamFailure as exc:
            self._write_error(handler, exc.status_code, exc.message)
            return
        if not isinstance(payload, dict):
            self._write_error(
                handler,
                502,
                "Responses upstream returned non-object JSON",
            )
            return
        try:
            if config.get(REMOTE_BRIDGE_CONFIG_MARKER) is True:
                message = projection.to_anthropic(
                    payload,
                    upstream_model,
                    strict=True,
                )
            else:
                message = projection.to_anthropic(payload, upstream_model)
        except (TypeError, ValueError) as exc:
            self._write_error(handler, 502, str(exc))
            return
        if client_tools:
            message = restore_message_tool_names(message, client_tools)
        output.write_message(handler, message, False)


__all__ = [
    "AnthropicResponsesBridge",
    "AnthropicResponsesBridgePorts",
    "AnthropicResponsesOutputPorts",
    "AnthropicResponsesProjectionPorts",
    "AnthropicResponsesTransportPorts",
]
