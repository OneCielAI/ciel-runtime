"""Prody step of deploy-1209d (the three local targets already passed); ssh exit 255 retried."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

SHA = sys.argv[1]
WT = Path(__file__).resolve().parents[2]
TOOLS = Path('C:/Users/djlov/ciel-runtime/.local/tmp/head-baseline-1204/.resume-scratch')
EVIDENCE = WT / 'docs/journal/2026/12/09/work/gate-restart-resume/evidence/release'
SMOKE = Path(__file__).resolve().parent / 'installed-1209d-smoke.py'
real_run = subprocess.run


def retrying_run(cmd, *a, **k):
    for attempt in range(6):
        try:
            return real_run(cmd, *a, **k)
        except subprocess.CalledProcessError as error:
            if error.returncode != 255 or attempt == 5:
                raise
            print('ssh 255, retry', attempt + 1, file=sys.stderr)
            time.sleep(5)


spec = importlib.util.spec_from_file_location('theta_driver', TOOLS / 'deploy-published-theta.py')
driver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(driver)
driver.subprocess.run = retrying_run
meta = json.loads((EVIDENCE / 'published-theta.json').read_text(encoding='utf-8'))
assert meta['sha'] == SHA, meta
installer = TOOLS / 'install-verified-theta.py'
args = [SHA, meta['version'], meta['tarball'], meta['integrity']]
prody = 'C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
remote_install = driver.remote(installer.read_text(encoding='utf-8'), [*args, prody])
(EVIDENCE / 'installed-prody.json').write_text(json.dumps(remote_install, indent=2), encoding='utf-8')
remote_smoke = driver.remote(SMOKE.read_text(encoding='utf-8'), [prody, meta['version']], seconds=180)
(EVIDENCE / 'installed-prody-smoke.json').write_text(json.dumps(remote_smoke, indent=2), encoding='utf-8')
print(json.dumps({'installs': [{k: r[k] for k in ('target', 'version', 'checked', 'changed', 'restarted')}
                               for r in remote_install], 'smoke': remote_smoke}, indent=2))
