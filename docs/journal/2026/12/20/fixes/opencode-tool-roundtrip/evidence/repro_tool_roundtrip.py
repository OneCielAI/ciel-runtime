"""Repro (scratch): OpenCode renames Claude Code's Bash/Read to bash/read upstream;
does the router hand the model's bash/read calls back to Claude Code as Bash/Read?

Drives the router's own functions with the exact body the router builds
(normalize_request_for_provider_wire) and a stub upstream SSE / JSON / chat
answer. No network, no credentials, isolated state.

usage: python -I -X utf8 repro_tool_roundtrip.py <repo root>
"""
import io
import json
import os
import sys
import tempfile

root = sys.argv[1]
for name in [n for n in os.environ if n.startswith("CIEL_RUNTIME_")]:
    del os.environ[name]
temp = tempfile.mkdtemp(prefix="tool-roundtrip-")
os.makedirs(os.path.join(temp, "workspace"))
os.environ.update(CIEL_RUNTIME_CONFIG_DIR=temp, CIEL_RUNTIME_TEST_ISOLATED="1",
                  CIEL_RUNTIME_LAUNCH_CWD=os.path.join(temp, "workspace"))
sys.path.insert(0, root)
import copy  # noqa: E402

import ciel_runtime  # noqa: E402

CLIENT_TOOLS = [
    {"name": "Bash", "description": "run shell", "input_schema": {
        "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    {"name": "Read", "description": "read file", "input_schema": {
        "type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]}},
]


def sse(event, payload):
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n".encode()


def upstream_sse(calls):
    out = [sse("message_start", {"type": "message_start", "message": {
        "id": "msg", "type": "message", "role": "assistant", "content": [], "model": "m"}})]
    for i, (name, args) in enumerate(calls):
        out += [sse("content_block_start", {"type": "content_block_start", "index": i, "content_block": {
                    "type": "tool_use", "id": f"toolu_{i}", "name": name, "input": {}}}),
                sse("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {
                    "type": "input_json_delta", "partial_json": json.dumps(args)}}),
                sse("content_block_stop", {"type": "content_block_stop", "index": i})]
    out += [sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                                  "usage": {"output_tokens": 3}}),
            sse("message_stop", {"type": "message_stop"})]
    return b"".join(out)


def emitted_names(raw):
    names = []
    for block in raw.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                payload = json.loads(line[5:].strip())
                content = payload.get("content_block") or {}
                if payload.get("type") == "content_block_start" and content.get("type") == "tool_use":
                    names.append(content["name"])
    return names


class Handler:
    def __init__(self):
        self.wfile = io.BytesIO()
        self.headers = {}


report = {}
for provider in ("opencode", "opencode-go"):
    pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
    pcfg["api_key"] = "stub-key"
    body = {"model": pcfg.get("model") or "m", "max_tokens": 64, "stream": True,
            "messages": [{"role": "user", "content": "go"}], "tools": copy.deepcopy(CLIENT_TOOLS)}
    wire = ciel_runtime.normalize_request_for_provider_wire(provider, pcfg, body)
    handler = Handler()
    ciel_runtime._rebatch_anthropic_sse_text(
        handler, io.BytesIO(upstream_sse([("read", {"file_path": "a.txt"}), ("bash", {"command": "echo hi"})])),
        "m", source_body=__import__('ciel_runtime_support.tool_response_names', fromlist=['client_tool_body']).client_tool_body(wire, body),
        preserve_thinking=ciel_runtime.preserves_anthropic_thinking_contract(provider, pcfg),
        normalize_tool_use=ciel_runtime.should_normalize_anthropic_stream_tool_use(provider, pcfg),
        provider=provider)
    report[provider] = {
        "client_tools": [t["name"] for t in CLIENT_TOOLS],
        "upstream_tools": [t.get("name") for t in wire.get("tools") or []],
        "normalize_tool_use": ciel_runtime.should_normalize_anthropic_stream_tool_use(provider, pcfg),
        "sse_emitted_to_client": emitted_names(handler.wfile.getvalue().decode()),
    }
print(json.dumps(report, indent=2))
