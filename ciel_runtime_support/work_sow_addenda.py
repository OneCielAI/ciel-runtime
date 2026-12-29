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


def _write_once(path, data, *, replace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    from .channel_message_repository import exclusive_file_lock
    with exclusive_file_lock(path):
        if path.exists() and not replace:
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
    _write_once(path, data)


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


# --- main's own rework instructions ---------------------------------------
#
# rework_instructions, findings and the rework packet were only hashed into the
# decision digest: neither the review row nor the rework fork's prompt carried
# them, so a fork saw main's `evidence` alone (found 2026-12-29). The rows are
# frozen, so the text is kept beside them like the SOW addendum, in its own file.

# Main's instructions for a rework: delivered to the fork, never stored in the review row.
INSTRUCTIONS_LIMIT = 20_000
DETAILS_BYTES = 8 * 1024 * 1024
DETAILS_PROMPT_CHARS = 24_000
_PACKET = ('failed_qa', 'observed', 'fix', 'evidence_required')


def rework_details(args):
    """Main's rework text by field, or None when it sent none beyond evidence."""
    from .work_parallel_report_shape import clean_strings, clean_text
    packet = args.get('rework') if isinstance(args.get('rework'), dict) else {}
    details = {'instructions': clean_text(args.get('rework_instructions'), INSTRUCTIONS_LIMIT) or '',
               'findings': clean_strings(args.get('findings')),
               **{key: clean_strings(packet.get(key)) for key in _PACKET}}
    return details if any(details.values()) else None


def _details_path(journal, row):
    path = _path(journal, row)
    return None if path is None else path.with_name(path.stem + '.rework.json')


def save_details(journal, row, details):
    """Write before the decision commits. The rework packet is not part of the decision
    digest, so a retry of an uncommitted decision may carry other text: the last one counts."""
    path = _details_path(journal, row)
    if details is None:
        if path is not None:
            path.unlink(missing_ok=True)  # an uncommitted attempt's packet
        return
    if path is None:
        raise ValueError('invalid review attachment identity')
    _write_once(path, {'lease_id': row['lease_id'], 'decision_id': row['decision_id'],
                       'decision_digest': row['decision_digest'], 'details': details}, replace=True)


def read_details(journal, row):
    """{text, path, truncated} for the rework fork's prompt, or None."""
    if row.get('decision') != 'rework' and not row.get('replacement_lease_id'):
        return None
    path = _details_path(journal, row)
    if path is None:
        return None
    try:
        with path.open('rb') as stream:
            raw = stream.read(DETAILS_BYTES + 1)
        if len(raw) > DETAILS_BYTES:
            return None
        data = json.loads(raw)
        if any(data.get(key) != row.get(key) for key in ('lease_id', 'decision_id', 'decision_digest')):
            return None
        details = data['details']
        lines = [details['instructions']] if details.get('instructions') else []
        for key in ('findings', *_PACKET):
            lines += [key + ':', *('- ' + value for value in details[key])] if details.get(key) else []
        text = '\n'.join(lines)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None
    return {'text': text[:DETAILS_PROMPT_CHARS], 'path': str(path),
            'truncated': len(text) > DETAILS_PROMPT_CHARS} if text else None
