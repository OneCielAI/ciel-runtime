"""Three-way install of a published theta onto a target that carries a local overlay.

base   = the published package the target was installed from (integrity verified)
theirs = the new published package (integrity verified)
ours   = the target's current file

ours == base    -> take theirs (no local change to keep)
theirs == base  -> keep ours (the release does not touch the file)
both changed    -> git merge-file; any conflict aborts before a single write
Files the overlay added (not in base) are never touched.  Backups are written
next to the target before any replacement; nothing is restarted.

usage: python merge-install-theta.py <base version> <new version> [--apply] <target>...
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import uuid
from pathlib import Path, PurePosixPath

PACKAGE = '@one-ciel-ai%2fciel-runtime'


def wanted(rel: str) -> bool:
    return ('/' not in rel or rel.startswith(('ciel_runtime_support/', 'scripts/', 'npm-bin/'))
            or rel == 'docs/CLI-Reference.md')


GIT_HEADS: dict[str, str] = {}


def fetch(version: str) -> dict[str, bytes]:
    with urllib.request.urlopen(f'https://registry.npmjs.org/{PACKAGE}/{version}', timeout=60) as reply:
        meta = json.load(reply)
    assert meta['version'] == version
    GIT_HEADS[version] = meta.get('gitHead') or ''
    with urllib.request.urlopen(meta['dist']['tarball'], timeout=180) as reply:
        raw = reply.read()
    kind, expected = meta['dist']['integrity'].split('-', 1)
    assert kind == 'sha512' and base64.b64encode(hashlib.sha512(raw).digest()).decode() == expected, version
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        for member in archive.getmembers():
            p = PurePosixPath(member.name)
            assert p.parts[0] == 'package' and '..' not in p.parts and not p.is_absolute()
            rel = '/'.join(p.parts[1:])
            if rel and member.isfile() and wanted(rel):
                files[rel] = archive.extractfile(member).read()
    return files


def merge(ours: bytes, base: bytes, theirs: bytes) -> bytes | None:
    # A local overlay copied from a Windows checkout is CRLF while the package
    # is LF; merge on LF text and keep the overlay's line endings.
    crlf = b'\r\n' in ours
    work = Path(tempfile.mkdtemp(prefix='theta-merge-'))
    try:
        for name, data in (('ours', ours), ('base', base), ('theirs', theirs)):
            (work / name).write_bytes(data.replace(b'\r\n', b'\n'))
        result = subprocess.run(['git', 'merge-file', '-p', str(work / 'ours'), str(work / 'base'), str(work / 'theirs')],
                                capture_output=True)
        if result.returncode != 0:
            return None
        return result.stdout.replace(b'\n', b'\r\n') if crlf else result.stdout
    finally:
        shutil.rmtree(work, ignore_errors=True)


def ancestor_files(repo: str, commit: str, release_head: str, rels) -> dict[str, bytes]:
    """Files of a commit the release already contains (verified ancestor of its gitHead)."""
    check = subprocess.run(['git', '-C', repo, 'merge-base', '--is-ancestor', commit, release_head])
    assert check.returncode == 0, f'{commit} is not an ancestor of the release {release_head}'
    files = {}
    for rel in rels:
        shown = subprocess.run(['git', '-C', repo, 'show', f'{commit}:{rel}'], capture_output=True)
        if shown.returncode == 0:
            files[rel] = shown.stdout
    return files


def norm(data: bytes) -> bytes:
    return data.replace(b'\r\n', b'\n')


def plan(target: Path, base: dict[str, bytes], new: dict[str, bytes], contained: dict[str, bytes] | None = None):
    writes, conflicts, kept = {}, [], []
    for rel, theirs in sorted(new.items()):
        out = target / rel
        ours = out.read_bytes() if out.is_file() else None
        old = base.get(rel)
        if ours == theirs:
            continue
        if ours is None or ours == old or (contained and rel in contained and norm(ours) == norm(contained[rel])):
            # No local change, or the local edit is a commit the release contains.
            writes[rel] = theirs
        elif old == theirs:
            kept.append(rel)
        elif old is None:
            conflicts.append(rel + ' (added by both)')
        else:
            merged = merge(ours, old, theirs)
            if merged is None:
                conflicts.append(rel)
            else:
                writes[rel] = merged
    return writes, conflicts, kept


def main() -> None:
    base_version, new_version, *rest = sys.argv[1:]
    apply = '--apply' in rest
    contained_ref = None
    if '--contains' in rest:
        index = rest.index('--contains')
        contained_ref = rest[index + 1:index + 3]  # repo, commit
        del rest[index:index + 3]
    targets = [Path(t).resolve() for t in rest if t != '--apply']
    for target in targets:
        assert (target / 'ciel_runtime.py').is_file(), target
    base, new = fetch(base_version), fetch(new_version)
    contained = (ancestor_files(contained_ref[0], contained_ref[1], GIT_HEADS[new_version], new)
                 if contained_ref else None)
    report = []
    plans = {target: plan(target, base, new, contained) for target in targets}
    if any(conflicts for _, conflicts, _ in plans.values()):
        apply = False
    for target, (writes, conflicts, kept) in plans.items():
        row = {'target': str(target), 'writes': sorted(writes), 'conflicts': conflicts,
               'kept_local_only': kept, 'applied': False, 'restarted': False}
        if apply:
            backup = target.parent / ('runtime-before-' + new_version.rsplit('.', 1)[-1] + '-' + uuid.uuid4().hex)
            for rel, data in writes.items():
                out = target / rel
                if out.exists():
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(out, backup / rel)
                out.parent.mkdir(parents=True, exist_ok=True)
                temporary = out.with_name(out.name + '.install-' + uuid.uuid4().hex + '.tmp')
                try:
                    temporary.write_bytes(data)
                    temporary.replace(out)
                finally:
                    temporary.unlink(missing_ok=True)
            mismatch = [rel for rel, data in writes.items() if (target / rel).read_bytes() != data]
            assert not mismatch, mismatch
            row.update(applied=True, backup=str(backup))
        report.append(row)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
