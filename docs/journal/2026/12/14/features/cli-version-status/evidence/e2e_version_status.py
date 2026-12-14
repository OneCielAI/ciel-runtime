"""E2E: the running CLI's version in its bottom status bar, through the real launcher and real CLIs.

Isolation: a local stub upstream on 127.0.0.1 (no real key; provider vllm with a dummy key), TEMP/TMP and the
Ciel config under one scratch root, CIEL_RUNTIME_TEST_ISOLATED=1, own CLAUDE_CONFIG_DIR / CODEX_HOME, and for AGY
its own USERPROFILE (so no Google sign-in is reused). Every CIEL_RUNTIME_* / CLAUDE* / ANTHROPIC_* / CODEX_* /
OPENAI_* variable of the calling session is removed. The live CLI profile files are hashed before and after.

Each runtime starts in its own classic console (conhost). console_reader.py (detached) attaches, answers known
start-up prompts, waits for the version on screen and saves the screen text; shot_hwnd.ps1 then saves a
PrintWindow screenshot of that console window.

usage: python e2e_version_status.py <repo> <scratch root> <out dir> [claude codex agy]
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO, SCRATCH, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
RUNTIMES = sys.argv[4:] or ["claude", "codex", "agy"]
HOME = Path.home()
LIVE = [HOME / ".claude" / "settings.json", HOME / ".claude.json", HOME / ".codex" / "config.toml",
        HOME / ".gemini" / "antigravity-cli" / "settings.json",
        *sorted((HOME / "AppData" / "Local" / "ciel-runtime" / "bin").glob("*"))]
shutil.rmtree(SCRATCH, ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
LOG = open(OUT / "driver.log", "w", encoding="utf-8")


def log(message: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {message}"
    print(line, flush=True)
    LOG.write(line + "\n")
    LOG.flush()


def json_paths(value, prefix=""):
    """Key paths with a hash of each leaf; values themselves are never written to evidence."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out.update(json_paths(item, f"{prefix}/{key}"))
        return out
    return {prefix: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]}


def snapshot(paths: list[Path]) -> dict[str, dict]:
    shots = {}
    for path in paths:
        try:
            shots[str(path)] = json_paths(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return shots


def changed_keys(before: dict, after: dict) -> dict[str, list[str]]:
    out = {}
    for path in set(before) | set(after):
        a, b = before.get(path, {}), after.get(path, {})
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        if keys:
            out[path] = keys
    return out


def digest(paths: list[Path]) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "missing" for p in paths}


