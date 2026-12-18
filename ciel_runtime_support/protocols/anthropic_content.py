"""Pure Anthropic content-block text projection."""

from __future__ import annotations

from typing import Any


def content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content) if content is not None else ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
            continue
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "text":
            parts.append(str(block.get("text", "")))
        elif block_type == "tool_reference":
            parts.append(str(block.get("tool_name") or ""))
        elif block_type == "tool_result":
            tool_text = content_to_text(block.get("content", ""))
            parts.append(
                "Tool result for %s:\n%s"
                % (block.get("tool_use_id", "tool"), tool_text)
            )
    return "\n".join(part for part in parts if part)


def project_tool_references(body: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Send Claude Code's tool search parts to an upstream without tool search.

    Each run of ``tool_reference`` parts becomes one text part holding the tool
    names, and ``defer_loading`` is dropped from the tools Claude Code sent, so
    the loaded tools stay callable on an upstream that cannot load them by
    reference. Returns the body (unchanged object when nothing applied) and the
    number of projected references.
    """

    messages = body.get("messages")
    projected = 0
    new_messages: list[Any] | None = None
    if isinstance(messages, list):
        for index, message in enumerate(messages):
            if not isinstance(message, dict) or not isinstance(message.get("content"), list):
                continue
            content, count = _project_parts(message["content"])
            if count:
                projected += count
                if new_messages is None:
                    new_messages = list(messages)
                new_messages[index] = {**message, "content": content}
    tools = body.get("tools")
    deferred = isinstance(tools, list) and any(
        isinstance(tool, dict) and "defer_loading" in tool for tool in tools
    )
    if not projected and not deferred:
        return body, 0
    out = dict(body)
    if new_messages is not None:
        out["messages"] = new_messages
    if deferred:
        out["tools"] = [
            {key: value for key, value in tool.items() if key != "defer_loading"}
            if isinstance(tool, dict) else tool
            for tool in tools
        ]
    return out, projected


def _project_parts(parts: list[Any]) -> tuple[list[Any], int]:
    out: list[Any] = []
    names: list[str] = []
    count = 0
    changed = False

    def flush() -> None:
        if names:
            out.append({"type": "text", "text": "\n".join(names)})
            names.clear()

    for part in parts:
        if isinstance(part, dict) and part.get("type") == "tool_reference":
            names.append(str(part.get("tool_name") or ""))
            count += 1
            changed = True
            continue
        flush()
        if isinstance(part, dict) and part.get("type") == "tool_result" and isinstance(part.get("content"), list):
            inner, inner_count = _project_parts(part["content"])
            if inner_count:
                count += inner_count
                changed = True
                out.append({**part, "content": inner})
                continue
        out.append(part)
    flush()
    return (out, count) if changed else (parts, 0)
