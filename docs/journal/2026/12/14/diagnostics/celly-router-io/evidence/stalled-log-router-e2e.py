"""Real router (`ciel_runtime.py serve`) while router.log writes stall.

Celly's stall dumps (2026-12-10..14) held request threads at
runtime_logging.py:161, the router.log open, while NTFS event 147 recorded
30-368 s IO on that volume. This driver starts a real router from a source
tree in an isolated config under TEMP (fixture provider at 127.0.0.1:9, no
real key), then makes every router.log write wait STALL seconds once a flag
file exists, and measures GET /health and MCP initialize + tools/list during
that stall.

usage: python stalled-log-router-e2e.py <tree> <stall-seconds> <out.json>
"""
import concurrent.futures
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

tree, stall, out = Path(sys.argv[1]).resolve(), float(sys.argv[2]), Path(sys.argv[3])
root = Path(tempfile.mkdtemp(prefix="stalled-log-e2e-"))
flag = root / "stall-router-log"
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "OPENAI_", "CODEX_"))}
cfg = root / "cfg"
cfg.mkdir()
(cfg / "config.json").write_text(json.dumps({"current_provider": "cielairouter", "providers": {"cielairouter": {
    "base_url": "http://127.0.0.1:9", "api_key": "fixture-not-real", "current_model": "stub-model"}}}), encoding="utf-8")
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port), CIEL_RUNTIME_TEST_ISOLATED="1",
           CLAUDE_CONFIG_DIR=str(root / "claude"), TEMP=str(root), TMP=str(root), CIEL_RUNTIME_LOG_LEVEL="INFO",
           STALL_FLAG=str(flag), STALL_SECONDS=str(stall), PYTHONPATH=str(tree))
bootstrap = root / "bootstrap.py"
bootstrap.write_text(
    "import os, runpy, sys, time\n"
    "from ciel_runtime_support import runtime_logging as rl\n"
    "original = rl.RouterFileLogger.write\n"
    "def stalled(self, *args, **kwargs):\n"
    "    if os.path.exists(os.environ['STALL_FLAG']):\n"
    "        time.sleep(float(os.environ['STALL_SECONDS']))\n"
    "    return original(self, *args, **kwargs)\n"
    "rl.RouterFileLogger.write = stalled\n"
    # One injected handler fault: GET /e2e-raise raises inside the request
    # thread, so socketserver's handle_error runs in the real server.
    "from ciel_runtime_support import router_http as rh\n"
    "original_get = rh.RouterHttpHandler.do_GET\n"
    "def faulting_get(self):\n"
    "    if self.path == '/e2e-raise':\n"
    "        raise RuntimeError('e2e injected handler fault')\n"
    "    return original_get(self)\n"
    "rh.RouterHttpHandler.do_GET = faulting_get\n"
    f"sys.argv = [{str(tree / 'ciel_runtime.py')!r}, 'serve']\n"
    f"runpy.run_path({str(tree / 'ciel_runtime.py')!r}, run_name='__main__')\n",
    encoding="utf-8")
proc = subprocess.Popen([sys.executable, str(bootstrap)], env=env, cwd=str(root),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
base = f"http://127.0.0.1:{port}"


def timed(name, request, timeout):
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            ok = response.status == 200
            detail = {"status": response.status}
            if name.startswith("mcp_tools_list"):
                detail["tools"] = len(json.loads(body)["result"]["tools"])
            elif name.startswith("mcp_initialize"):
                detail["server"] = json.loads(body)["result"]["serverInfo"]["name"]
            elif name.startswith("health"):
                detail["pid"] = json.loads(body)["pid"]
    except Exception as exc:
        ok, detail = False, {"error": f"{type(exc).__name__}: {exc}"[:160]}
    return {"name": name, "ok": ok, "seconds": round(time.monotonic() - started, 2), **detail}


def mcp(method, request_id):
    data = json.dumps({"jsonrpc": "2.0", "id": request_id, "method": method,
                       "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "stall-e2e", "version": "0"}}
                       if method == "initialize" else {}}).encode()
    return urllib.request.Request(f"{base}/ca/mcp", data=data, method="POST",
                                  headers={"content-type": "application/json",
                                           "accept": "application/json, text/event-stream"})


result = {"tree": str(tree), "port": port, "stall_seconds": stall}
try:
    end = time.time() + 60
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=3) as response:
                result["ready_status"] = response.status
                break
        except Exception:
            time.sleep(0.5)
    result["before_stall"] = [timed("health", f"{base}/health", 10)]
    flag.write_text("1", encoding="utf-8")
    started = time.monotonic()
    calls = [("health", f"{base}/health")] * 8 + [
        (f"mcp_initialize_{i}", mcp("initialize", i)) for i in range(4)] + [
        (f"mcp_tools_list_{i}", mcp("tools/list", 100 + i)) for i in range(4)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(calls)) as pool:
        # Claude Code's MCP request timeout is 60 s; 30 s is its connect budget.
        rows = list(pool.map(lambda call: timed(call[0], call[1], 30), calls))
    result["during_stall"] = rows
    result["during_stall_wall_seconds"] = round(time.monotonic() - started, 2)
    result["during_stall_ok"] = sum(1 for row in rows if row["ok"])
    result["during_stall_max_seconds"] = max(row["seconds"] for row in rows)
    flag.unlink()
    time.sleep(stall + 5)
    result["after_stall"] = [timed("health", f"{base}/health", 10)]
    result["injected_fault"] = timed("fault", f"{base}/e2e-raise", 10)
    time.sleep(2)
    logs = sorted(cfg.rglob("router.log"))
    text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in logs)
    result["router_log_access_lines"] = sum(1 for line in text.splitlines() if " access " in line)
    result["router_log_mcp_lines"] = sum(1 for line in text.splitlines() if "channel_mcp_http" in line)
    result["router_log_stall_lines"] = [line for line in text.splitlines() if "router_stall" in line][:4]
    result["router_log_request_errors"] = [line for line in text.splitlines() if "router_request_error" in line][:3]
finally:
    proc.terminate()
    try:
        proc.wait(10)
    except Exception:
        proc.kill()
    output = (proc.stdout.read() or b"").decode("utf-8", "replace")
    result["router_output_tail"] = output[-500:]
    result["router_output_traceback"] = "Traceback (most recent call last)" in output
    result["router_output_fault_text"] = "e2e injected handler fault" in output
out.write_text(json.dumps(result, indent=1), encoding="utf-8")
print(json.dumps({k: result.get(k) for k in ("tree", "ready_status", "during_stall_ok", "during_stall_max_seconds",
                                             "during_stall_wall_seconds", "after_stall", "router_log_access_lines",
                                             "router_log_mcp_lines", "router_log_request_errors",
                                             "router_output_traceback", "router_output_fault_text")}, indent=1))
