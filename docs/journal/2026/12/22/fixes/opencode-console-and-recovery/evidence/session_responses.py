"""Project a real session's shape onto the Responses wire (local only, no content printed).

usage: python -I session_responses.py <code root> <transcript.jsonl>
"""
import json
import os
import re
import sys
import tempfile
import time

os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ciel-resp-")
sys.path.insert(0, sys.argv[1])
from ciel_runtime_support.protocols.claude_client_responses import localize_for_responses  # noqa: E402
from ciel_runtime_support.protocols.openai_responses import anthropic_messages_to_openai_responses  # noqa: E402

messages = []
for line in open(sys.argv[2], encoding="utf-8", errors="replace"):
    try:
        row = json.loads(line)
    except ValueError:
        continue
    if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
        messages = []
        continue
    message = row.get("message")
    if row.get("isSidechain") or row.get("type") not in ("user", "assistant") or not isinstance(message, dict):
        continue
    content = message.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content or [])
    if not blocks:
        continue
    ident = message.get("id") if row["type"] == "assistant" else None
    # Claude Code rejoins one API message whose rows are split by its tool results.
    same = next((m for m in reversed(messages[-12:]) if ident and m.get("id") == ident), None)
    if same is not None:
        same["content"].extend(blocks)
    elif messages and messages[-1]["role"] == row["type"]:
        messages[-1]["content"].extend(blocks)
        if ident:
            messages[-1]["id"] = ident
    else:
        messages.append({"role": row["type"], "content": blocks, **({"id": ident} if ident else {})})
merged = []
for message in messages:
    message.pop("id", None)
    if merged and merged[-1]["role"] == message["role"]:
        merged[-1]["content"].extend(message["content"])
    else:
        merged.append(message)
messages = merged
# Claude Code sends each user turn's tool results first.
for message in messages:
    if message["role"] == "user":
        message["content"].sort(key=lambda block: block.get("type") != "tool_result")
body = {"model": "m", "max_tokens": 8192, "stream": True, "messages": messages, "system": "s",
        "context_management": {"edits": []}, "thinking": {"type": "adaptive"}}
kinds = sorted({block.get("type") for message in messages for block in message["content"]})
calls = {block["id"] for m in messages for block in m["content"] if block.get("type") == "tool_use"}
results = {block["tool_use_id"] for m in messages for block in m["content"] if block.get("type") == "tool_result"}
print("messages", len(messages), "block_types", kinds, "calls_without_result", len(calls - results))
started = time.perf_counter()
try:
    request = anthropic_messages_to_openai_responses(localize_for_responses(body), "m", strict=True)
    print("projected items", len(request["input"]), "seconds", round(time.perf_counter() - started, 2))
except (TypeError, ValueError) as error:
    print("REFUSED", re.sub(r"toolu_\w+|call_\w+", "<id>", str(error))[:200])
