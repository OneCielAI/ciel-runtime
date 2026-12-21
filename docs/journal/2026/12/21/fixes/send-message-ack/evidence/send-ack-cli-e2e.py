"""Run the real native CLI against a loopback-only scripted model; real Agent/SendMessage tools."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

runtime = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).resolve()
root = Path(tempfile.mkdtemp(prefix="send-ack-native-"))
(root / "workspace").mkdir()
(root / "config").mkdir()
requests = []
acks = []
accepted = threading.Event()


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        raw = json.dumps({"data": [{"id": "claude-fixture"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}"
        )
        if self.path.endswith("count_tokens"):
            raw = b'{"input_tokens":100}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(raw)
            return
        messages = body.get("messages", [])
        agent = self.headers.get("x-claude-code-agent-id", "")
        results = []
        uses = []
        for message in messages:
            blocks = message.get("content", [])
            if not isinstance(blocks, list):
                continue
            for b in blocks:
                if b.get("type") == "tool_use":
                    uses.append(b)
                if b.get("type") == "tool_result":
                    results.append(b)
        tools = [t.get("name") for t in body.get("tools", []) if isinstance(t, dict)]
        requests.append(
            {
                "path": self.path,
                "agent_id": agent,
                "tools": tools,
                "uses": [u.get("name") for u in uses],
            }
        )
        for result in results:
            content = result.get("content", "")
            text = (
                content
                if isinstance(content, str)
                else "\n".join(
                    b.get("text", "") for b in content if isinstance(b, dict)
                )
            )
            if "전송 접수 성공." in text and text not in acks:
                acks.append(text)
                accepted.set()
        # Fork receives the scripted fixture prompt. Main creates the real recipient first.
        is_fork = bool(agent) or self.headers.get("x-claude-code-request-class") in (
            "subagent",
            "auxiliary",
        )
        if is_fork:
            accepted.wait(25)
            content = [{"type": "text", "text": "fixture recipient ready"}]
            stop = "end_turn"
        elif not any(u.get("id") == "fixture-spawn" for u in uses):
            content = [
                {
                    "type": "tool_use",
                    "id": "fixture-spawn",
                    "name": "Agent",
                    "input": {
                        "subagent_type": "fork",
                        "name": "ack-fixture-recipient",
                        "description": "Fixture acknowledgement recipient",
                        "prompt": "Reply fixture recipient ready. Do not call tools.",
                        "run_in_background": True,
                    },
                }
            ]
            stop = "tool_use"
        elif not any(u.get("id") == "fixture-send" for u in uses):
            content = [
                {
                    "type": "tool_use",
                    "id": "fixture-send",
                    "name": "SendMessage",
                    "input": {
                        "to": "ack-fixture-recipient",
                        "message": "fixture acknowledgement payload",
                    },
                }
            ]
            stop = "tool_use"
        else:
            content = [{"type": "text", "text": "fixture sender done"}]
            stop = "end_turn"
        mid = "msg_fixture_" + str(len(requests))
        msg = {
            "id": mid,
            "type": "message",
            "role": "assistant",
            "model": "claude-fixture",
            "content": content,
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 20},
        }
        self.send_response(200)
        if not body.get("stream"):
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(msg).encode())
            return
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def event(name, data):
            self.wfile.write(
                (
                    "event: "
                    + name
                    + "\ndata: "
                    + json.dumps(data, ensure_ascii=False)
                    + "\n\n"
                ).encode()
            )
            self.wfile.flush()

        event(
            "message_start",
            {
                "type": "message_start",
                "message": {**msg, "content": [], "stop_reason": None},
            },
        )
        for i, block in enumerate(content):
            start = {
                **block,
                **({"input": {}} if block["type"] == "tool_use" else {"text": ""}),
            }
            event(
                "content_block_start",
                {"type": "content_block_start", "index": i, "content_block": start},
            )
            delta = (
                {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
                if block["type"] == "tool_use"
                else {"type": "text_delta", "text": block["text"]}
            )
            event(
                "content_block_delta",
                {"type": "content_block_delta", "index": i, "delta": delta},
            )
            event("content_block_stop", {"type": "content_block_stop", "index": i})
        event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop, "stop_sequence": None},
                "usage": {"output_tokens": 20},
            },
        )
        event("message_stop", {"type": "message_stop"})


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
env = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE"))
}
env.update(
    ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}",
    ANTHROPIC_API_KEY="loopback-fixture-not-real",
    CLAUDE_CONFIG_DIR=str(root / "config"),
    CIEL_RUNTIME_CONFIG_DIR=str(root / "runtime"),
    CIEL_RUNTIME_TEST_ISOLATED="1",
    CIEL_RUNTIME_LAUNCH_CWD=str(root / "workspace"),
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
)
cmd = [
    "C:/Users/djlov/.local/bin/claude.exe",
    "-p",
    "Run the fixture sequence.",
    "--model",
    "claude-fixture",
    "--output-format",
    "stream-json",
    "--verbose",
    "--permission-mode",
    "bypassPermissions",
    "--setting-sources",
    "",
    "--strict-mcp-config",
    "--mcp-config",
    '{"mcpServers":{}}',
    "--tools",
    "Agent,SendMessage",
    "--plugin-dir",
    str(runtime / "ciel_runtime_support/claude_mods/ciel-work-gate"),
]
try:
    p = subprocess.run(
        cmd,
        cwd=root / "workspace",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=90,
    )
    (output.with_suffix(".stdout.txt")).write_text(p.stdout, encoding="utf-8")
    (output.with_suffix(".stderr.txt")).write_text(p.stderr, encoding="utf-8")
    answer = {
        "exit_code": p.returncode,
        "requests": requests,
        "model_received_ack": acks,
        "temporary_state": str(root),
        "ok": p.returncode == 0 and bool(acks),
    }
    output.write_text(
        json.dumps(answer, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    assert answer["ok"], "real CLI did not deliver prefixed result to scripted model"
finally:
    server.shutdown()
    server.server_close()
