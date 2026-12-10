"""Real router (ciel_runtime.py serve) in a sandboxed profile: at startup it splits
the device Work ledger, keeping only this folder's conversations; `work status`
run in that folder then counts this folder's fork slots only.
usage: python ledger-split-router-e2e.py <tree>"""
import hashlib, json, os, socket, sqlite3, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree))
from ciel_runtime_support.workspace_router_selection import workspace_digest, workspace_identity  # noqa: E402

root = Path(tempfile.mkdtemp(prefix='ledger-split-e2e-'))
home, cfg = root / 'home', root / 'cfg'
folder_a, folder_b = root / 'kimbob', root / 'walkie'
for d in (home, cfg, folder_a, folder_b, home / 'AppData' / 'Roaming', home / 'AppData' / 'Local'):
    d.mkdir(parents=True, exist_ok=True)
scope_a, scope_b = 'claude:e2e-kimbob-session', 'claude:e2e-walkie-session'
ws_a = cfg / 'workspaces' / workspace_digest(workspace_identity(folder_a))
ws_b = cfg / 'workspaces' / workspace_digest(workspace_identity(folder_b))
for ws, scope in ((ws_a, scope_a), (ws_b, scope_b)):
    (ws / 'work-sessions' / hashlib.sha256(scope.encode()).hexdigest()).mkdir(parents=True)


def lease(ident, scope, priority):
    return {"id": ident, "scope": scope, "item_id": "n" + ident, "priority": priority,
            "created_at": time.time(), "role": "worker", "mode": "fork", "plan_version": 1,
            "state": "reserved", "host_id": None, "slot": True, "usage": 0, "artifact": None,
            "rework": 0, "evidence": None, "idle_proof": None, "cleanup_proof": None}


with socket.socket() as s:
    s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port), CLAUDE_CONFIG_DIR=str(home / '.claude'),
           HOME=str(home), USERPROFILE=str(home), APPDATA=str(home / 'AppData' / 'Roaming'),
           LOCALAPPDATA=str(home / 'AppData' / 'Local'), TEMP=str(root), TMP=str(root), CIEL_RUNTIME_LOG_LEVEL='INFO')
(cfg / 'config.json').write_text(json.dumps({'current_provider': 'cielairouter', 'providers': {'cielairouter': {
    'base_url': 'http://127.0.0.1:9', 'api_key': 'fixture-not-real', 'current_model': 'stub-model'}}}), encoding='utf-8')
seed = (
    "import json,sys; from pathlib import Path\n"
    "from ciel_runtime_support.work_parallel import WorkParallelStore, default_policy\n"
    "cfg=Path(sys.argv[1]); doc=json.loads(sys.argv[2]); doc['policy']=default_policy()\n"
    "(cfg/'work-parallel.json').write_text(json.dumps(doc),encoding='utf-8')\n"
    "print(WorkParallelStore(cfg/'work-parallel.json').migrate_storage())\n")
doc = {"schema": 1, "version": 5, "launches": [], "leases": {
    "a1": lease("a1", scope_a, "P3"), "b1": lease("b1", scope_b, "P5"), "b2": lease("b2", scope_b, "P3")}}
result = {'tree': str(tree), 'port': port}
result['seed'] = subprocess.run([sys.executable, '-c', seed, str(cfg), json.dumps(doc)], env=env, cwd=str(tree),
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60).stdout.strip()


def work_status(folder):
    out = subprocess.run([sys.executable, str(tree / 'ciel_runtime.py'), 'work', 'status', '--json'], env=env,
                         cwd=str(folder), capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    try:
        return json.loads(out.stdout)['device']
    except Exception:
        return {'rc': out.returncode, 'stdout': out.stdout[-400:], 'stderr': out.stderr[-400:]}


result['before_split_status_in_a'] = work_status(folder_a)
proc = subprocess.Popen([sys.executable, str(tree / 'ciel_runtime.py'), 'serve'], env=env, cwd=str(folder_a),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
try:
    end = time.time() + 90
    while time.time() < end:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3) as r:
                result['health_status'] = r.status
                break
        except Exception:
            time.sleep(0.5)
    result['marker_a'] = json.loads((ws_a / 'work-parallel-split.json').read_text(encoding='utf-8')) \
        if (ws_a / 'work-parallel-split.json').is_file() else None
    with sqlite3.connect((ws_a / 'work-parallel.db').as_uri() + '?mode=ro', uri=True) as db:
        result['workspace_a_leases'] = sorted(r[0] for r in db.execute('SELECT id FROM leases'))
    with sqlite3.connect((cfg / 'work-parallel.db').as_uri() + '?mode=ro', uri=True) as db:
        result['device_leases_after'] = sorted(r[0] for r in db.execute('SELECT id FROM leases'))
    result['after_split_status_in_a'] = work_status(folder_a)
    result['status_in_b_not_split'] = work_status(folder_b)
    text = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in sorted(cfg.rglob('router.log')))
    result['split_log'] = [l for l in text.splitlines() if 'work_ledger_split' in l][:3]
    result['ledger_migration_log'] = [l for l in text.splitlines() if 'work_ledger_migrat' in l][:3]
finally:
    proc.terminate()
    try:
        proc.wait(10)
    except Exception:
        proc.kill()
    result['router_output_tail'] = (proc.stdout.read() or b'').decode('utf-8', 'replace')[-400:]
print(json.dumps(result, indent=1))
