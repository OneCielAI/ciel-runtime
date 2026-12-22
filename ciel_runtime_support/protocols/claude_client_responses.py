"""Fit a local Claude Code request to what the Responses wire can carry.

The Responses projection refuses anything it cannot express, which is right for
a remote Messages client that must learn what was lost. Claude Code sends such
fields on ordinary turns (context editing, prompt cache marks, signed thinking
history, failed tool results), so every turn of a Responses-family model was
answered with a local 400 (OpenCode Console, 2026-12-22). For the local client
these are hints or records the upstream cannot use; they are removed or
restated here. Sampling controls and stop sequences are left to the projection.
"""

from __future__ import annotations

import hashlib
from typing import Any

_USER_ID_LIMIT = 64
_BLOCK_HINTS = ("cache_control", "citations")
_TOOL_HINTS = ("cache_control", "eager_input_streaming", "input_examples")
# redacted_thinking blocks the bridge itself wrote carry the upstream's own items.
_BRIDGE_ENVELOPES = ("ciel-responses-reasoning-v1:", "ciel-responses-commentary-v1:")
_TOOL_ERROR = "[tool_error]"


def _without(value: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: item for key, item in value.items() if key not in keys}


def _nested(block: Any) -> Any:
    """One block inside a tool result."""
    if not isinstance(block, dict):
        return block
    if block.get("type") == "tool_reference":
        return {"type": "text", "text": f"Loaded tool: {block.get('tool_name', '')}"}
    return _without(block, _BLOCK_HINTS)


def _failed_result(content: Any) -> Any:
    if isinstance(content, list):
        return [{"type": "text", "text": _TOOL_ERROR}, *content]
    return f"{_TOOL_ERROR}\n{content}" if content else _TOOL_ERROR


def _block(block: Any) -> Any | None:
    """A message block as the projection accepts it, or None to leave it out."""
    if not isinstance(block, dict):
        return block
    kind = block.get("type")
    if kind == "thinking":
        return None
    if kind == "redacted_thinking":
        return block if str(block.get("data") or "").startswith(_BRIDGE_ENVELOPES) else None
    out = _without(block, _BLOCK_HINTS)
    if kind == "tool_result":
        content = out.get("content")
        if isinstance(content, list):
            content = out["content"] = [_nested(item) for item in content]
        if out.pop("is_error", None) is True:
            out["content"] = _failed_result(content)
    return out


def _message(message: Any) -> Any:
    if not isinstance(message, dict) or not isinstance(message.get("content"), list):
        return message
    blocks = [projected for projected in map(_block, message["content"]) if projected is not None]
    return {**message, "content": blocks}


def _controls(body: dict[str, Any]) -> None:
    metadata = body.pop("metadata", None)
    user_id = metadata.get("user_id") if isinstance(metadata, dict) else None
    if isinstance(user_id, str) and user_id:
        if len(user_id) > _USER_ID_LIMIT:
            user_id = hashlib.sha256(user_id.encode("utf-8", "surrogatepass")).hexdigest()
        body["metadata"] = {"user_id": user_id}
    output = body.get("output_config")
    if isinstance(output, dict):
        output = {key: output[key] for key in ("effort", "format") if key in output}
    thinking = body.get("thinking")
    if isinstance(thinking, dict):
        kind = str(thinking.get("type") or "").strip().lower()
        if kind == "disabled":
            body["thinking"] = {"type": "disabled"}
            output = _without(output, ("effort",)) if isinstance(output, dict) else output
            body.pop("reasoning_effort", None)
        elif kind in ("enabled", "adaptive"):
            # Responses has no token budget: the model decides, effort still applies.
            display = thinking.get("display")
            body["thinking"] = {"type": "adaptive",
                                **({"display": display} if display in ("summarized", "omitted") else {})}
    if output:
        body["output_config"] = output
    else:
        body.pop("output_config", None)


def localize_for_responses(body: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``body`` without what the Responses wire cannot express."""
    out = _without(body, ("context_management", "cache_control"))
    if isinstance(out.get("system"), list):
        out["system"] = [_without(block, _BLOCK_HINTS) if isinstance(block, dict) else block
                         for block in out["system"]]
    if isinstance(out.get("messages"), list):
        messages = [_message(message) for message in out["messages"]]
        out["messages"] = [message for message in messages
                           if not (isinstance(message, dict) and message.get("content") == [])]
    if isinstance(out.get("tools"), list):
        out["tools"] = [_without(tool, _TOOL_HINTS) if isinstance(tool, dict) else tool
                        for tool in out["tools"]]
    _controls(out)
    return out


__all__ = ["localize_for_responses"]
