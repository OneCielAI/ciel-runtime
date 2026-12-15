"""Install the exact published theta commit to the release targets; no restart.

Same targets and transfer as deploy-1211e.py, with one change: the local npm
global install carries the 2026-12-13 AGY overlay (journal agy-local-deploy),
so it is installed by a three-way merge against the previous published theta
instead of a whole-package copy that would erase the overlay.

usage: python deploy-1214e.py <sha> <publish run id> <evidence dir> <base version> [remote=base version ...]
"""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

SHA, RUN, EVIDENCE, BASE = sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve(), sys.argv[4]
HERE = Path(__file__).resolve().parent
TOOLS = Path('C:/Users/djlov/ciel-runtime/.local/tmp/head-baseline-1204/.resume-scratch')
INSTALLER = TOOLS / 'install-verified-theta.py'
MERGER = HERE / 'merge-install-theta.py'
SMOKE = HERE / 'installed-1215g-smoke.py'
NPM = 'C:/Users/djlov/AppData/Roaming/npm/node_modules/@one-ciel-ai/ciel-runtime'
CELLY = 'G:/ciel-bridge-service/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
GRANT = 'E:/aap/u22/home/ganti-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'
REMOTES = (
    ('prody', 'sjglobal@100.64.0.12', 'C:/Program Files/Python313/python.exe',
     'C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'),
    ('betty', 'sjglobal@100.64.0.12', 'C:/Program Files/Python313/python.exe',
     'C:/ProgramData/aap-win/sandboxes/u42/home/betty-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'),
    ('poseidon', 'oneciel@100.64.0.22', 'C:/Program Files/Python314/python.exe',
     'C:/Users/djlov/craftanything/.npm-global/node_modules/@one-ciel-ai/ciel-runtime'),
    # The launcher Poseidon actually runs (process list 2026-12-14 17:07 local):
    # the user's global npm install, updated by its own launch self-update.
    ('poseidon-global', 'oneciel@100.64.0.22', 'C:/Program Files/Python314/python.exe',
     'C:/Users/djlov/AppData/Roaming/npm/node_modules/@one-ciel-ai/ciel-runtime'),
)
# Merge base per remote merge target: the published version installed there now.
REMOTE_BASES = dict(arg.split('=', 1) for arg in sys.argv[5:])


def package_metadata(sha):
    with urllib.request.urlopen('https://registry.npmjs.org/@one-ciel-ai%2fciel-runtime/theta', timeout=60) as reply:
        data = json.load(reply)
    assert data['gitHead'] == sha, (data['gitHead'], sha)
    version, dist = data['version'], data['dist']
    assert '-theta.' in version and version.endswith('.' + sha[:7])
    return {'sha': sha, 'version': version, 'tarball': dist['tarball'], 'integrity': dist['integrity']}


def ssh(host, command, timeout):
    for attempt in range(6):
        result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=12', '-p', '1004', host,
                                 'powershell -NoProfile -EncodedCommand '
                                 + base64.b64encode(command.encode('utf-16le')).decode()],
                                capture_output=True, text=True, encoding='utf-8', timeout=timeout)
        if result.returncode != 255 or attempt == 5:
            return result
        time.sleep(5)


def remote(host, python, script, args, seconds=300):
    path = 'C:/Windows/Temp/verified-theta-' + uuid.uuid4().hex + '.json'
    payload = base64.b64encode(json.dumps({'script': script, 'args': args}, ensure_ascii=True).encode()).decode()
    for offset in range(0, len(payload), 1000):
        mode = 'WriteAllText' if offset == 0 else 'AppendAllText'
        result = ssh(host, "[IO.File]::" + mode + "('" + path + ".b64','" + payload[offset:offset + 1000] + "')", 30)
        assert result.returncode == 0, result.stderr
    result = ssh(host, "[IO.File]::WriteAllBytes('" + path + "',[Convert]::FromBase64String([IO.File]::ReadAllText('"
                 + path + ".b64'))); [IO.File]::Delete('" + path + ".b64')", 30)
    assert result.returncode == 0, result.stderr
    code = ("import json,sys,os;p=json.load(open('" + path + "',encoding='utf-8'));os.unlink('" + path
            + "');sys.argv=['<verified-theta-driver>',*p['args']];exec(compile(p['script'],'<verified-theta-driver>','exec'))")
    result = ssh(host, "$ErrorActionPreference='Stop'; & '" + python + "' -I -c '" + code.replace("'", "''")
                 + "'; exit $LASTEXITCODE", seconds)
    if result.returncode:
        raise RuntimeError(host + ' remote driver exit ' + str(result.returncode) + ': ' + result.stderr[-2000:]
                           + result.stdout[-1000:])
    return json.loads(result.stdout)


