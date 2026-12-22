"""Real claude.exe -> real ciel router (`serve`) -> loopback stub upstream.

The stub rejects the first long main turn as too long, so the CLI sends its own
compaction request through the router. With a window smaller than that request
the router has to summarize it in chunks; the old code forwarded it whole.

usage: python -I -X utf8 router_e2e.py <runtime-dir> <out.json>
"""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

runtime = Path(sys.argv[1]).resolve()
out_path = Path(sys.argv[2]).resolve()
root = Path(tempfile.mkdtemp(prefix="router-ctx-e2e-"))
tmp, cfg, work, claude_cfg = root / "tmp", root / "tmp" / "cfg", root / "workspace", root / "claude-config"
for folder in (tmp, cfg, work, claude_cfg):
    folder.mkdir(parents=True, exist_ok=True)
INSTRUCTION = "LICENSE-FIRST: read every fixture file, then report."
WINDOW = 80000  # the model's real limit: every larger request is rejected
for i in range(1, 11):
    (work / f"f{i}.txt").write_text("\n".join(f"STEP-{i} line {n} " + "data " * 30 for n in range(440)),
                                    encoding="utf-8")

rows, lock, state = [], threading.Lock(), {"rejected": False, "read": 0}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def block_text(body):
    return json.dumps({"system": body.get("system"), "messages": body.get("messages")}, ensure_ascii=False)


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, ctype, raw):
        self.send_response(status)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.reply(200, "application/json", json.dumps({"object": "list", "data": [{
            "id": "stub-model", "object": "model", "type": "chat", "context_window": WINDOW, "max_tokens": 4096,
            "capabilities": {"tool_calling": True, "thinking": True}}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if "count_tokens" in self.path:
            return self.reply(200, "application/json", b'{"input_tokens":100}')
        messages = body.get("messages") or []
        text = block_text(body)
        tools = len(body.get("tools") or [])
        size = len(text) // 4
        last = messages[-1].get("content") if messages else ""
        has_read = any(t.get("name") == "Read" for t in body.get("tools") or [])
        with lock:
            row = {"n": len(rows) + 1, "messages": len(messages), "tools": tools, "tokens_estimate": size,
                   "has_instruction": INSTRUCTION in text, "has_first_read": "STEP-1 line 0" in text,
                   "native_compact": "Your task is to create a detailed summary" in text,
                   "shape": [[m.get("role"), [("text:" + b.get("text", "")[:60].replace("\n", " ")) if b.get("type") == "text"
                              else b.get("type") for b in m["content"]] if isinstance(m.get("content"), list)
                              else "str:" + str(m.get("content"))[:60].replace("\n", " ")] for m in messages],
                   "system_tail": json.dumps(body.get("system"), ensure_ascii=False)[-600:]}
            rows.append(row)
        if size > WINDOW and state['read'] >= 10:  # history grew first, then the limit applies
            # Like the live gateway: HTTP 200 carrying an SSE error before any output.
            row["kind"] = "rejected"
            data = {"type": "error", "error": {"type": "invalid_request_error", "code": "context_length_exceeded",
                    "message": f"prompt is too long: {size} tokens > {WINDOW} maximum"}}
            return self.reply(200, "text/event-stream",
                              ("event: error\ndata: " + json.dumps(data) + "\n\n").encode())
        if not has_read or row["native_compact"]:
            row["kind"] = "summary"
            return self.message([{"type": "text", "text": f"<summary>FIXTURE-SUMMARY {INSTRUCTION}</summary>"}],
                                "end_turn", body)
        if state["read"] < 10 and not any(r.get("kind") == "rejected" for r in rows):
            state["read"] += 1
            row["kind"] = "read"
            return self.message([{"type": "tool_use", "id": f"toolu_{state['read']}", "name": "Read",
                                  "input": {"file_path": str(work / f"f{state['read']}.txt")}}], "tool_use", body)
        row["kind"] = "after-compaction"
        return self.message([{"type": "text", "text": "REPORT-DONE"}], "end_turn", body)

    def message(self, content, stop, body):
        msg = {"id": f"msg_{len(rows)}", "type": "message", "role": "assistant", "model": "stub-model",
               "content": content, "stop_reason": stop, "stop_sequence": None,
               "usage": {"input_tokens": 100, "output_tokens": 20}}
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


upstream_port, router_port = free_port(), free_port()
server = ThreadingHTTPServer(("127.0.0.1", upstream_port), Upstream)
threading.Thread(target=server.serve_forever, daemon=True).start()
(cfg / "config.json").write_text(json.dumps({
    "current_provider": "cielairouter", "language": "en",
    "providers": {"cielairouter": {"base_url": f"http://127.0.0.1:{upstream_port}", "api_key": "e2e-stub-key",
                                   "current_model": "stub-model", "context_window": WINDOW,
                                   "max_output_tokens": 4096, "request_timeout_ms": 120000}}}), encoding="utf-8")
env = {k: v for k, v in os.environ.items()
       if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE", "CODEX_", "OPENAI_"))}
env.update(TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(router_port),
           CIEL_RUNTIME_TEST_ISOLATED="1", CIEL_RUNTIME_LAUNCH_CWD=str(work))
router_log = open(root / "serve.out", "wb")
router = subprocess.Popen([sys.executable, str(runtime / "ciel_runtime.py"), "serve"], cwd=work, env=env,
                          stdout=router_log, stderr=subprocess.STDOUT)
try:
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{router_port}/health", timeout=2).read()
            break
        except OSError:
            time.sleep(0.3)
    cli_env = dict(env, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{router_port}",
                   ANTHROPIC_API_KEY="loopback-fixture-not-real", CLAUDE_CONFIG_DIR=str(claude_cfg),
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0",
                   CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK="1")
    done = subprocess.run(
        ["C:/Users/djlov/.local/bin/claude.exe", "-p", INSTRUCTION, "--model", "stub-model",
         "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions",
         "--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--tools", "Read"],
        cwd=work, env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=240)
    events = []
    for line in done.stdout.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("subtype") == "compact_boundary":
            events.append("compact_boundary")
        if item.get("type") == "result":
            events.append({"result": str(item.get("result"))[:160], "is_error": item.get("is_error")})
    logs = list(cfg.rglob("router.log"))
    log_lines = logs[0].read_text(encoding="utf-8", errors="replace").splitlines() if logs else []
    keep = ("context_compact", "compact_request", "compacted anthropic", "context_window_recovery")
    rejected_at = next((r["n"] for r in rows if r.get("kind") == "rejected"), len(rows))
    oversize = [r["n"] for r in rows if r.get("kind") == "rejected"]
    compaction = [r for r in rows if r["n"] > rejected_at and r.get("kind") == "summary"]
    answer = {"exit_code": done.returncode, "events": events, "window": WINDOW, "upstream_requests": rows,
              "rejected_requests": oversize, "compaction_requests": len(compaction),
              "largest_compaction_request": max((r["tokens_estimate"] for r in compaction), default=0),
              "router_log": [line[:220] for line in log_lines if any(k in line for k in keep)][:12],
              "temporary_state": str(root)}
    out_path.write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        print(r["n"], r.get("kind"), "msgs", r["messages"], "tools", r["tools"], "tok", r["tokens_estimate"],
              "instr", r["has_instruction"])
    print("exit", done.returncode, events)
    print("compaction requests", len(compaction), "largest", answer["largest_compaction_request"], "window", WINDOW)
    for line in answer["router_log"][:8]:
        print(line[:200])
    if not rows:
        print(done.stdout[-800:], done.stderr[-800:])
finally:
    router.terminate()  # this driver's own child only
    try:
        router.wait(timeout=10)
    except subprocess.TimeoutExpired:
        router.kill()
    router_log.close()
    server.shutdown()
    server.server_close()
