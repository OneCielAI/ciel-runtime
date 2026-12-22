"""What does the real CLI do when the upstream rejects a turn for context size?

Loopback stub only, dummy credential, isolated config. usage:
  python -I -X utf8 cli_probe.py <worktree> <form: canonical|wrapped|sse> <out.json>
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, sys.argv[1])
from ciel_runtime_support.context_summary_policy import compact_instruction_kind, native_compact_text  # noqa: E402

form, out_path = sys.argv[2], Path(sys.argv[3]).resolve()
root = Path(tempfile.mkdtemp(prefix="ctx-probe-"))
(root / "workspace").mkdir()
(root / "config").mkdir()
for i in range(1, 9):
    (root / "workspace" / f"f{i}.txt").write_text(f"STEP-{i}\n" + "x" * 1500, encoding="utf-8")

OVERFLOW = ("Your request resulted in more tokens than this model's maximum context length allows. "
            "Please reduce the length of the messages or run compaction.")
rows, lock, state = [], threading.Lock(), {"main": 0, "errored": False}


def texts(message):
    content = message.get("content")
    if isinstance(content, str):
        return [content]
    return [b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, ctype, raw):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.reply(200, "application/json", json.dumps({"data": [{"id": "claude-fixture"}]}).encode())

    def do_HEAD(self):
        self.reply(200, "application/json", b"")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
        if self.path.split("?")[0].endswith("count_tokens"):
            return self.reply(200, "application/json", b'{"input_tokens":100}')
        messages = body.get("messages", [])
        last = messages[-1] if messages else {}
        instruction = native_compact_text(last.get("content"))
        kind = compact_instruction_kind(instruction)
        compactish = "detailed summary" in instruction
        with lock:
            state["main"] += 1
            n = state["main"]
        rows.append({"n": n, "messages": len(messages), "tools": len(body.get("tools") or []),
                     "max_tokens": body.get("max_tokens"), "ciel_compact_kind": kind,
                     "summary_request": compactish, "last_role": last.get("role"),
                     "last_text_head": instruction[:120], "last_text_tail": instruction[-120:],
                     "first_text": " | ".join(texts(messages[0]))[-200:] if messages else "",
                     "instruction": instruction if compactish else ""})
        if form == "sse-persist" and len(messages) >= 14 and not compactish:
            return self.error()
        if form not in ("sse-persist", "usage") and n == 7:
            state["errored"] = True
            return self.error()
        if n > 30:
            return self.message([{"type": "text", "text": "stop"}], "end_turn", body)
        if compactish:
            return self.message([{"type": "text", "text": "<analysis>a</analysis>\n<summary>FIXTURE-SUMMARY</summary>"}],
                                "end_turn", body)
        if not state["errored"] and n <= 6:
            return self.message([{"type": "tool_use", "id": f"toolu_{n}", "name": "Read",
                                  "input": {"file_path": str(root / "workspace" / f"f{n}.txt")}}], "tool_use", body)
        return self.message([{"type": "text", "text": "done"}], "end_turn", body)

    def error(self):
        if form == "sse-canonical":
            data = {"type": "error", "error": {"type": "invalid_request_error",
                    "message": "prompt is too long: 5000000 tokens > 1000000 maximum"}}
            return self.reply(200, "text/event-stream", ("event: error\ndata: " + json.dumps(data) + "\n\n").encode())
        if form == "translated":
            raw = {"type": "error", "error": {"type": "invalid_request_error", "message": "prompt is too long: " + OVERFLOW}}
            return self.reply(400, "application/json", json.dumps(raw).encode())
        if form == "canonical":
            raw = {"type": "error", "error": {"type": "invalid_request_error",
                   "message": "prompt is too long: 5000000 tokens > 1000000 maximum"}}
            return self.reply(400, "application/json", json.dumps(raw).encode())
        nested = {"error": {"message": OVERFLOW, "type": "invalid_request_error", "code": "context_length_exceeded"}}
        if form == "wrapped":
            raw = {"type": "error", "error": {"type": "api_error",
                   "message": "upstream 400 Bad Request: " + json.dumps(nested)}}
            return self.reply(400, "application/json", json.dumps(raw).encode())
        data = {"type": "error", "error": {"type": "invalid_request_error", "message": OVERFLOW,
                "code": "context_length_exceeded"}}
        return self.reply(200, "text/event-stream",
                          ("event: error\ndata: " + json.dumps(data) + "\n\n").encode())

    def message(self, content, stop, body):
        msg = {"id": f"msg_{len(rows)}", "type": "message", "role": "assistant", "model": "claude-fixture",
               "content": content, "stop_reason": stop, "stop_sequence": None,
               "usage": {"input_tokens": 950000 if form == "usage" and len(rows) == 4 else 100, "output_tokens": 20}}
        if not body.get("stream"):
            return self.reply(200, "application/json", json.dumps(msg).encode())
        chunks = []

        def event(name, data):
            chunks.append(f"event: {name}\ndata: {json.dumps(data)}\n\n")

        event("message_start", {"type": "message_start", "message": {**msg, "content": [], "stop_reason": None}})
        for i, block in enumerate(content):
            empty = {"input": {}} if block["type"] == "tool_use" else {"text": ""}
            event("content_block_start", {"type": "content_block_start", "index": i, "content_block": {**block, **empty}})
            delta = ({"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
                     if block["type"] == "tool_use" else {"type": "text_delta", "text": block["text"]})
            event("content_block_delta", {"type": "content_block_delta", "index": i, "delta": delta})
            event("content_block_stop", {"type": "content_block_stop", "index": i})
        event("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                                "usage": {"output_tokens": 20}})
        event("message_stop", {"type": "message_stop"})
        return self.reply(200, "text/event-stream", "".join(chunks).encode())


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
env = {k: v for k, v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE"))}
env.update(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}",
           ANTHROPIC_API_KEY="loopback-fixture-not-real", CLAUDE_CONFIG_DIR=str(root / "config"),
           CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0")
for extra in sys.argv[4:]:
    key, _, value = extra.partition("=")
    env[key] = value
cmd = ["C:/Users/djlov/.local/bin/claude.exe", "-p", "LICENSE-FIRST: read the fixture files.",
       "--model", "claude-fixture", "--output-format", "stream-json", "--verbose",
       "--permission-mode", "bypassPermissions", "--setting-sources", "", "--strict-mcp-config",
       "--mcp-config", '{"mcpServers":{}}', "--tools", "Read"]
try:
    p = subprocess.run(cmd, cwd=root / "workspace", env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=150)
    stream = []
    for line in p.stdout.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("type") == "system" or o.get("type") == "result":
            stream.append({k: (str(v)[:200] if k in {"result", "content"} else v) for k, v in o.items()
                           if k in {"type", "subtype", "result", "is_error", "status", "compact_metadata", "content"}})
    answer = {"form": form, "exit_code": p.returncode, "requests": rows, "events": stream,
              "stderr": p.stderr[-600:], "temporary_state": str(root)}
    out_path.write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        print(r["n"], "msgs", r["messages"], "tools", r["tools"], "max", r["max_tokens"],
              "kind", r["ciel_compact_kind"], "summary_req", r["summary_request"])
    print("exit", p.returncode, json.dumps(stream, ensure_ascii=False)[:900])
finally:
    server.shutdown()
    server.server_close()
