"""Real router (ciel_runtime.py serve) from a source tree, isolated config: the stall
watch's probe thread hits GET /health every 15 s and records no stall while idle.
usage: python stall-watch-router-smoke.py <tree> <seconds>"""
import json, os, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
tree, seconds = Path(sys.argv[1]).resolve(), float(sys.argv[2])
root = Path(tempfile.mkdtemp(prefix='stall-watch-smoke-'))
with socket.socket() as s:
    s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
cfg = root / 'cfg'; cfg.mkdir()
(cfg / 'config.json').write_text(json.dumps({'current_provider': 'cielairouter', 'providers': {'cielairouter': {
    'base_url': 'http://127.0.0.1:9', 'api_key': 'fixture-not-real', 'current_model': 'stub-model'}}}), encoding='utf-8')
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(port), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(root / 'claude'), TEMP=str(root), TMP=str(root), CIEL_RUNTIME_LOG_LEVEL='INFO')
proc = subprocess.Popen([sys.executable, str(tree / 'ciel_runtime.py'), 'serve'], env=env, cwd=str(root),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
result = {'port': port, 'tree': str(tree)}
try:
    end = time.time() + 60
    while time.time() < end:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3) as r:
                result['health_status'] = r.status
                break
        except Exception:
            time.sleep(0.5)
    time.sleep(seconds)
    logs = sorted(cfg.rglob('router.log'))
    faults = sorted(cfg.rglob('router-fault.log'))
    text = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in logs)
    fault = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in faults)
    health = [line[:19] for line in text.splitlines() if 'access' in line and '"GET /health' in line]
    result.update(router_logs=[str(p) for p in logs], health_gets=len(health), health_times=health[-6:],
                  stall_lines=[l for l in text.splitlines() if 'router_stall' in l][:5],
                  fault_record_lines=fault.strip().splitlines()[:6])
finally:
    proc.terminate()
    try: proc.wait(10)
    except Exception: proc.kill()
    result['router_output_tail'] = (proc.stdout.read() or b'').decode('utf-8', 'replace')[-600:]
print(json.dumps(result, indent=1))
