"""Explicit, pinned offline recovery for workspace port reservations.

No process is stopped and no listener is contacted except the selected local
port's health probe. Unknown process liveness is never interpreted as dead.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from . import workspace_router_selection as selection


def _snapshot(path: Path) -> tuple[bytes, dict[str, Any]]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = b''
    try:
        payload = json.loads(raw) if raw else {'version': 1, 'workspaces': {}}
    except ValueError as error:
        raise ValueError('registry unreadable; restore a verified backup; original preserved') from error
    if not isinstance(payload, dict) or not isinstance(payload.get('workspaces'), dict):
        raise ValueError('registry schema invalid; original preserved')
    return raw, payload


def status(path: Path) -> dict[str, Any]:
    raw, payload = _snapshot(path)
    lock_path = path.with_suffix(path.suffix + '.lock')
    return {'fingerprint': hashlib.sha256(raw).hexdigest(), 'lock_present': lock_path.exists(),
            'reservations': [{'workspace': row.get('workspace'), 'port': row.get('port'),
                              'reservation': row.get('reservation', 'auto')}
                             for row in payload['workspaces'].values() if isinstance(row, dict)]}


@contextmanager
def _lock(path: Path):
    # Same O_EXCL file as launch selection: cannot race an active registry writer.
    lock = path.with_suffix(path.suffix + '.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise ValueError('registry lock still held; close its owner normally and retry; nothing was removed') from error
    try:
        os.write(fd, json.dumps({'pid': os.getpid(), 'identity': selection._process_identity(os.getpid())}).encode('ascii'))
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)


def release(path: Path, workspace: str, expected_fingerprint: str, *, confirmed: bool = False,
            health=selection.probe_router_health, available=selection.port_is_free) -> dict[str, Any]:
    if not confirmed:
        raise ValueError('release needs --confirm after router-registry status')
    target = selection.workspace_identity(workspace)
    if not target:
        raise ValueError('exact --workspace is required')
    with _lock(path):
        raw, payload = _snapshot(path)
        if not expected_fingerprint or hashlib.sha256(raw).hexdigest() != expected_fingerprint:
            raise ValueError('registry changed; read router-registry status again')
        key = selection.workspace_digest(target)
        row = payload['workspaces'].get(key)
        if not isinstance(row, dict) or selection.workspace_identity(row.get('workspace')) != target:
            raise ValueError('workspace reservation not found')
        port = selection._record_port(row)
        if not port or health(port) is not None or not available(port):
            raise ValueError('reservation has a listener or unknown port; nothing released')
        # Explicit mappings are never recycled automatically. Here the person
        # selected the exact owner and snapshot, but every liveness guard stays.
        if not selection._inactive_reservation(dict(row, reservation='auto'), path):
            raise ValueError('reservation has live or unknown owner evidence; nothing released')
        # Recheck the port after filesystem/process inspection.
        if health(port) is not None or not available(port):
            raise ValueError('port changed during inspection; nothing released')
        del payload['workspaces'][key]
        selection._save_registry(path, payload)
    return {'released': True, 'workspace': target, 'port': port}


def menu_recover(path: Path, prompt) -> list[str]:
    """Use the same pinned authority; cancellation and unknown owners preserve state."""
    try:
        snapshot = status(path)
        listing = [str(row['workspace']) + ' : ' + str(row['port']) for row in snapshot['reservations']]
        workspace = prompt('Exact offline workspace to release (' + '; '.join(listing) + ')', '')
        if not workspace:
            return listing
        confirmation = prompt('Release only if no live/unknown owner or listener; type RELEASE', '')
        if confirmation != 'RELEASE':
            return ['Cancelled; reservation preserved']
        result = release(path, workspace, snapshot['fingerprint'], confirmed=True)
        return ['Released offline reservation: ' + str(result['port'])]
    except (ValueError, OSError) as error:
        return [str(error)]


def command(args: Any) -> int:
    # Lazy runtime_paths import: the command is lease-free even when launches
    # cannot pass a stale registry lock.
    from .runtime_paths import WORKSPACE_ROUTER_REGISTRY_PATH
    try:
        if args.action == 'status':
            result = status(WORKSPACE_ROUTER_REGISTRY_PATH)
        else:
            result = release(WORKSPACE_ROUTER_REGISTRY_PATH, args.workspace,
                             args.expected_fingerprint, confirmed=args.confirm)
        print(json.dumps({'ok': True, **result}, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        return 1
