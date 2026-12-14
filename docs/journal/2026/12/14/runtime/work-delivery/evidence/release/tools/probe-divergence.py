"""Report target files that differ from the published package they were installed from.

Read-only. usage: python probe-divergence.py <base version> <new version> <target>
Prints {target, version, diverged: [...], diverged_and_released: [...]} where the second
list is the diverged files the new release also changes (a whole-copy install would
overwrite local edits there; elsewhere a whole-copy install also overwrites them).
"""
import base64
import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath


def wanted(rel):
    return ('/' not in rel or rel.startswith(('ciel_runtime_support/', 'scripts/', 'npm-bin/'))
            or rel == 'docs/CLI-Reference.md')


def fetch(version):
    with urllib.request.urlopen('https://registry.npmjs.org/@one-ciel-ai%2fciel-runtime/' + version, timeout=60) as r:
        meta = json.load(r)
    with urllib.request.urlopen(meta['dist']['tarball'], timeout=180) as r:
        raw = r.read()
    kind, expected = meta['dist']['integrity'].split('-', 1)
    assert kind == 'sha512' and base64.b64encode(hashlib.sha512(raw).digest()).decode() == expected
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for member in archive.getmembers():
            p = PurePosixPath(member.name)
            rel = '/'.join(p.parts[1:])
            if rel and member.isfile() and wanted(rel):
                files[rel] = archive.extractfile(member).read()
    return files


def norm(data):
    return data.replace(b'\r\n', b'\n')


base_version, new_version, target = sys.argv[1], sys.argv[2], Path(sys.argv[3])
base, new = fetch(base_version), fetch(new_version)
constants = (target / 'ciel_runtime_support/runtime_constants.py').read_text(encoding='utf-8')
version = next((line.split('"')[1] for line in constants.splitlines() if line.startswith('VERSION = "')), None)
diverged = sorted(rel for rel, data in base.items()
                  if rel not in ('package.json', 'ciel_runtime_support/runtime_constants.py')
                  and (target / rel).is_file() and norm((target / rel).read_bytes()) != norm(data))
released = sorted(rel for rel in diverged if norm(new.get(rel, b'')) != norm(base[rel]))
print(json.dumps({'target': str(target), 'version': version, 'diverged': diverged,
                  'diverged_and_released': released}))
