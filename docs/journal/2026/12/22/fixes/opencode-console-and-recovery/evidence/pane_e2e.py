"""Real launcher + claude.exe in a real terminal: open the Work settings pane.

usage: python -I -X utf8 pane_e2e.py <repo> <evidence-dir>
Loopback stub upstream, dummy key, temp state only. Needs console_driver.py and
shot_title.ps1 beside this file.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent


def keys(pid: int, mode: str, out: Path) -> None:
    """Runs detached: attach to the CLI console, type, read the screen."""
    sys.path.insert(0, str(HERE))
    from console_driver import Console

    record: dict = {"mode": mode}
    try:
        console = Console(pid)
        if mode == "open":
            end = time.time() + 90
            ready = False
            while time.time() < end and not ready:
                screen = console.screen()
                if "Trust this folder?" in screen:
                    if "\u276f No, exit" in screen:
                        console.key("down")
                    console.key("enter")
                    time.sleep(2)
                ready = "bypass permissions" in screen or "? for shortcuts" in screen
                time.sleep(0.5)
            record["ready"] = ready
            time.sleep(4)
            console.text("/work-mode settings")
            time.sleep(1)
            console.key("enter")
            started = time.time()
            record["header_seen"] = console.wait_for("All Work settings", 40)
            record["header_seconds"] = round(time.time() - started, 1)
            record["first_screen"] = console.screen()
            time.sleep(8)
        else:
            console.text("r")
            time.sleep(13)  # past the 10 s hook budget the report came from
        record["screen"] = console.screen()
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {error}"
    out.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    repo = Path(sys.argv[1]).resolve()
    evidence = Path(sys.argv[2]).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    scratch = Path("D:/Temp") / ("ciel-pane-" + stamp)
    tmp = scratch / "tmp"
    cfg, work, claude_cfg = tmp / "cfg", scratch / "ws", scratch / "claude-config"
    for folder in (cfg, work, claude_cfg):
        folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(work), "init", "-q"], check=True)
    title = "CIELPANE-" + stamp

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, ctype: str, raw: bytes) -> None:
            self.send_response(200)
            self.send_header("content-type", ctype)
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            row = {"id": "stub-model", "object": "model",
                   "capabilities": {"tool_calling": True, "thinking": True}}
            self.send("application/json", json.dumps({"object": "list", "data": [row]}).encode())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
            if "count_tokens" in self.path:
                return self.send("application/json", b'{"input_tokens": 10}')
            message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"),
                       "content": [], "stop_reason": None, "stop_sequence": None,
                       "usage": {"input_tokens": 10, "output_tokens": 1}}
            if not body.get("stream"):
                message.update(content=[{"type": "text", "text": "OK"}], stop_reason="end_turn")
                return self.send("application/json", json.dumps(message).encode())
            events = [
                ("message_start", {"type": "message_start", "message": message}),
                ("content_block_start", {"type": "content_block_start", "index": 0,
                                         "content_block": {"type": "text", "text": ""}}),
                ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                         "delta": {"type": "text_delta", "text": "OK"}}),
                ("content_block_stop", {"type": "content_block_stop", "index": 0}),
                ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
                                   "usage": {"output_tokens": 1}}),
                ("message_stop", {"type": "message_stop"}),
            ]
            self.send("text/event-stream", "".join(
                f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode())

    def free_port() -> int:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return probe.getsockname()[1]

    up, router = free_port(), free_port()
    server = ThreadingHTTPServer(("127.0.0.1", up), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (cfg / "config.json").write_text(json.dumps({
        "current_provider": "cielairouter", "language": "en", "work_mode": True, "work_auto_continue": False,
        "providers": {"cielairouter": {"base_url": f"http://127.0.0.1:{up}", "api_key": "e2e-stub-key",
                                       "current_model": "stub-model", "context_window": 200000,
                                       "max_output_tokens": 8192}}}), encoding="utf-8")
    (claude_cfg / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "lastOnboardingVersion": "2.1.351", "numStartups": 3,
        "bypassPermissionsModeAccepted": True,
        "projects": {key: {"hasTrustDialogAccepted": True, "allowedTools": []}
                     for path in (str(work), work.as_posix())
                     for key in (path, path.replace("Temp", "temp"), path.lower())}}), encoding="utf-8")
    clear = "".join(f'for /f "delims==" %%v in (\'set {prefix} 2^>nul\') do set "%%v="\n'
                    for prefix in ("CIEL_RUNTIME_", "ANTHROPIC_", "CLAUDE_", "CODEX_", "OPENAI_"))
    script = scratch / "launch.cmd"
    script.write_text(
        "@echo off\n" + clear + "set CLAUDECODE=\n"
        f'set "CIEL_RUNTIME_CONFIG_DIR={cfg}"\nset "CIEL_RUNTIME_ROUTER_PORT={router}"\n'
        'set "CIEL_RUNTIME_TEST_ISOLATED=1"\n'
        f'set "CLAUDE_CONFIG_DIR={claude_cfg}"\nset "CIEL_RUNTIME_STARTUP_AUTO_ANSWER=1"\n'
        f'set "TEMP={tmp}"\nset "TMP={tmp}"\n'
        'set "DISABLE_AUTOUPDATER=1"\nset "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1"\n'
        f'cd /d "{work}"\n"{sys.executable}" "{repo / "ciel_runtime.py"}" cli --ca-runtime claude '
        "--ca-no-update-check --ca-no-self-update-check --dangerously-skip-permissions\n",
        encoding="utf-8")

    def processes(where: str) -> list[int]:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process | Where-Object { " + where + " } | "
                              "ForEach-Object { $_.ProcessId }"], capture_output=True, text=True).stdout
        return [int(value) for value in out.split()]

    def shell_pids() -> list[int]:
        return processes("$_.Name -eq 'cmd.exe' -and $_.CommandLine -like '*" + str(script) + "*'")

    def run_keys(pid: int, mode: str) -> dict:
        out = scratch / (mode + ".json")
        helper = subprocess.Popen([sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve()),
                                   "--keys", str(pid), mode, str(out)],
                                  creationflags=subprocess.DETACHED_PROCESS)
        helper.wait(timeout=200)
        return json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"error": "no helper output"}

    def shot(label: str) -> str:
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                               str(HERE / "shot_title.ps1"), title, str(evidence / (label + ".png"))],
                              capture_output=True, text=True)
        return "saved" if "saved" in done.stdout else (done.stdout + done.stderr).strip()[:200]

    def clean(text: str) -> str:
        return text.replace(str(scratch), "<scratch>").replace(scratch.as_posix(), "<scratch>")

    result: dict = {}
    shell = 0
    try:
        subprocess.Popen(["wt.exe", "-w", "new", "--size", "170,50", "--title", title,
                          "--suppressApplicationTitle", "cmd", "/k", str(script)])
        end = time.time() + 120
        healthy = False
        while time.time() < end and not healthy:
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    f"http://127.0.0.1:{router}/health", timeout=2).read()
                healthy = True
            except OSError:
                time.sleep(1)
        result["router_up"] = healthy
        shell = (shell_pids() or [0])[0]
        result["shell_found"] = bool(shell)
        opened = run_keys(shell, "open")
        result["open_shot"] = shot("settings-pane")
        refreshed = run_keys(shell, "refresh")
        result["refresh_shot"] = shot("settings-after-refresh")
        for label, record in (("open", opened), ("refresh", refreshed)):
            screen = clean(record.get("screen", ""))
            (evidence / (label + "-screen.txt")).write_text(screen + "\n", encoding="utf-8")
            result[label] = {
                "error": record.get("error"),
                "settings_header": next((line.strip() for line in screen.splitlines()
                                         if "All Work settings" in line), None),
                "bridge_unreachable": "router host bridge not reachable" in screen,
                "provider_unknown": "provider unknown" in screen,
                "hook_skipped": "hook skipped" in screen,
                "settings_unavailable": "Settings unavailable" in screen,
                "page_line": (re.search(r"Settings \d+/\d+", screen) or [None])[0],
            }
        result["ready"] = opened.get("ready")
        result["seconds_to_settings"] = opened.get("header_seconds")
    finally:
        owners = subprocess.run(["powershell", "-NoProfile", "-Command",
                                 f"@(Get-NetTCPConnection -State Listen -LocalPort {router} "
                                 "-ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })"],
                                capture_output=True, text=True).stdout.split()
        for pid in [*shell_pids(), *map(int, owners)]:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
        time.sleep(3)
        for log in cfg.rglob("router.log"):
            lines = clean(log.read_text(encoding="utf-8", errors="replace")).splitlines()
            (evidence / "router-tail.log").write_text("\n".join(lines[-120:]) + "\n", encoding="utf-8")
            break
        server.shutdown()
        server.server_close()
        result["leftover_processes"] = processes(
            "$_.ProcessId -ne $PID -and $_.CommandLine -like '*" + str(scratch) + "*'")
        shutil.rmtree(scratch, ignore_errors=True)
        result["scratch_removed"] = not scratch.exists()
        (evidence / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--keys":
        keys(int(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    else:
        main()
