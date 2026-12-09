"""Install the exact published theta commit 78d4fd7 (no console row per fork round; owned reports at agent.report) to the four approved paths; no restart."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

SHA, RUN = sys.argv[1], sys.argv[2]
WT = Path(__file__).resolve().parents[2]
TOOLS = Path('C:/Users/djlov/ciel-runtime/.local/tmp/head-baseline-1204/.resume-scratch')
EVIDENCE = WT / 'docs/journal/2026/12/09/work/fork-idle-console-gate/evidence/release'
SMOKE = Path(__file__).resolve().parent / 'installed-1209c-smoke.py'


def main():
    ci = json.loads(subprocess.run(['gh', 'run', 'view', RUN, '--json', 'headSha,status,conclusion,url'], cwd=str(WT),
                                   capture_output=True, text=True, check=True, timeout=30).stdout)
    assert ci['headSha'] == SHA and ci['status'] == 'completed' and ci['conclusion'] == 'success', ci
    spec = importlib.util.spec_from_file_location('theta_driver', TOOLS / 'deploy-published-theta.py')
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    meta = driver.package_metadata(SHA)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / 'publish-ci.json').write_text(json.dumps(ci, indent=2), encoding='utf-8')
    (EVIDENCE / 'published-theta.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')
    installer = TOOLS / 'install-verified-theta.py'
    home = subprocess.run(['powershell', '-NoProfile', '-Command',
                           "[Console]::Write([Environment]::GetEnvironmentVariable('CIEL_RUNTIME_HOME','User'))"],
                          capture_output=True, text=True, check=True, timeout=30).stdout.strip()
    assert home and (Path(home) / 'ciel_runtime.py').is_file()
    targets = [home, 'C:/Users/djlov/AppData/Roaming/npm/node_modules/@one-ciel-ai/ciel-runtime',
               'G:/ciel-bridge-service/.npm-global/node_modules/@one-ciel-ai/ciel-runtime']
    args = [SHA, meta['version'], meta['tarball'], meta['integrity']]
    installs = json.loads(subprocess.run([sys.executable, '-I', str(installer), *args, *targets], capture_output=True,
                                         text=True, encoding='utf-8', check=True, timeout=300).stdout)
    (EVIDENCE / 'installed-local.json').write_text(json.dumps(installs, indent=2), encoding='utf-8')
    smokes = [json.loads(subprocess.run([sys.executable, '-I', str(SMOKE), t, meta['version']], capture_output=True,
                                        text=True, encoding='utf-8', check=True, timeout=120).stdout) for t in targets]
    (EVIDENCE / 'installed-local-smoke.json').write_text(json.dumps(smokes, indent=2), encoding='utf-8')
    prody = 'C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
    remote_install = driver.remote(installer.read_text(encoding='utf-8'), [*args, prody])
    (EVIDENCE / 'installed-prody.json').write_text(json.dumps(remote_install, indent=2), encoding='utf-8')
    remote_smoke = driver.remote(SMOKE.read_text(encoding='utf-8'), [prody, meta['version']], seconds=180)
    (EVIDENCE / 'installed-prody-smoke.json').write_text(json.dumps(remote_smoke, indent=2), encoding='utf-8')
    print(json.dumps({'published': meta,
                      'installs': [{k: r[k] for k in ('target', 'version', 'checked', 'changed', 'restarted')}
                                   for r in installs + remote_install],
                      'smokes': smokes + [remote_smoke]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