class Stub(BaseHTTPRequestHandler):
    seen: list[str] = []

    def log_message(self, *args):
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        Stub.seen.append("GET " + self.path)
        self._json({"object": "list", "data": [{"id": "stub-model", "object": "model", "max_model_len": 128000}]})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}"
        Stub.seen.append("POST " + self.path)
        body = json.loads(raw)
        if self.path.split("?")[0].endswith("/v1/messages"):
            self._json({"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model") or "stub",
                        "content": [{"type": "text", "text": "stub"}], "stop_reason": "end_turn", "stop_sequence": None,
                        "usage": {"input_tokens": 1, "output_tokens": 1}})
            return
        self._json({"id": "c1", "object": "chat.completion", "created": int(time.time()), "model": "stub-model",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "stub"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def processes_matching(text: str, name: str = "") -> list[int]:
    ps = ("Get-CimInstance Win32_Process | ? { $_.ProcessId -ne $PID -and $_.CommandLine -like '*" + text.replace("'", "''")
          + "*' -and $_.Name -ne 'powershell.exe'" + (f" -and $_.Name -eq '{name}'" if name else "") + " } | % { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout
    return [int(x) for x in out.split() if x.isdigit() and int(x) != os.getpid()]


def teardown(tag: str, port: int) -> None:
    ps = ("$p = @(Get-NetTCPConnection -State Listen -EA SilentlyContinue | ? { $_.LocalPort -eq " + str(port)
          + " } | % { $_.OwningProcess }); $p | Sort-Object -Unique | % { taskkill /T /F /PID $_ | Out-Null; \"port $_\" }")
    killed = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split()
    for marker in (str(SCRATCH), str(REPO / "ciel_runtime.py")):
        for pid in processes_matching(marker):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
            killed.append(str(pid))
    log(f"teardown {tag}: killed {' '.join(killed) or 'none'}")
    time.sleep(2)


def base_env() -> dict[str, str]:
    drop = ("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "CODEX_", "OPENAI_")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(drop)}
    env.update(TEMP=str(SCRATCH), TMP=str(SCRATCH), CIEL_RUNTIME_TEST_ISOLATED="1", PYTHONIOENCODING="utf-8")
    return env


def run(runtime: str, stub_port: int) -> dict:
    root = SCRATCH / runtime
    cfg, ws, codex_home, agy_home = root / "cfg", root / "ws", root / "codex-home", root / "agy-home"
    claude_dir = cfg / ".claude"
    for d in (cfg, ws, codex_home, agy_home, claude_dir):
        d.mkdir(parents=True, exist_ok=True)
    provider = "agy" if runtime == "agy" else "vllm"
    config = {"current_provider": provider, "language": "en", "providers": {
        "vllm": {"base_url": f"http://127.0.0.1:{stub_port}", "current_model": "stub-model", "api_key": "dummy-e2e",
                 "context_window": 128000, "max_output_tokens": 4096}}}
    (cfg / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    ws_key = str(ws).replace("\\", "/")
    (claude_dir / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "theme": "dark", "bypassPermissionsModeAccepted": True,
        "projects": {ws_key: {"hasTrustDialogAccepted": True, "hasCompletedProjectOnboarding": True}}}), encoding="utf-8")
    (codex_home / "config.toml").write_text(
        'check_for_update_on_startup = false\n'
        f'[projects."{str(ws).replace(chr(92), chr(92) * 2)}"]\ntrust_level = "trusted"\n', encoding="utf-8")
    router = free_port()
    env = base_env()
    env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(router), CIEL_RUNTIME_SKIP_MENU="1",
               CLAUDE_CONFIG_DIR=str(claude_dir), CODEX_HOME=str(codex_home))
    if runtime == "agy":
        env.update(USERPROFILE=str(agy_home), HOME=str(agy_home))
    script = root / f"{runtime}.cmd"
    script.write_text(f'@echo off\ncd /d "{ws}"\n"{sys.executable}" "{REPO / "ciel_runtime.py"}" cli --ca-runtime {runtime} '
                      '--ca-no-update-check --ca-no-self-update-check\necho LAUNCHER-EXIT=%ERRORLEVEL%\n', encoding="utf-8")
    subprocess.Popen(["conhost.exe", "cmd", "/k", str(script)], env=env, cwd=str(ws))
    cmd_pid = 0
    for _ in range(60):
        pids = processes_matching(str(script), "cmd.exe")
        if pids:
            cmd_pid = pids[0]
            break
        time.sleep(1)
    log(f"{runtime}: console cmd pid {cmd_pid}, router port {router}")
    pattern = {"claude": r"claude \d+\.\d+\.\d+", "codex": r"\b0\.\d{2,3}\.\d+\b", "codex-remote": r"\b0\.\d{2,3}\.\d+\b",
               "agy": r"agy \d+\.\d+\.\d+"}[runtime]
    answers = ["(?i)use this API key=up,enter", "(?i)trust (this|the files)=enter", "(?i)Do you trust=enter"]
    reader_out = OUT / f"{runtime}-screen.json"
    subprocess.run([sys.executable, str(HERE / "console_reader.py"), str(cmd_pid), str(reader_out), pattern, "150", *answers,
                    *(["--after=f2,right"] if runtime == "codex" else [])],
                   creationflags=0x00000008, timeout=240)
    result = json.loads(reader_out.read_text(encoding="utf-8"))
    (OUT / f"{runtime}-screen.txt").write_text(result.get("screen", ""), encoding="utf-8")
    for index, step in enumerate(result.get("screens_after") or [], 1):
        (OUT / f"{runtime}-screen-after-{index}-{step['key']}.txt").write_text(step["screen"], encoding="utf-8")
    if result.get("hwnd"):
        shot = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "shot_hwnd.ps1"),
                               "-Handle", str(result["hwnd"]), "-Out", str(OUT / f"{runtime}-statusbar.png")],
                              capture_output=True, text=True)
        log(f"{runtime}: {shot.stdout.strip()}")
    for f in cfg.rglob("router.log"):
        shutil.copy(f, OUT / f"{runtime}-router.log")
    log(f"{runtime}: found={result.get('found')} match={result.get('match')!r} answered={result.get('answered')} "
        f"error={result.get('error')}")
    teardown(runtime, router)
    return {"runtime": runtime, "found": result.get("found"), "match": result.get("match"), "error": result.get("error")}


def main() -> int:
    before_running = processes_matching(str(REPO / "ciel_runtime.py"))
    if before_running:
        log(f"abort: processes already use {REPO / 'ciel_runtime.py'}: {before_running}")
        return 2
    before = digest(LIVE)
    before_keys = snapshot([p for p in LIVE if p.suffix == ".json"])
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(f"stub 127.0.0.1:{server.server_address[1]}; runtimes {RUNTIMES}")
    results = []
    for runtime in RUNTIMES:
        try:
            results.append(run(runtime, server.server_address[1]))
        except Exception as exc:
            log(f"{runtime}: driver error {type(exc).__name__}: {exc}")
            results.append({"runtime": runtime, "found": False, "error": str(exc)})
    after = digest(LIVE)
    changed = [p for p in before if before[p] != after.get(p)]
    keys = changed_keys(before_keys, snapshot([p for p in LIVE if p.suffix == ".json"]))
    summary = {"results": results, "live_profile_changed": changed, "live_profile_changed_keys": keys,
               "stub_requests": Stub.seen[-40:]}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    log("summary " + json.dumps({"results": results, "live_profile_changed": changed, "changed_keys": keys}))
    return 0 if not changed else 3


if __name__ == "__main__":
    raise SystemExit(main())