def elevated(script, args, seconds=600):
    work = Path(tempfile.mkdtemp(prefix='elevated-install-'))
    out, err, runner = work / 'out.json', work / 'err.txt', work / 'run.ps1'
    quoted = ' '.join("'" + str(a).replace("'", "''") + "'" for a in args)
    runner.write_text("$ErrorActionPreference='Stop'\n& '" + sys.executable + "' -I '" + str(script) + "' " + quoted
                      + " 1> '" + str(out) + "' 2> '" + str(err) + "'\nexit $LASTEXITCODE\n", encoding='utf-8')
    command = ("$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ArgumentList "
               "'-NoProfile -ExecutionPolicy Bypass -File \"" + str(runner) + "\"'; exit $p.ExitCode")
    result = subprocess.run(['powershell', '-NoProfile', '-Command', command], capture_output=True, text=True,
                            timeout=seconds)
    if result.returncode:
        raise RuntimeError('elevated exit ' + str(result.returncode) + ': '
                           + (err.read_text(encoding='utf-8', errors='replace')[-2000:] if err.exists() else ''))
    raw = out.read_bytes()
    return json.loads(raw.decode('utf-16') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8-sig'))


def run_json(args, seconds=300):
    return json.loads(subprocess.run([sys.executable, '-I', *map(str, args)], capture_output=True, text=True,
                                     encoding='utf-8', check=True, timeout=seconds).stdout)


def main():
    ci = json.loads(subprocess.run(['gh', 'run', 'view', RUN, '--repo', 'OneCielAI/ciel-runtime',
                                    '--json', 'headSha,status,conclusion,url'],
                                   capture_output=True, text=True, check=True, timeout=30).stdout)
    assert ci['headSha'] == SHA and ci['status'] == 'completed' and ci['conclusion'] == 'success', ci
    meta = package_metadata(SHA)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    def save(name, value):
        (EVIDENCE / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    save('publish-ci.json', ci)
    save('published-theta.json', meta)
    args = [SHA, meta['version'], meta['tarball'], meta['integrity']]
    home = subprocess.run(['powershell', '-NoProfile', '-Command',
                           "[Console]::Write([Environment]::GetEnvironmentVariable('CIEL_RUNTIME_HOME','User'))"],
                          capture_output=True, text=True, check=True, timeout=30).stdout.strip()
    assert home and (Path(home) / 'ciel_runtime.py').is_file()
    summary = {'published': meta, 'installs': [], 'smokes': {}}

    # Local installs carry another session's 2026-12-14 hotfix (and npm the AGY
    # overlay): three-way merge against the installed published base keeps them. Plan all, then apply.
    local_merge = [NPM, home, CELLY]
    plan = run_json([MERGER, BASE, meta['version'], *local_merge])
    save('local-merge-plan.json', plan)
    assert not any(row['conflicts'] for row in plan), plan
    merged = run_json([MERGER, BASE, meta['version'], '--apply', *local_merge])
    save('installed-local-merge.json', merged)
    assert all(row['applied'] for row in merged), merged
    for row in merged:
        summary['installs'].append({'target': row['target'], 'mode': 'merge', 'writes': len(row['writes']),
                                    'kept_local_only': len(row['kept_local_only']), 'restarted': False})
    # Grant is a clean 50add5c install.
    grant = elevated(INSTALLER, [*args, GRANT])
    save('installed-grant.json', grant)
    summary['installs'] += [{'mode': 'copy', **{k: r[k] for k in ('target', 'version', 'checked', 'changed', 'restarted')}}
                            for r in grant]
    for name, target in (('home', home), ('npm', NPM), ('celly', CELLY)):
        summary['smokes'][name] = run_json([SMOKE, target, meta['version']], 120)
    summary['smokes']['grant'] = elevated(SMOKE, [GRANT, meta['version']])
    for name, host, python, target in REMOTES:
        if name.startswith('poseidon'):
            # Poseidon keeps its uncommitted n360 work_parallel_workspace.py patch.
            poseidon_base = REMOTE_BASES.get(name, BASE)
            plan = remote(host, python, MERGER.read_text(encoding='utf-8'), [poseidon_base, meta['version'], target])
            save(name + '-merge-plan.json', plan)
            assert not plan[0]['conflicts'], plan
            installed = remote(host, python, MERGER.read_text(encoding='utf-8'),
                               [poseidon_base, meta['version'], '--apply', target])
            save('installed-' + name + '-merge.json', installed)
            assert installed[0]['applied'], installed
            summary['installs'].append({'target': target, 'mode': 'merge', 'writes': len(installed[0]['writes']),
                                        'kept_local_only': installed[0]['kept_local_only'], 'restarted': False})
        else:
            installed = remote(host, python, INSTALLER.read_text(encoding='utf-8'), [*args, target])
            save('installed-' + name + '.json', installed)
            summary['installs'] += [{'mode': 'copy', **{k: r[k] for k in ('target', 'version', 'checked', 'changed',
                                                                           'restarted')}} for r in installed]
        summary['smokes'][name] = remote(host, python, SMOKE.read_text(encoding='utf-8'), [target, meta['version']],
                                         seconds=180)
    for name, smoke in summary['smokes'].items():
        save('installed-' + name + '-smoke.json', smoke)
    summary['all_smokes_ok'] = all(s.get('ok') for s in summary['smokes'].values())
    save('summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
