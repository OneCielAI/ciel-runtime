"""Continue 12-09 deploy after the local installs: local smoke evidence, then Prody install and smoke."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

WT = Path(__file__).resolve().parents[2]
TOOLS = Path('C:/Users/djlov/ciel-runtime/.local/tmp/head-baseline-1204/.resume-scratch')
EVIDENCE = WT / 'docs/journal/2026/12/09/work/gate-checker-cleanup/evidence/release'
SMOKE = Path(__file__).resolve().parent / 'installed-1209-smoke.py'
meta = json.loads((EVIDENCE / 'published-theta.json').read_text(encoding='utf-8'))
local = json.loads((EVIDENCE / 'installed-local.json').read_text(encoding='utf-8'))
spec = importlib.util.spec_from_file_location('theta_driver', TOOLS / 'deploy-published-theta.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
smokes = [json.loads(subprocess.run([sys.executable, '-I', str(SMOKE), row['target'], meta['version']], capture_output=True,
                                    text=True, encoding='utf-8', check=True, timeout=120).stdout) for row in local]
(EVIDENCE / 'installed-local-smoke.json').write_text(json.dumps(smokes, indent=2), encoding='utf-8')
installer = TOOLS / 'install-verified-theta.py'
sha = meta.get('gitHead') or meta.get('commit') or meta.get('sha')
args = [sha, meta['version'], meta['tarball'], meta['integrity']]
prody = 'C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
remote_install = driver.remote(installer.read_text(encoding='utf-8'), [*args, prody])
(EVIDENCE / 'installed-prody.json').write_text(json.dumps(remote_install, indent=2), encoding='utf-8')
remote_smoke = driver.remote(SMOKE.read_text(encoding='utf-8'), [prody, meta['version']], seconds=180)
(EVIDENCE / 'installed-prody-smoke.json').write_text(json.dumps(remote_smoke, indent=2), encoding='utf-8')
print(json.dumps({'installs': [{k: r[k] for k in ('target', 'version', 'checked', 'changed', 'restarted')}
                               for r in local + remote_install], 'smokes': smokes + [remote_smoke]},
                 ensure_ascii=False, indent=2))
