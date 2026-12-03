"""Verified worktree removal requested by a Work lifecycle event."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .work_parallel import WorkParallelError
from .worktree_cleanup import cleanup_worktree
from .work_parallel_workspace import observe, remove


def _remove_workspace(workspace, lease, host, remote_ref, *, config_dir):
    from .work_history_assets import preserve_completed

    target = Path(workspace)
    if lease.get("workspace"):
        binding = lease["workspace"]
        if target.resolve() != Path(binding["path"]).resolve():
            raise WorkParallelError("workspace is not owned by this lease")
        record = observe(binding["repo"], lease["id"], config_dir=config_dir)
        return remove(binding["repo"], lease["id"], host_id=lease["host_id"], active=lease["slot"],
                      idle_proof=lease["idle_proof"], expected_head=record["head"],
                      approved_target=host.get("approved_target"),
                      remote_ref=remote_ref or "refs/heads/" + record["branch"], config_dir=config_dir,
                      preserve=lambda head: preserve_completed(lease, config_dir, repo=binding['repo'],
                          branch=record['branch'], head=head, require_transcript=True))
    # A model-selected path or root containment alone is not an ownership proof.
    # Until the native adapter supplies an observed workspace binding, retain it.
    observed = host.get("workspace_binding")
    if (not isinstance(observed, dict) or observed.get("host_id") != lease["host_id"]
            or observed.get("lease_id") != lease["id"] or observed.get("idle") is not True
            or not isinstance(observed.get("path"), str)
            or Path(observed["path"]).resolve() != target.resolve()):
        raise WorkParallelError("verified native workspace ownership and idle binding unavailable; worktree retained")
    def git(*args):
        done = subprocess.run(["git", "-C", str(target), *args], capture_output=True, text=True,
                              encoding="utf-8", timeout=30, check=False)
        if done.returncode:
            raise WorkParallelError("workspace is not a readable Git worktree; retained")
        return done.stdout.strip()
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    repo = common.parent
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch == 'HEAD':
        raise WorkParallelError('verified branch archive unavailable; worktree retained')
    ref = remote_ref or "refs/heads/" + branch
    try:
        return cleanup_worktree(repo, target, owned_root=repo / ".claude" / "worktrees",
                                expected_head=git("rev-parse", "HEAD"), active=lease["slot"],
                                approved_target=host.get("approved_target"), remote_ref=ref,
                                preserve=lambda head: preserve_completed(lease, config_dir, repo=repo,
                                    branch=branch, head=head, require_transcript=True))
    except ValueError as error:
        raise WorkParallelError(str(error)) from error
