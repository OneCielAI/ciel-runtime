"""E2E: a real `ciel_runtime.py serve` router with the OpenCode provider pointed at a
loopback stub upstream. No credentials (stub key), isolated config under TEMP.

Claude Code declares Bash/Read. The stub records the tool names the router sent
upstream and answers every turn with calls to lower-case read/bash, the names
OpenCode's gate made the model see. The driver reports, per wire, what the
router sent upstream and which tool names reached the client.

usage: python -I -X utf8 e2e_router_tool_names.py <runtime dir> <out.json>
"""
import copy
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RUNTIME, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
SEEN = []


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sse(handler, frames):
    handler.send_response(200)
    handler.send_header("content-type", "text/event-stream")
    handler.end_headers()
    for frame in frames:
        handler.wfile.write(frame.encode())
        handler.wfile.flush()


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        data = json.dumps({"data": []}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        tools = [t.get("name") or (t.get("function") or {}).get("name") for t in body.get("tools") or []]
        SEEN.append({"path": self.path, "upstream_tools": tools, "stream": body.get("stream")})
        if self.path.endswith("/chat/completions"):
            calls = [{"index": i, "id": f"call_{i}", "type": "function",
                      "function": {"name": name, "arguments": json.dumps(args)}}
                     for i, (name, args) in enumerate((("read", {"file_path": "a.txt"}),
                                                       ("bash", {"command": "echo hi"})))]
            chunks = [{"id": "c", "object": "chat.completion.chunk", "model": body.get("model"),
                       "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": calls}}]},
                      {"id": "c", "object": "chat.completion.chunk", "model": body.get("model"),
                       "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                       "usage": {"prompt_tokens": 5, "completion_tokens": 5}}]
            sse(self, [f"data: {json.dumps(c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"])
            return
        if not body.get("stream"):
            data = json.dumps({"id": "msg", "type": "message", "role": "assistant", "model": body.get("model"),
                               "content": [{"type": "tool_use", "id": f"t{i}", "name": n, "input": a}
                                           for i, (n, a) in enumerate((("read", {"file_path": "a.txt"}),
                                                                       ("bash", {"command": "echo hi"})))],
                               "stop_reason": "tool_use", "usage": {"input_tokens": 5, "output_tokens": 5}}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        frames = [("message_start", {"type": "message_start", "message": {
            "id": "msg", "type": "message", "role": "assistant", "content": [], "model": body.get("model"),
            "stop_reason": None, "usage": {"input_tokens": 5, "output_tokens": 1}}})]
        for i, (name, args) in enumerate((("read", {"file_path": "a.txt"}), ("bash", {"command": "echo hi"}))):
            frames += [("content_block_start", {"type": "content_block_start", "index": i, "content_block": {
                           "type": "tool_use", "id": f"toolu_{i}", "name": name, "input": {}}}),
                       ("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {
                           "type": "input_json_delta", "partial_json": json.dumps(args)}}),
                       ("content_block_stop", {"type": "content_block_stop", "index": i})]
        frames += [("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"},
                                      "usage": {"output_tokens": 5}}),
                   ("message_stop", {"type": "message_stop"})]
        sse(self, [f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in frames])


def client_names(raw):
    if raw.lstrip().startswith("{"):
        return [b.get("name") for b in json.loads(raw).get("content", []) if b.get("type") == "tool_use"]
    names = []
    for block in raw.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data:"):
                try:
                    payload = json.loads(line[5:].strip())
                except ValueError:
                    continue
                block_start = payload.get("content_block") or {}
                if payload.get("type") == "content_block_start" and block_start.get("type") == "tool_use":
                    names.append(block_start.get("name"))
    return names


