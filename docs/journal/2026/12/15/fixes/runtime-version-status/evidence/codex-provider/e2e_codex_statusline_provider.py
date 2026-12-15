"""E2E: the Ciel Runtime MCP footer provider on a real Codex TUI, isolated.

Isolation: a fresh CODEX_HOME and TEMP/TMP under one scratch root, a custom model provider pointing at a local
stub on 127.0.0.1 (no credential, no sign-in), every inherited CIEL_RUNTIME_* / CLAUDE* / ANTHROPIC_* / CODEX_* /
OPENAI_* variable removed. The live ~/.codex config is hashed before and after.

The Codex arguments come from codex_runtime_statusline_launch.codex_runtime_statusline_args with the version that
npm_runtime.codex_current_version reads from the launched executable. The TUI runs in its own classic console;
console_reader.py waits for the provider's version text and saves the screen; shot_hwnd.ps1 saves a screenshot.

With --live-update the provider runs from a scratch copy whose runtime_constants.py is rewritten mid-session, to
show that each resource read takes the installed VERSION again.

With --remote the same arguments go to `codex app-server --listen ws://...` and to the `--remote` TUI, as
runtime_launch does for codex-remote. With --legacy a Codex without the provider API is started anyway (the helper
returns no arguments) and its own footer is captured.

usage: python e2e_codex_statusline_provider.py <repo> <codex.exe> <scratch root> <out dir> [--live-update]
       [--remote] [--legacy]
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO, CODEX, SCRATCH, OUT = (Path(arg).resolve() for arg in sys.argv[1:5])
LIVE_UPDATE = "--live-update" in sys.argv[5:]
REMOTE = "--remote" in sys.argv[5:]
LEGACY = "--legacy" in sys.argv[5:]
TOOLS = REPO / "docs" / "journal" / "2026" / "12" / "14" / "features" / "cli-version-status" / "evidence"
sys.path.insert(0, str(REPO))
from ciel_runtime_support.codex_runtime_statusline_launch import codex_runtime_statusline_args  # noqa: E402
from ciel_runtime_support.npm_runtime import codex_current_version  # noqa: E402

HOME = Path.home()
LIVE = [HOME / ".codex" / "config.toml", HOME / ".codex" / "auth.json", HOME / ".claude" / "settings.json"]
shutil.rmtree(SCRATCH, ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
LOG = open(OUT / "driver.log", "w", encoding="utf-8")


def log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {message}"
    print(line, flush=True)
    LOG.write(line + "\n")
    LOG.flush()


def digest(paths: list[Path]) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "missing" for p in paths}


class Stub(BaseHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Stub.seen.append("GET " + self.path)
        self._send(200, json.dumps({"object": "list", "data": [{"id": "stub-model", "object": "model"}]}).encode(),
                   "application/json")

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length") or 0))
        Stub.seen.append("POST " + self.path)
        if not self.path.split("?")[0].endswith("/responses"):
            self._send(404, b"{}", "application/json")
            return
        response = {"id": "resp_1", "object": "response", "created_at": int(time.time()), "status": "completed",
                    "model": "stub-model", "output": [{"type": "message", "id": "msg_1", "role": "assistant",
                    "status": "completed", "content": [{"type": "output_text", "text": "stub reply", "annotations": []}]}],
                    "usage": {"input_tokens": 3000, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 20,
                              "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 3020}}
        item = response["output"][0]
        events = [("response.created", {"type": "response.created", "response": {**response, "status": "in_progress",
                                                                                   "output": []}}),
                  ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0,
                                                  "item": {**item, "status": "in_progress", "content": []}}),
                  ("response.output_text.delta", {"type": "response.output_text.delta", "item_id": "msg_1",
                                                  "output_index": 0, "content_index": 0, "delta": "stub reply"}),
                  ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
                  ("response.completed", {"type": "response.completed", "response": response})]
        body = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()
        self._send(200, body, "text/event-stream")


def processes_matching(text: str, name: str = "") -> list[int]:
    ps = ("Get-CimInstance Win32_Process | ? { $_.ProcessId -ne $PID -and $_.CommandLine -like '*" + text.replace("'", "''")
          + "*' -and $_.Name -ne 'powershell.exe'" + (f" -and $_.Name -eq '{name}'" if name else "") + " } | % { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout
    return [int(x) for x in out.split() if x.isdigit() and int(x) != os.getpid()]


def main() -> int:
    before = digest(LIVE)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    codex_home, ws, provider_dir = SCRATCH / "codex-home", SCRATCH / "ws", SCRATCH / "provider"
    for directory in (codex_home, ws):
        directory.mkdir(parents=True, exist_ok=True)
    ws_toml = str(ws).replace("\\", "\\\\")
    (codex_home / "config.toml").write_text(
        'check_for_update_on_startup = false\nmodel = "stub-model"\nmodel_provider = "stub"\n'
        'model_context_window = 128000\n'
        '[model_providers.stub]\nname = "Stub"\n'
        f'base_url = "http://127.0.0.1:{port}/v1"\nwire_api = "responses"\n'
        f'[projects."{ws_toml}"]\ntrust_level = "trusted"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_"))}
    env.update(TEMP=str(SCRATCH), TMP=str(SCRATCH), CODEX_HOME=str(codex_home), PYTHONIOENCODING="utf-8")
    version = codex_current_version(str(CODEX))
    args = codex_runtime_statusline_args([], version, env)
    log(f"codex {CODEX} version {version!r}; provider args {json.dumps(args)}")
    if not args:
        log("no provider arguments for this Codex: footer unchanged by design")
        if not LEGACY:
            (OUT / "summary.json").write_text(json.dumps({"codex_version": version, "args": args}, indent=1), encoding="utf-8")
            return 0
    stamped = ""
    if LIVE_UPDATE:
        provider_dir.mkdir(parents=True)
        shutil.copy(REPO / "ciel_runtime_support" / "codex_runtime_statusline.py", provider_dir)
        stamped = "0.2.51-theta.e2e.first"
        (provider_dir / "runtime_constants.py").write_text(f'VERSION = "{stamped}"\n', encoding="utf-8")
        source_script = str(REPO / "ciel_runtime_support" / "codex_runtime_statusline.py")
        target_script = str(provider_dir / "codex_runtime_statusline.py")
        args = [arg.replace(json.dumps(source_script), json.dumps(target_script)) for arg in args]
        log(f"provider copy {provider_dir}; args {json.dumps(args)}")
    script = SCRATCH / "codex.cmd"
    server_process = None
    command = [str(CODEX), *args]
    if REMOTE:
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            listen = f"ws://127.0.0.1:{sock.getsockname()[1]}"
        server_process = subprocess.Popen([str(CODEX), "app-server", *args, "--listen", listen],
            cwd=str(ws), env=env, stdout=open(OUT / "app-server.stdout", "w", encoding="utf-8"),
            stderr=open(OUT / "app-server.stderr", "w", encoding="utf-8"))
        time.sleep(2)
        log(f"remote app-server pid {server_process.pid} listen {listen}")
        command += ["--remote", listen]
    quoted = subprocess.list2cmdline(command)
    script.write_text(f'@echo off\ncd /d "{ws}"\n{quoted}\necho CODEX-EXIT=%ERRORLEVEL%\n', encoding="utf-8")
    subprocess.Popen(["conhost.exe", "cmd", "/k", str(script)], env=env, cwd=str(ws))
    cmd_pid = 0
    for _ in range(60):
        pids = processes_matching(str(script), "cmd.exe")
        if pids:
            cmd_pid = pids[0]
            break
        time.sleep(1)
    log(f"console cmd pid {cmd_pid}, stub port {port}")
    expected = re.escape(f"ciel-runtime {stamped}") if stamped else r"ciel-runtime \d+\.\d+\.\d+\S*"
    if LEGACY:
        expected = r"stub-model.*ws"
    answers = ["(?i)trust (this|the files)=enter", "(?i)Do you trust=enter"]
    results = {}
    # (step, pattern to wait for, keys sent after it is found): F2 shows the startup warnings, Right the next one,
    # Esc closes them; "hello" + Enter starts one turn against the stub so the snapshot gains context usage.
    steps = [("start", expected, "f2,right,esc"), ("typed", expected, "h,e,l,l,o,enter"),
             ("turn", r"Context \d+% used", "")]
    if LEGACY:
        steps = [("legacy", expected, "")]
    if LIVE_UPDATE:
        steps.append(("updated", re.escape("ciel-runtime 0.2.51-theta.e2e.second"), ""))
    for name, pattern, keys in steps:
        if name == "updated":
            (provider_dir / "runtime_constants.py").write_text('VERSION = "0.2.51-theta.e2e.second"\n', encoding="utf-8")
            log("rewrote the provider copy's runtime_constants.py VERSION to 0.2.51-theta.e2e.second")
        reader_out = OUT / f"screen-{name}.json"
        subprocess.run([sys.executable, str(TOOLS / "console_reader.py"), str(cmd_pid), str(reader_out), pattern, "90",
                        *answers, *([f"--after={keys}"] if keys else [])], creationflags=0x00000008, timeout=180)
        result = json.loads(reader_out.read_text(encoding="utf-8"))
        (OUT / f"screen-{name}.txt").write_text(result.get("screen", ""), encoding="utf-8")
        for index, step in enumerate(result.get("screens_after") or [], 1):
            (OUT / f"screen-{name}-after-{index}-{step['key']}.txt").write_text(step["screen"], encoding="utf-8")
        if result.get("hwnd"):
            shot = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                   str(TOOLS / "shot_hwnd.ps1"), "-Handle", str(result["hwnd"]),
                                   "-Out", str(OUT / f"codex-statusline-{name}.png")], capture_output=True, text=True)
            log(f"{name}: {shot.stdout.strip()}")
        results[name] = {"found": result.get("found"), "match": result.get("match"), "error": result.get("error"),
                         "answered": result.get("answered")}
        log(f"{name}: {results[name]}")
    for pid in processes_matching(str(SCRATCH)):
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    if server_process is not None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(server_process.pid)], capture_output=True)
    time.sleep(2)
    after = digest(LIVE)
    changed = [path for path in before if before[path] != after.get(path)]
    summary = {"codex_version": version, "args": args, "results": results, "live_changed": changed,
               "stub_requests": Stub.seen[-40:]}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    log("summary " + json.dumps({"results": results, "live_changed": changed}))
    return 0 if all(r.get("found") for r in results.values()) and not changed else 3


if __name__ == "__main__":
    raise SystemExit(main())
