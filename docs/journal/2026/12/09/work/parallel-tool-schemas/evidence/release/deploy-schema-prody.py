"""Prody only: hash-checked install of the published theta and the installed smoke; no restart."""
import importlib.util, json, sys
from pathlib import Path
SHA = sys.argv[1]
WT = Path(__file__).resolve().parents[2]
TOOLS = Path('C:/Users/djlov/ciel-runtime/.local/tmp/head-baseline-1204/.resume-scratch')
EVIDENCE = WT / 'docs/journal/2026/12/09/work/parallel-tool-schemas/evidence/release'
SMOKE = Path(__file__).resolve().parent / 'installed-schema-smoke.py'
spec = importlib.util.spec_from_file_location('theta_driver', TOOLS / 'deploy-published-theta.py')
driver = importlib.util.module_from_spec(spec); spec.loader.exec_module(driver)
meta = driver.package_metadata(SHA)
installer = TOOLS / 'install-verified-theta.py'
prody = 'C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
args = [SHA, meta['version'], meta['tarball'], meta['integrity']]
if '--smoke-only' not in sys.argv:
    remote_install = driver.remote(installer.read_text(encoding='utf-8'), [*args, prody], seconds=600)
    (EVIDENCE / 'installed-prody.json').write_text(json.dumps(remote_install, indent=2), encoding='utf-8')
remote_smoke = driver.remote(SMOKE.read_text(encoding='utf-8'), [prody, meta['version']], seconds=240)
(EVIDENCE / 'installed-prody-smoke.json').write_text(json.dumps(remote_smoke, indent=2), encoding='utf-8')
print(json.dumps(remote_smoke, ensure_ascii=False))
