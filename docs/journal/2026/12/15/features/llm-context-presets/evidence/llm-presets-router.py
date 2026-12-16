"""Start one isolated router for the 600K/800K preset UI check; print port and pid.

Config lives under TEMP, inherited Ciel/Claude/Codex/OpenAI/Anthropic env is
removed, the provider key is a placeholder and its base URL is a refused
loopback port, so nothing reaches a live router or a real upstream.
usage: python -I llm-presets-router.py <source> <out-dir>
"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

source, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="llm-presets-ui-"))
cfg_dir = root / "config"
cfg_dir.mkdir()
(cfg_dir / "config.json").write_text(json.dumps({
    "language": "ko", "current_provider": "opencode", "work_mode": False,
    "providers": {"opencode": {
        "base_url": "http://127.0.0.1:9", "api_key": "fixture-no-real-key",
        "current_model": "gpt-6.3-astra", "custom_models": ["gpt-6.3-astra"],
        "max_model_len": 1050000, "context_window": 65536, "context_reserve_tokens": 2048,
        "max_output_tokens": 32000, "preflight_prompt_compaction": False, "ip_family": "ipv4"}}}),
    encoding="utf-8")
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "OPENAI_", "CODEX_", "OPENCODE_"))}
home = root / "home"
home.mkdir()
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
env.update(CIEL_RUNTIME_TEST_ISOLATED="1", CIEL_RUNTIME_CONFIG_DIR=str(cfg_dir), CIEL_RUNTIME_ROUTER_PORT=str(port),
           HOME=str(home), USERPROFILE=str(home), PYTHONIOENCODING="utf-8")
log = (out / "router.log").open("wb")
proc = subprocess.Popen([sys.executable, str(source / "ciel_runtime.py"), "serve"], cwd=root, env=env,
                        stdout=log, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
for _ in range(200):
    if proc.poll() is not None:
        raise SystemExit(f"router exited {proc.returncode}")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/ca/config/llm", timeout=1) as r:
            payload = json.load(r)
        break
    except OSError:
        time.sleep(0.2)
else:
    raise SystemExit("router not ready")
(out / "config-llm-before.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"port": port, "pid": proc.pid, "config_dir": str(cfg_dir),
                  "presets": [p["value"] for p in payload["presets"]], "preset": payload["preset"],
                  "context": payload["context"]}, ensure_ascii=False))
