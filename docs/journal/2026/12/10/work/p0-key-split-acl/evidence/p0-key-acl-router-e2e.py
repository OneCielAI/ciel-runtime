"""Real router (ciel_runtime.py serve), isolated profile: a workspace split by 96a13db..1c696b3
(device P0 key copied with shutil.copyfile, so its ACL is inherited and every read is
acl_invalid) is repaired at router start, and a key with different bytes is left alone.
usage: python p0-key-acl-router-e2e.py <tree> <out.json>"""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2])
sys.path.insert(0, str(tree))
from ciel_runtime_support.workspace_router_selection import workspace_digest, workspace_identity  # noqa: E402
from ciel_runtime_support.work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable  # noqa: E402
from ciel_runtime_support import work_ledger_location as location  # noqa: E402


def state(path):
    try:
        P0AssignmentKeyStore(path).read()
        return "valid"
    except P0AssignmentKeyUnavailable as error:
        return error.reason


def run_case(name, tamper):
    root = Path(tempfile.mkdtemp(prefix="p0-key-acl-e2e-"))
    home, cfg, folder = root / "home", root / "cfg", root / "workspace"
    for d in (home, cfg, folder, home / "AppData" / "Roaming", home / "AppData" / "Local"):
        d.mkdir(parents=True, exist_ok=True)
    ws = cfg / "workspaces" / workspace_digest(workspace_identity(folder))
    ws.mkdir(parents=True)
    device_key = P0AssignmentKeyStore(cfg / location.P0_KEY_NAME).ensure_before_first_intent()
    # The split as 96a13db..1c696b3 left it: marker written, key copied with copyfile.
    target = ws / location.P0_KEY_NAME
    shutil.copyfile(cfg / location.P0_KEY_NAME, target)
    if tamper:
        os.chmod(target, 0o666)
        target.write_text("c" * 64, encoding="ascii")
    (ws / location.MARKER_NAME).write_text(json.dumps({"split_at": time.time(), "copied": [location.P0_KEY_NAME]}),
                                           encoding="utf-8")
    result = {"case": name, "before": state(target), "device": state(cfg / location.P0_KEY_NAME)}
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "OPENAI_", "CODEX_"))}
    env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port),
               CLAUDE_CONFIG_DIR=str(home / ".claude"), HOME=str(home), USERPROFILE=str(home),
               APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
               TEMP=str(root), TMP=str(root))
    (cfg / "config.json").write_text(json.dumps({"current_provider": "cielairouter", "providers": {"cielairouter": {
        "base_url": "http://127.0.0.1:9", "api_key": "fixture-not-real", "current_model": "stub-model"}}}),
        encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(tree / "ciel_runtime.py"), "serve"], env=env, cwd=str(folder),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 90
        while time.time() < end:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as r:
                    result["health"] = r.status
                    break
            except Exception:
                time.sleep(0.5)
        time.sleep(1)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:
            proc.kill()
    result["after"] = state(target)
    result["bytes_equal_device"] = target.read_text(encoding="ascii") == device_key.hex()
    text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(cfg.rglob("router.log")))
    result["log"] = [line[:200] for line in text.splitlines() if "work_ledger_split" in line]
    return result


results = [run_case("copied_key_inherited_acl", False), run_case("different_bytes_left_alone", True)]
out.write_text(json.dumps(results, indent=1), encoding="utf-8")
print(json.dumps(results, indent=1))
