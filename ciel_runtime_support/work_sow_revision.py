"""Read-only content revisions for optional Work SOW references.

No admission decision depends on these values. Read in bounded chunks, only
regular files, and no more bytes than the size observed before reading. Hashes
are never cached across projections: size/mtime alone cannot prove unchanged
content. Only digests and read outcomes leave this module, never document text.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

ABSENT_REVISION = "sow1:none"
CHUNK_BYTES = 64 * 1024


def _signature(row):
    return row.st_size, row.st_mtime_ns


def _file_digest(path):
    digest = hashlib.sha256()
    # Check before open so named pipes/devices never become blocking readers;
    # O_NONBLOCK also covers one swapped in between the check and the open.
    if not stat.S_ISREG(path.stat().st_mode):
        return "not_file", None, None
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            return "not_file", None, None
        # Never more than the size seen at open: a file that keeps growing
        # still finishes, and memory stays one chunk.
        remaining = before.st_size
        while remaining:
            chunk = stream.read(min(CHUNK_BYTES, remaining))
            if not chunk:
                return "changing", None, before.st_size
            digest.update(chunk)
            remaining -= len(chunk)
        after = os.fstat(stream.fileno())
    if _signature(before) != _signature(after) or _signature(after) != _signature(path.stat()):
        # Written while being read: no digest is a fact; the next snapshot reads it again.
        return "changing", None, after.st_size
    return "readable", digest.hexdigest(), after.st_size


def reference_projection(reference, root=None):
    """Return {item_sow: object|null, item_sow_revision: string}, non-blocking.

    Relative paths use the session's workspace, not a fork worktree or router
    process cwd. The original reference is retained exactly. Missing/unreadable
    references still have a stable revision and never become absence.
    """
    if not reference:
        return {"item_sow": None, "item_sow_revision": ABSENT_REVISION}
    raw = str(reference["path"])
    item_id = str(reference.get("item_id") or "")
    resolved = raw
    status, content, size = "unreadable", None, None
    try:
        if root is None:
            from .work_sow import workspace_root
            root = workspace_root()
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = Path(root) / path
        resolved = os.path.abspath(path)
        for _ in range(2):  # One re-read when a write landed mid-read.
            status, content, size = _file_digest(Path(resolved))
            if status != "changing":
                break
    except (FileNotFoundError, NotADirectoryError):
        status, content, size = "missing", None, None
    except (OSError, ValueError, RuntimeError):
        status, content, size = "unreadable", None, None
    basis = {"v": 1, "path": raw, "item_id": item_id, "resolved_path": resolved,
             "status": status, "content_sha256": content, "size": size}
    revision = "sow1:" + hashlib.sha256(json.dumps(
        basis, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    sow = {key: value for key, value in basis.items() if key != "v"}
    sow["revision"] = revision
    return {"item_sow": sow, "item_sow_revision": revision}
