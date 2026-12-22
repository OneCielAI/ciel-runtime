"""Real claude.exe -> real ciel router (`serve`) -> loopback stub, provider opencode.

One Chat model and one Responses model. The stub records path, model and fields.
Dummy key, temp state only. usage: python -I -X utf8 e2e_opencode.py <runtime> <out.json>
"""
import json, os, socket, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

runtime, out_path = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
results = {}
for model in (sys.argv[3].split(",") if len(sys.argv) > 3 else ("deepseek-v4.1-flash", "subq-savant-1.4-free", "")):
    root = Path(tempfile.mkdtemp(prefix="opencode-e2e-"))
    tmp, cfg, work, claude_cfg = root / "tmp", root / "tmp" / "cfg", root / "workspace", root / "claude-config"
    for folder in (tmp, cfg, work, claude_cfg):
        folder.mkdir(parents=True, exist_ok=True)
    (work / "a.txt").write_text("alpha", encoding="utf-8")
    rows = []

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, ctype, raw):
            self.send_response(status)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.send(200, "application/json", json.dumps({"object": "list", "data": [
                {"id": m, "object": "model"} for m in ("deepseek-v4.1-flash", "subq-savant-1.4-free", "claude-sonnet-4-6")
            ]}).encode())

        def sse(self, events):
            self.send(200, "text/event-stream", "".join(
                (f"event: {name}\n" if name else "") + f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n"
                for name, data in events).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
            done = "alpha" in json.dumps(body.get("messages") or body.get("input") or [])
            rows.append({"path": self.path, "model": body.get("model"), "stream": bool(body.get("stream")),
                         "fields": sorted(body), "has_tool_result": done})
            names = [t.get("name") or (t.get("function") or {}).get("name") for t in body.get("tools") or []]
            read = next((n for n in names if str(n).lower() == "read"), None)
            args = json.dumps({"file_path": str(work / "a.txt")})
            tool = bool(read) and not done
            if self.path.endswith("/chat/completions"):
                message = ({"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function",
                            "function": {"name": read, "arguments": args}}]} if tool
                           else {"role": "assistant", "content": "E2E-DONE"})
                finish = "tool_calls" if tool else "stop"
                if not body.get("stream"):
                    return self.send(200, "application/json", json.dumps({"id": "c1", "object": "chat.completion",
                        "model": body.get("model"), "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}}).encode())
                delta = dict(message)
                if tool:
                    delta["tool_calls"] = [{"index": 0, **message["tool_calls"][0]}]
                return self.sse([("", {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                                       "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}),
                                 ("", {"id": "c1", "object": "chat.completion.chunk", "model": body.get("model"),
                                       "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
                                       "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}}),
                                 ("", "[DONE]")])
            item = ({"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": read,
                     "arguments": args, "status": "completed"} if tool else
                    {"type": "message", "id": "msg_1", "status": "completed", "role": "assistant",
                     "content": [{"type": "output_text", "text": "E2E-DONE", "annotations": []}]})
            if len(rows) <= 3:
                rows[-1]["debug"] = {"read": read, "tool": tool, "input_types": [i.get("type") for i in body.get("input") or []],
                                     "outputs": [str(i.get("output"))[:160] for i in body.get("input") or [] if i.get("type") == "function_call_output"]}
            response = {"id": "resp_1", "object": "response", "status": "completed", "model": body.get("model"),
                        "output": [item], "usage": {"input_tokens": 10, "output_tokens": 3, "total_tokens": 13,
                                                     "input_tokens_details": {"cached_tokens": 0},
                                                     "output_tokens_details": {"reasoning_tokens": 0}}}
            if not body.get("stream"):
                return self.send(200, "application/json", json.dumps(response).encode())
            events = [("response.created", {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}})]
            added = {**item, "status": "in_progress", **({"arguments": ""} if tool else {"content": []})}
            events.append(("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": added}))
            if tool:
                events += [("response.function_call_arguments.delta", {"type": "response.function_call_arguments.delta", "output_index": 0, "item_id": "fc_1", "delta": args}),
                           ("response.function_call_arguments.done", {"type": "response.function_call_arguments.done", "output_index": 0, "item_id": "fc_1", "arguments": args})]
            else:
                part = {"type": "output_text", "text": "", "annotations": []}
                events += [("response.content_part.added", {"type": "response.content_part.added", "output_index": 0, "item_id": "msg_1", "content_index": 0, "part": part}),
                           ("response.output_text.delta", {"type": "response.output_text.delta", "output_index": 0, "item_id": "msg_1", "content_index": 0, "delta": "E2E-DONE"}),
                           ("response.output_text.done", {"type": "response.output_text.done", "output_index": 0, "item_id": "msg_1", "content_index": 0, "text": "E2E-DONE"})]
            events += [("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
                       ("response.completed", {"type": "response.completed", "response": response})]
            if len(rows) > 12:
                return self.send(400, "application/json", b'{"error":{"message":"e2e stop"}}')
            for number, (_, data) in enumerate(events):
                data["sequence_number"] = number
            return self.sse(events)

    ports = []
    for _ in range(2):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0)); ports.append(probe.getsockname()[1])
    server = ThreadingHTTPServer(("127.0.0.1", ports[0]), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (cfg / "config.json").write_text(json.dumps({"current_provider": "opencode", "language": "en", "providers": {
        "opencode": {"base_url": f"http://127.0.0.1:{ports[0]}/inference", "api_key": "e2e-stub-key",
                     "current_model": model, "request_timeout_ms": 60000}}}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE", "CODEX_", "OPENAI_"))}
    env.update(TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(ports[1]),
               CIEL_RUNTIME_TEST_ISOLATED="1", CIEL_RUNTIME_LAUNCH_CWD=str(work), CIEL_RUNTIME_LOG_LEVEL="DEBUG")
    log = open(root / "serve.out", "wb")
    router = subprocess.Popen([sys.executable, str(runtime / "ciel_runtime.py"), "serve"], cwd=work, env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{ports[1]}/health", timeout=2).read(); break
            except OSError:
                time.sleep(0.3)
        cli_env = dict(env, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{ports[1]}", ANTHROPIC_API_KEY="loopback-fixture-not-real",
                       CLAUDE_CONFIG_DIR=str(claude_cfg), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_MAX_RETRIES="0")
        alias = f"ciel-runtime-opencode-{model or 'model'}"
        command = ["<home>/.local/bin/claude.exe", "-p", "Read a.txt and report.", "--model", alias,
             "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions", "--setting-sources", "",
             "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--tools", "Read"]
        try:
            done = subprocess.run(command, cwd=work, env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=90)
        except subprocess.TimeoutExpired as expired:
            done = subprocess.CompletedProcess(command, -9, str(expired.stdout or ""), "TIMEOUT")
        final = [json.loads(l) for l in done.stdout.splitlines() if l.startswith('{"') and '"type":"result"' in l]
        logs = list(cfg.rglob("router.log"))
        lines = logs[0].read_text(encoding="utf-8", errors="replace").splitlines() if logs else []
        results[model or "(empty)"] = {"exit": done.returncode, "result": str(final[-1].get("result"))[:200] if final else done.stderr[-300:],
            "upstream": rows, "router": [l[:220] for l in lines if "WARN" in l or "ERROR" in l or '" 400' in l][:8]}
    finally:
        router.terminate()
        try: router.wait(timeout=10)
        except subprocess.TimeoutExpired: router.kill()
        log.close(); server.shutdown(); server.server_close()
    r = results[model or "(empty)"]
    print(model or "(empty)", "exit", r["exit"], "result", r["result"][:90])
    for row in r["upstream"][:8]:
        print("   ", row["path"], row["model"], "tool_result" if row["has_tool_result"] else "")
    for row in r["upstream"][:3]:
        print("    debug", row.get("debug"))
    for line in r["router"][:4]:
        print("    log", line[:170])
out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
