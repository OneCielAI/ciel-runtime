"""Optional review attachments outside the frozen finalization/stranded rows."""
from __future__ import annotations

import json
import os
from pathlib import Path
import uuid

from .work_sow_field import normalize


def _path(journal, row):
    digest = row.get('decision_digest')
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        return None
    return Path(journal).parent / 'work-sow-addenda' / (digest + '.json')


def save(journal, row, raw):
    """Write before the frozen decision commits; uncommitted files are never projected."""
    ref = normalize(raw)
    if ref is None:
        return
    path = _path(journal, row)
    if path is None:
        raise ValueError('invalid review attachment identity')
    data = {'lease_id': row['lease_id'], 'decision_id': row['decision_id'],
            'decision_digest': row['decision_digest'], 'sow_addendum': ref}
    path.parent.mkdir(parents=True, exist_ok=True)
    from .channel_message_repository import exclusive_file_lock
    with exclusive_file_lock(path):
        if path.exists():
            if json.loads(path.read_text(encoding='utf-8')) != data:
                raise ValueError('review SOW attachment already recorded differently')
            return
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('x', encoding='utf-8') as stream:
                json.dump(data, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read(journal, row):
    """Only the committed decision's exact attachment; old readers ignore this sidecar."""
    if row.get('decision') != 'rework' and not row.get('replacement_lease_id'):
        return None
    path = _path(journal, row)
    if path is None:
        return None
    try:
        with path.open('rb') as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            return None
        data = json.loads(raw)
        if all(data.get(key) == row.get(key) for key in ('lease_id', 'decision_id', 'decision_digest')):
            return normalize(data.get('sow_addendum'))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None
