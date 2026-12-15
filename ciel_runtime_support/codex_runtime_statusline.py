"""Codex MCP statusline provider: the thread's core fields and the installed Ciel Runtime version.

A newline-delimited JSON-RPC (MCP) server over stdio, following the protocol of
Codex rust-v0.177.4 (bundled ``create-statusline`` skill; codex-rs/tui
``statusline_provider.rs``, ``chatwidget/statusline_reader.rs`` and
``chatwidget/statusline_state.rs``, ``ui_tree.rs``):

- ``tools/list`` advertises one tool whose ``_meta["openai/ui"].entrypoints``
  holds exactly one ``{"type": "statusline", "resourceUri": "ui://..."}``.
- Codex calls ``resources/read`` on that URI with the displayed thread's
  snapshot in ``params._meta["com.openai/codex-statusline-state"]`` and needs
  exactly one text resource at the same URI, MIME ``application/json``, whose
  text is a UI tree (64 KiB JSON, 256 nodes, depth 16, 16 KiB of leaf text).

Standard library only, so Codex can start it with ``python -I -u <this file>``.
The version is read from ``runtime_constants.py`` beside this file on every
read, so an in-place update shows without restarting Codex.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any, BinaryIO

SERVER_NAME = "ciel-runtime-statusline"
TOOL_NAME = "statusline"
RESOURCE_URI = "ui://ciel-runtime-statusline/footer"
STATE_META_KEY = "com.openai/codex-statusline-state"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
RUNTIME_CONSTANTS = Path(__file__).with_name("runtime_constants.py")
_VERSION_LINE = re.compile(r'^VERSION = "([0-9A-Za-z][0-9A-Za-z.+_-]{0,79})"$', re.M)
# One label per field, capped well below the 16 KiB leaf-text limit.
_MAX_FIELD_CHARS = 200
SEPARATOR = "·"

TOOL = {
    "name": TOOL_NAME,
    "title": "Ciel Runtime",
    "description": "Show the Codex thread status and the installed Ciel Runtime version in the Codex footer.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": RESOURCE_URI}]}},
}


def runtime_version(path: Path = RUNTIME_CONSTANTS) -> str:
    """The full VERSION the publisher stamped into this package, or "" when unreadable."""
    try:
        match = _VERSION_LINE.search(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return ""
    return match.group(1) if match else ""


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    clean = " ".join(value.split())
    return clean if len(clean) <= _MAX_FIELD_CHARS else clean[: _MAX_FIELD_CHARS - 1] + "…"


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def directory_label(cwd: str, home: str | None = None) -> str:
    """The workspace path with the home directory shown as ``~`` (as Codex's current-dir item)."""
    if not cwd:
        return ""
    home_dir = home if home is not None else os.path.expanduser("~")
    if home_dir and home_dir not in ("~", os.sep):
        folded_cwd, folded_home = os.path.normcase(cwd), os.path.normcase(home_dir.rstrip("\\/"))
        if folded_cwd == folded_home:
            return "~"
        for separator in ("\\", "/"):
            if folded_cwd.startswith(folded_home + separator):
                return "~" + cwd[len(folded_home):]
    return cwd


def status_fields(state: Any, version: str, home: str | None = None) -> list[tuple[str, str]]:
    """(color, label) pairs, in footer order, from one statusline snapshot."""
    thread = _mapping(_mapping(state).get("thread"))
    model = _mapping(thread.get("model"))
    fields: list[tuple[str, str]] = []
    model_name = _text(model.get("display_name")) or _text(model.get("id"))
    reasoning = _text(model.get("reasoning_level"))
    if model_name:
        label = f"{model_name} {reasoning}" if reasoning and reasoning != "none" else model_name
        fields.append(("status-model", label))
    cwd = _text(directory_label(_text(_mapping(thread.get("workspace")).get("cwd")), home))
    if cwd:
        fields.append(("status-path", cwd))
    used = _mapping(_mapping(thread.get("usage")).get("context")).get("used_percentage")
    if isinstance(used, (int, float)) and not isinstance(used, bool) and math.isfinite(used):
        fields.append(("status-usage", f"Context {round(used)}% used"))
    run_state = _text(_mapping(thread.get("agent")).get("state"))
    if run_state:
        fields.append(("status-state", run_state))
    name = _text(thread.get("name"))
    if name:
        fields.append(("status-thread", name))
    if version:
        fields.append(("status-metadata", f"ciel-runtime {version}"))
    return fields


def render(state: Any, version: str, home: str | None = None) -> dict:
    """The UI tree for one snapshot: a wrapping row of colored fields split by dots."""
    children: list[dict] = []
    for color, label in status_fields(state, version, home):
        if children:
            children.append({"type": "text", "props": {"color": "status-metadata"}, "children": [SEPARATOR]})
        children.append({"type": "text", "props": {"color": color}, "children": [label]})
    return {"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"}, "children": children}


def respond(method: str, params: Any) -> dict:
    params = _mapping(params)
    if method == "initialize":
        requested = params.get("protocolVersion")
        return {
            "protocolVersion": requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": SERVER_NAME, "version": runtime_version() or "unknown"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL_NAME:
            raise ValueError("Unknown tool name")
        return {"content": [{"type": "text", "text": f"The Codex statusline resource is {RESOURCE_URI}."}]}
    if method == "resources/list":
        return {"resources": [{"name": "footer", "uri": RESOURCE_URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != RESOURCE_URI:
            raise ValueError("Unknown resource URI")
        state = _mapping(params.get("_meta")).get(STATE_META_KEY)
        tree = render(state, runtime_version())
        return {"contents": [{
            "uri": RESOURCE_URI,
            "mimeType": "application/json",
            "text": json.dumps(tree, ensure_ascii=False, separators=(",", ":")),
        }]}
    raise KeyError(method)


def handle_line(line: bytes) -> dict | None:
    """One JSON-RPC reply for one input line; None for notifications and blank lines."""
    if not line.strip():
        return None
    reply: dict = {"jsonrpc": "2.0", "id": None}
    try:
        request = json.loads(line)
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            reply["error"] = {"code": -32600, "message": "Invalid request"}
        elif "id" not in request:
            return None
        else:
            reply["id"] = request["id"]
            reply["result"] = respond(request["method"], request.get("params", {}))
    except (json.JSONDecodeError, UnicodeDecodeError):
        reply["error"] = {"code": -32700, "message": "Parse error"}
    except KeyError:
        reply["error"] = {"code": -32601, "message": "Method not found"}
    except (TypeError, ValueError, AttributeError):
        reply["error"] = {"code": -32602, "message": "Invalid parameters"}
    return reply


def serve(stdin: BinaryIO, stdout: BinaryIO) -> None:
    # Bytes with a bare "\n": a text-mode stdout on Windows would end lines with "\r\n".
    for line in iter(stdin.readline, b""):
        reply = handle_line(line)
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
            stdout.flush()


def main() -> int:
    serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
