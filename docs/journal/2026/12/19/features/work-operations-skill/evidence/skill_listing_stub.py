"""Stub Anthropic upstream: records which skills a real claude.exe request advertises.

No credentials; loopback only. Usage: skill_listing_stub.py <port> <log.jsonl>
Each /v1/messages request is logged with whether its text names the bundled
ciel-work skill and the skill's new description, then answered with "ok".
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
NEEDLES = ("ciel-work:work-operations", "drafting and attaching the Statement of Work (SOW)",
           "Always write and attach a SOW when creating a Work board plan",
           "This is an agent practice, not a runtime gate")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        text = raw.decode("utf-8", "replace")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"path": self.path, **{n: n in text for n in NEEDLES}}) + "\n")
        if self.path.startswith("/v1/messages/count_tokens"):
            data = b'{"input_tokens": 10}'
        else:
            data = json.dumps({"id": "msg_stub", "type": "message", "role": "assistant", "model": "claude-stub",
                               "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                               "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
