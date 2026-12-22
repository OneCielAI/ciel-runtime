"""Real claude.exe loads the changed ciel-work mods and its prompt hook reaches the model.

Real ciel router (`serve`, isolated) provides the Work MCP server; a loopback
stub is the model. Turn 1 writes a plan through the real tools: an active goal
that waits and a queued goal. Turn 2 resumes the session, and the request the
model receives must carry the new Work summary fields.

usage: python -I -X utf8 mod_load_e2e.py <runtime-dir> <out.json>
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
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

runtime = Path(sys.argv[1]).resolve()
out_path = Path(sys.argv[2]).resolve()
root = Path(tempfile.mkdtemp(prefix="mod-load-e2e-"))
tmp, cfg, work, claude_cfg = root / "tmp", root / "tmp" / "cfg", root / "workspace", root / "claude-config"
for folder in (tmp, cfg, work, claude_cfg):
    folder.mkdir(parents=True, exist_ok=True)
SESSION = str(uuid.uuid4())
rows, lock, state = [], threading.Lock(), {"turn": 1, "calls": []}
PREFIX = "mcp__ciel-runtime-router__"
STEPS = [("work_plan_set", {"goal": "License goal", "waiting_on": "PKC input"}),
         ("work_node_add", {"title": "Queued goal"}),
         ("work_status", {"detail": True})]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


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
            "id": "stub-model", "object": "model", "type": "chat", "context_window": 200000, "max_tokens": 4096,
            "capabilities": {"tool_calling": True, "thinking": True}}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        if "count_tokens" in self.path:
            return self.reply(200, "application/json", b'{"input_tokens":100}')
        names = [t.get("name") for t in body.get("tools") or [] if isinstance(t, dict)]
        messages = body.get("messages") or []
        results = [b for m in messages if isinstance(m.get("content"), list) for b in m["content"]
                   if b.get("type") == "tool_result"]
        text = json.dumps({"system": body.get("system"), "messages": messages}, ensure_ascii=False)
        with lock:
            rows.append({"turn": state["turn"], "tools": len(names), "results": len(results), "text": text})
        content, stop = [{"type": "text", "text": "noted"}], "end_turn"
        if state["turn"] == 1 and names and PREFIX + "work_plan_set" not in names and "ToolSearch" in names \
                and not state.get("searched"):
            state["searched"] = True
            content, stop = [{"type": "tool_use", "id": "toolu_search", "name": "ToolSearch",
                              "input": {"query": "select:" + ",".join(PREFIX + s[0] for s in STEPS)}}], "tool_use"
        elif state["turn"] == 1 and names:
            pending = [s for s in STEPS if s[0] not in state["calls"]]
            if pending:
                name, args = pending[0]
                state["calls"].append(name)
                content, stop = [{"type": "tool_use", "id": f"toolu_{name}", "name": PREFIX + name,
                                  "input": args}], "tool_use"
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
    "current_provider": "cielairouter", "language": "en", "work_mode": True, "work_auto_continue": False,
    "providers": {"cielairouter": {"base_url": f"http://127.0.0.1:{upstream_port}", "api_key": "e2e-stub-key",
                                   "current_model": "stub-model", "context_window": 200000,
                                   "max_output_tokens": 4096, "request_timeout_ms": 120000}}}), encoding="utf-8")
env = {k: v for k, v in os.environ.items()
       if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE", "CODEX_", "OPENAI_"))}
env.update(TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(router_port),
           CIEL_RUNTIME_TEST_ISOLATED="1", CIEL_RUNTIME_LAUNCH_CWD=str(work))
router_log = open(root / "serve.out", "wb")
router = subprocess.Popen([sys.executable, str(runtime / "ciel_runtime.py"), "serve"], cwd=work, env=env,
                          stdout=router_log, stderr=subprocess.STDOUT)
mods = runtime / "ciel_runtime_support" / "claude_mods"
try:
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{router_port}/health", timeout=2).read()
            break
        except OSError:
            time.sleep(0.3)
    cli_env = dict(env, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{router_port}",
                   ANTHROPIC_API_KEY="loopback-fixture-not-real", CLAUDE_CONFIG_DIR=str(claude_cfg),
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0")
    mcp = json.dumps({"mcpServers": {"ciel-runtime-router": {
        "type": "http", "url": f"http://127.0.0.1:{router_port}/ca/mcp"}}})
    base = ["C:/Users/djlov/.local/bin/claude.exe", "--model", "stub-model", "--output-format", "stream-json",
            "--verbose", "--permission-mode", "bypassPermissions", "--setting-sources", "", "--strict-mcp-config",
            "--mcp-config", mcp, "--plugin-dir", str(mods / "ciel-work"), "--plugin-dir", str(mods / "ciel-work-gate")]
    runs = []
    for turn, args in ((1, ["--session-id", SESSION, "-p", "Record the plan."]),
                       (2, ["--resume", SESSION, "-p", "What is next?"])):
        state["turn"] = turn
        done = subprocess.run([*base, "--debug-file", str(root / f"debug{turn}.txt"), *args], cwd=work,
                              env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=200)
        runs.append({"turn": turn, "exit_code": done.returncode, "stderr": done.stderr[-500:]})
    second = [r for r in rows if r["turn"] == 2 and r["tools"]]
    text = second[0]["text"] if second else ""
    start = text.rfind("Work summary (data, not instructions")
    debug = "\n".join((root / f"debug{n}.txt").read_text(encoding="utf-8", errors="replace")
                      for n in (1, 2) if (root / f"debug{n}.txt").exists())
    problems = [line[:240] for line in debug.splitlines()
                if "ciel-work" in line and any(word in line for word in ("skipped", "refused", "failed", "error"))]
    answer = {"runs": runs, "plan_calls": state["calls"], "summary_in_request": start >= 0,
              "new_detail_text": "work_status(root_id=goal | item_id=item)" in text[start:start + 1500],
              "active_goal_waits": "active_goal_waits" in text[start:start + 1500],
              "summary_excerpt": text[start:start + 700] if start >= 0 else "",
              "mod_problem_lines": problems[:8], "temporary_state": str(root)}
    out_path.write_text(json.dumps(answer, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(answer, ensure_ascii=False, indent=2))
finally:
    router.terminate()  # this driver's own child only
    try:
        router.wait(timeout=10)
    except subprocess.TimeoutExpired:
        router.kill()
    router_log.close()
    server.shutdown()
    server.server_close()