def main():
    stub_port, router_port = free_port(), free_port()
    server = ThreadingHTTPServer(("127.0.0.1", stub_port), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = Path(tempfile.mkdtemp(prefix="tool-names-e2e-"))
    config_dir, workspace = root / "config", root / "workspace"
    config_dir.mkdir()
    workspace.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE"))}
    env.update(CIEL_RUNTIME_CONFIG_DIR=str(config_dir), CIEL_RUNTIME_TEST_ISOLATED="1",
               CIEL_RUNTIME_ROUTER_PORT=str(router_port), CIEL_RUNTIME_LAUNCH_CWD=str(workspace),
               CIEL_RUNTIME_ROUTER_WORKSPACE=str(workspace), TEMP=str(root), TMP=str(root))
    for key in list(os.environ):
        if key.startswith("CIEL_RUNTIME_"):
            del os.environ[key]
    os.environ.update({key: value for key, value in env.items() if key.startswith("CIEL_RUNTIME_")})
    sys.path.insert(0, str(RUNTIME))
    import ciel_runtime  # noqa: E402 - only for DEFAULT_CONFIG
    results = {}
    for label, model in (("anthropic_messages", "claude-sonnet-4-6"), ("openai_chat", "deepseek-v4-flash"),
                         ("anthropic_json", "claude-sonnet-4-6"), ("go_anthropic_messages", "claude-sonnet-4-6")):
        provider = "opencode-go" if label.startswith("go_") else "opencode"
        streaming = label != "anthropic_json"
        router_port = free_port()
        config_dir = root / label
        config_dir.mkdir()
        env["CIEL_RUNTIME_CONFIG_DIR"] = str(config_dir)
        env["CIEL_RUNTIME_ROUTER_PORT"] = str(router_port)
        pcfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
        pcfg.update(base_url=f"http://127.0.0.1:{stub_port}", api_key="stub-key-0000", model=model,
                    current_model=model, stream_enabled=streaming,
                    endpoint_overrides={model: "anthropic" if "anthropic" in label else "chat"})
        config = {"current_provider": provider, "providers": {provider: pcfg}}
        (config_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
        log = open(root / f"router-{label}.log", "w", encoding="utf-8")
        router = subprocess.Popen([sys.executable, "-X", "utf8", str(RUNTIME / "ciel_runtime.py"), "serve"],
                                  cwd=str(workspace), env={**env, "PYTHONNOUSERSITE": "1"}, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 60
            while time.time() < deadline:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{router_port}/health", timeout=2) as reply:
                        health = json.load(reply)
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                raise SystemExit("router did not start; see " + str(root))
            SEEN.clear()
            request = {"model": model, "max_tokens": 256, "stream": streaming,
                       "messages": [{"role": "user", "content": "read a.txt then echo hi"}],
                       "tools": [
                           {"name": "Bash", "description": "run shell", "input_schema": {
                               "type": "object", "properties": {"command": {"type": "string"}},
                               "required": ["command"]}},
                           {"name": "Read", "description": "read file", "input_schema": {
                               "type": "object", "properties": {"file_path": {"type": "string"}},
                               "required": ["file_path"]}}]}
            req = urllib.request.Request(f"http://127.0.0.1:{router_port}/v1/messages",
                                         data=json.dumps(request).encode(), method="POST",
                                         headers={"content-type": "application/json",
                                                  "x-api-key": "stub-key-0000", "anthropic-version": "2023-06-01"})
            with urllib.request.urlopen(req, timeout=60) as reply:
                raw = reply.read().decode("utf-8", "replace")
            results[label] = {"router_version": health.get("version"), "model": model,
                              "upstream": list(SEEN), "client_received_tool_names": client_names(raw)}
        finally:
            router.terminate()
            try:
                router.wait(15)
            except subprocess.TimeoutExpired:
                router.kill()
            log.close()
    server.shutdown()
    OUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    for label, result in results.items():
        assert result["client_received_tool_names"] == ["Read", "Bash"], (label, result)
        assert result["upstream"], (label, "no upstream request")
        assert all(row["upstream_tools"] == ["bash", "read"] for row in result["upstream"]), (label, result)


if __name__ == "__main__":
    main()
