"""Give a model's tool calls back the names the client declared.

A provider adapter may rename the client's tools on the upstream wire: the
OpenCode gateway serves only requests that declare lower-case ``bash`` and
``read``, so Claude Code's ``Bash``/``Read`` are sent as ``bash``/``read``
(providers/opencode.py). The model then calls ``bash``, a name Claude Code
never declared, and Claude Code refuses it ("Tool names are case-sensitive").
The router therefore resolves response tool names against the client's own
declarations, never against the renamed upstream body.

Only exact, case-only or gate-alias matches are restored; an unknown name is
returned unchanged, so nothing here invents a call to a different tool.
"""
from __future__ import annotations

from typing import Any

from .tool_dialects import match_gate_tool_equivalent
from .tool_request_projection import tool_names_in_body


def client_tool_body(body: dict[str, Any], client: dict[str, Any]) -> dict[str, Any]:
    """``body`` (processed history, options) with the client's tool declarations."""

    if body.get("tools") == client.get("tools"):
        return body
    result = dict(body)
    if "tools" in client:
        result["tools"] = client["tools"]
    else:
        result.pop("tools", None)
    return result


def client_tool_name(name: str, body: dict[str, Any] | None) -> str:
    """The declared name a call to ``name`` means, or ``name`` itself."""

    available = tool_names_in_body(body) if isinstance(body, dict) else set()
    if not name or not available or name in available:
        return name
    same = [candidate for candidate in available if candidate.lower() == name.lower()]
    if len(same) == 1:
        return same[0]
    return match_gate_tool_equivalent(name, available) or name


def restore_message_tool_names(message: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    """An Anthropic message whose tool_use blocks carry the client's names."""

    content = message.get("content")
    if not isinstance(content, list):
        return message
    restored = [
        {**block, "name": client_tool_name(block["name"], body)}
        if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("name"), str)
        else block
        for block in content
    ]
    return message if restored == content else {**message, "content": restored}


__all__ = ["client_tool_body", "client_tool_name", "restore_message_tool_names"]
