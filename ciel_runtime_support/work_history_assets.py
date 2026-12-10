"""Local, verified backing copies of completed Work artifacts."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .work_ledger_location import device_dir
from .work_parallel_workspace import WorkspaceError, _plain

MAX_TRANSCRIPT_BYTES = 64 * 1024 * 1024
_NATIVE_ID = re.compile(r'[A-Za-z0-9_-]{1,200}\Z')


def _git(repo, *args, trust=()):
    from .worktree_cleanup import _git as verified_git

    return verified_git(repo, *args, trust=trust)


def preserve_worktree(repo, branch, head, directory, *, trust=()):
    """Keep a self-contained Git bundle and verify its exact branch tip."""
    directory = _plain(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / 'worktree.bundle'
    ref = 'refs/heads/' + branch
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        candidate = Path(scratch) / target.name
        _git(repo, 'bundle', 'create', str(candidate), ref, trust=trust)
        # Verify without depending on any objects from the source repository.
        empty = Path(scratch) / 'verify'
        empty.mkdir()
        subprocess.run(['git', '-C', str(empty), 'init', '-q'], check=True,
                       capture_output=True, timeout=30)
        selected = _plain(target) if target.exists() else candidate
        _git(empty, 'bundle', 'verify', str(selected))
        if _git(empty, 'bundle', 'list-heads', str(selected), ref).split() != [head, ref]:
            raise WorkspaceError('archive branch tip changed; worktree retained')
        _git(empty, 'fetch', '--no-tags', str(selected), ref)
        if _git(empty, 'rev-parse', 'FETCH_HEAD^{commit}') != head:
            raise WorkspaceError('worktree archive could not restore the expected commit')
        if selected == candidate:
            with candidate.open('r+b') as stream:
                os.fsync(stream.fileno())
            candidate.replace(target)
    return target


def preserve_transcript(lease, directory, *, claude_scope):
    """Copy a bounded transcript only from an exact trusted Claude binding."""
    from .fork_turn_watch import subagents_dir

    session = claude_scope.get('session_id') or ''
    agent = lease.get('host_id') or ''
    if (claude_scope.get('runtime') != 'claude' or lease.get('scope') != 'claude:' + session
            or not _NATIVE_ID.fullmatch(session) or not _NATIVE_ID.fullmatch(agent)
            or not claude_scope.get('claude_config_dir') or not claude_scope.get('cwd')):
        raise WorkspaceError('matching Claude transcript binding unavailable')
    source = _plain(subagents_dir(claude_scope['claude_config_dir'], claude_scope['cwd'], session)
                    / f'agent-{agent}.jsonl')
    directory = _plain(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / 'transcript.jsonl'
    before = source.stat()
    if not source.is_file() or not 0 < before.st_size <= MAX_TRANSCRIPT_BYTES:
        raise WorkspaceError('transcript is not a bounded regular file')
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        candidate = Path(scratch) / target.name
        source_hash = hashlib.sha256()
        with source.open('rb') as reader, candidate.open('xb') as writer:
            remaining = before.st_size
            while remaining:
                chunk = reader.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise WorkspaceError('transcript changed during archival')
                writer.write(chunk)
                source_hash.update(chunk)
                remaining -= len(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        after = source.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            raise WorkspaceError('transcript changed during archival')
        with candidate.open('rb') as stream:
            digest = _digest(stream)
        if digest != source_hash.hexdigest():
            raise WorkspaceError('transcript archive digest mismatch')
        if target.exists():
            with _plain(target).open('rb') as stream:
                if _digest(stream) != digest:
                    raise WorkspaceError('a different transcript is already retained')
        else:
            candidate.replace(target)
    return {'path': target, 'sha256': digest, 'bytes': before.st_size}


def asset_directory(config_dir, lease):
    key = hashlib.sha256((lease['scope'] + '\0' + lease['id']).encode('utf-8')).hexdigest()
    return _plain(Path(config_dir) / 'work-history-assets' / key)


def preserve_completed(lease, config_dir, *, repo=None, branch=None, head=None, require_transcript=False):
    from .durable_file_lock import exclusive_file_lock
    from .work_fork_api_retry import _active_claude_scope
    from .work_parallel_workspace import trusted_roots

    directory = asset_directory(config_dir, lease)
    directory.mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(directory / 'assets'):
        if repo is not None:
            preserve_worktree(repo, branch, head, directory, trust=trusted_roots(repo))
        if lease['scope'].startswith('claude:'):
            try:
                preserve_transcript(lease, directory, claude_scope=_active_claude_scope())
            except (OSError, WorkspaceError):
                if require_transcript:
                    raise WorkspaceError('verified transcript archive unavailable; worktree retained') from None
    return directory


def preserve_approved_transcript(store, lease_id):
    """Capture on finalization while the native session binding is available."""
    lease = store.read()['leases'].get(lease_id)
    if lease and lease['state'] == 'done' and not lease['slot']:
        try:
            preserve_completed(lease, device_dir(store.path))
        except (OSError, WorkspaceError):
            # Finalization retains the original files; an unavailable archive
            # must not roll back main's approval or permit destructive cleanup.
            pass
        binding = lease.get('workspace')
        if not binding:
            return
        from .work_parallel_workspace import observe, trusted_roots

        try:
            record = observe(binding['repo'], lease_id, config_dir=device_dir(store.path))
            trust = trusted_roots(record['repo']) + trusted_roots(record['path'])
            if (record['status'] == 'ready' and record['idle'] and record['host_id'] == lease['host_id']
                    and record['idle_proof'] == lease['idle_proof']
                    and not _git(record['path'], 'status', '--porcelain', '--untracked-files=all', '--ignored', trust=trust)):
                preserve_completed(lease, device_dir(store.path), repo=record['repo'],
                                   branch=record['branch'], head=record['head'])
        except (OSError, ValueError, subprocess.SubprocessError):
            # A dirty, unavailable, or superseded workspace remains in place.
            pass


def _digest(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()
