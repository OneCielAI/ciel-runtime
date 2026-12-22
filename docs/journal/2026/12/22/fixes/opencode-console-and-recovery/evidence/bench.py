"""Time the OpenAI Chat request build on a real session shape (local only).

Usage: python -I bench.py <code root> <transcript.jsonl>
Prints sizes and timings only; no message content.
"""
import json
import os
import sys
import tempfile
import time

for key in list(os.environ):
    if key.startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_")):
        del os.environ[key]
os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
os.environ["CIEL_RUNTIME_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ciel-bench-")

root, transcript = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)
import ciel_runtime  # noqa: E402

messages = []
for line in open(transcript, encoding="utf-8", errors="replace"):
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
    blocks = [b for b in blocks if b.get("type") not in ("thinking", "redacted_thinking")]
    if not blocks:
        continue
    if messages and messages[-1]["role"] == row["type"]:
        messages[-1]["content"].extend(blocks)
    else:
        messages.append({"role": row["type"], "content": blocks})

config = dict(ciel_runtime.provider_default_configurations()["opencode"])
config["current_model"] = "deepseek-v4.1-flash"
config.update(context_window=1000000, context_limit=1000000)
config["api_key"] = "bench-dummy"
body = {"model": "deepseek-v4.1-flash", "max_tokens": 8192, "stream": True,
        "messages": messages, "system": "bench system prompt", "tools": []}
print("messages", len(messages), "estimated_tokens", ciel_runtime.estimate_tokens(body), flush=True)
started = time.perf_counter()
request = ciel_runtime.openai_compatible_chat_request("opencode", "deepseek-v4.1-flash", body, config, stream=True)
print("build_seconds", round(time.perf_counter() - started, 2))
import hashlib
print("request_sha256", hashlib.sha256(json.dumps(request, ensure_ascii=False, sort_keys=True).encode("utf-8", "surrogatepass")).hexdigest())
print("out_messages", len(request["messages"]), "out_tokens",
      ciel_runtime.estimate_tokens({"messages": request["messages"], "tools": request.get("tools") or []}))
