"""Narrow, evidence-backed offline repair, not a snapshot restore API.

A corrupt operator source needs an otherwise exact validated board mirror.
A corrupt board document phase needs all roots explicitly planning already.
No effect, approval, unknown-outcome state or replay receipt is inferred or replaced.
"""
from __future__ import annotations

import copy
import hashlib
import os
import re
import stat
import time
from contextlib import ExitStack
from pathlib import Path

from . import work_sqlite_store as storage
from .durable_file_lock import exclusive_file_lock
from .work_operator_intents import MAX_BYTES, WorkOperatorIntents, _from_board
from .work_plan_store import MAX_WORK_PLAN_BYTES, WorkPlanStore
from .work_plan_tree import WorkStateUnavailable


def _refuse(message):
    from .work_storage_errors import StorageRequestError
    raise StorageRequestError(message)


def _safe_path(root, path):
    root, path = Path(root), Path(path)
    if path.resolve() != path.absolute() or not path.resolve().is_relative_to(root.resolve()):
        _refuse('repair refuses linked or out-of-workspace state; original preserved')
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            _refuse('repair refuses linked state; original preserved')
        try:
            facts = part.lstat()
            if (getattr(facts, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)
                    or (part == path and not (stat.S_ISDIR(facts.st_mode) or stat.S_ISREG(facts.st_mode)))
                    or (part == path and stat.S_ISREG(facts.st_mode) and facts.st_nlink != 1)):
                _refuse('repair refuses reparse points, special files and hard links; original preserved')
        except FileNotFoundError:
            pass
        if part == root:
            break
    return path


def _archive(db, scope, digest, raw, backend):
    # A separate, non-retention table: corrupt originals must never be parsed,
    # exposed by archive-get, or evicted by the ordinary completed-history job.
    db.execute('CREATE TABLE IF NOT EXISTS work_repair_originals ('
               'id INTEGER PRIMARY KEY AUTOINCREMENT, scope_key TEXT NOT NULL, '
               'digest TEXT NOT NULL, backend TEXT NOT NULL, original BLOB NOT NULL, '
               'created_at REAL NOT NULL)')
    return db.execute('INSERT INTO work_repair_originals(scope_key,digest,backend,original,created_at) '
                      'VALUES(?,?,?,?,?)', (scope, digest, backend, raw, time.time())).lastrowid


def _candidate(intent, mirror, key, column_version):
    try:
        doc = storage._decode(intent.decode('utf-8'))
        row = doc['intents'][key]
        if not isinstance(row, dict) or row.get('source') in ('web', 'rest', 'ctl'):
            _refuse('repair supports only an invalid operator source with an exact valid board mirror')
        proof = mirror.get('rest_operations', {}).get(key)
        if not isinstance(proof, dict) or proof.get('source') not in ('web', 'rest', 'ctl'):
            _refuse('repair needs this receipt with its explicit valid source in the current board mirror')
        proof = _from_board(proof)
        amended = copy.deepcopy(doc)
        amended['intents'][key]['source'] = proof.get('source')
        WorkOperatorIntents._validate(amended)
        if amended['intents'][key] != proof:
            _refuse('repair mirror differs beyond source; effect and replay fields cannot be reconstructed')
        # Whole-document validation above refuses other damaged rows too. Keep
        # every key and every field, then advance beyond both stored floors.
        version = amended['version']
        if type(column_version) is not int or column_version < 0:
            _refuse('repair needs a valid stored version floor; original preserved')
        amended['version'] = max(version, column_version) + 1
        WorkOperatorIntents._validate(amended)
        encoded = storage._encode(amended).encode('utf-8')
        if len(encoded) > MAX_BYTES:
            _refuse('repaired document exceeds its existing size bound; original preserved')
        return amended, proof
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError) as exc:
        from .work_storage_errors import StorageRequestError
        if isinstance(exc, StorageRequestError):
            raise
        _refuse('repair cannot prove a source-only correction with strict schema validation; original preserved')


def _board_candidate(raw, rows, column_version, sqlite):
    from .work_plan_tree import PHASES, normalize_document
    try:
        doc = storage._decode(raw.decode('utf-8'))
        if not isinstance(doc, dict) or doc.get('phase') in PHASES:
            _refuse('board repair supports only an invalid document phase with every root explicitly planning')
        amended = copy.deepcopy(doc)
        amended['phase'] = 'planning'
        proof = copy.deepcopy(amended)
        if sqlite:
            order = proof.pop('_sqlite_node_order')
            if (not isinstance(order, list) or len(order) != len(set(order))
                    or set(order) != set(rows)):
                _refuse('board ordering is corrupt; source-only phase repair cannot infer nodes')
            proof['nodes'] = [storage._decode(rows[key]) for key in order]
        if not isinstance(proof.get('nodes'), list) or any(
                not isinstance(row, dict) or (row.get('parent_id') is None and row.get('phase') != 'planning')
                for row in proof['nodes']):
            _refuse('board repair never reconstructs or revokes execution approval; every root must already be planning')
        normalize_document(proof)
        if type(doc.get('version')) is not int or doc['version'] < 0 or type(column_version) is not int or column_version < 0:
            _refuse('repair needs a valid stored version floor; original preserved')
        amended['version'] = max(doc['version'], column_version) + 1
        return amended
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError, RecursionError):
        _refuse('board repair needs valid nodes, ordering, receipt and schema fields; original preserved')


def run(state_dir, config_dir, *, target, options, scope_identity=None, apply=False):
    if target != 'workspace':
        _refuse('receipt repair requires target workspace; device state is never replaced')
    allowed = {'store_name', 'record_key', 'scope_key', 'expected_digest'}
    store_name = options.get('store_name')
    max_bytes = MAX_WORK_PLAN_BYTES if store_name == 'boards' else MAX_BYTES
    if set(options) - allowed or store_name not in ('operator_intents', 'boards'):
        _refuse('repair accepts only store_name=operator_intents|boards, record_key, scope_key and expected_digest')
    scope = options.get('scope_key')
    if scope_identity is not None:
        own = hashlib.sha256(str(scope_identity).encode()).hexdigest()
        if scope is not None and scope != own:
            _refuse('repair is limited to this conversation scope; original preserved')
        scope = own
    if not isinstance(scope, str) or not re.fullmatch('[0-9a-f]{64}', scope):
        _refuse('offline repair requires the exact conversation scope_key from its work-sessions folder')
    key = options.get('record_key')
    from .work_operator_intents import _valid_key
    if not _valid_key(key):
        _refuse('repair requires one exact operator record_key')
    state_dir = Path(state_dir)
    board_path = _safe_path(state_dir, state_dir / 'work-sessions' / scope / 'work-plan.json')
    intents = WorkOperatorIntents.beside(board_path)
    _safe_path(state_dir, intents.path)
    for source in (board_path, intents.path):
        _safe_path(state_dir, source.with_name(source.name + '.lock'))
        _safe_path(state_dir, source.with_name(source.name + '.io.lock'))
    db_path = _safe_path(state_dir, storage.workspace_db_path(state_dir))
    for suffix in ('-wal', '-shm'):
        _safe_path(state_dir, Path(str(db_path) + suffix))
    with ExitStack() as locks:
        if apply:
            from .router_registry_recovery import _lock, _snapshot
            from .work_storage_migration import live_other_routers
            from .workspace_router_selection import _process_identity, _inactive_reservation
            registry = _safe_path(Path(config_dir), Path(config_dir) / 'workspace-router-ports.json')
            _safe_path(Path(config_dir), registry.with_suffix(registry.suffix + '.lock'))
            try:
                locks.enter_context(_lock(registry))
                _, reservations = _snapshot(registry)
            except (ValueError, OSError):
                _refuse('offline repair cannot fence router launches; close the registry lock owner normally and retry')
            def offline_reservation(row):
                if not isinstance(row, dict):
                    return False
                checked = dict(row, reservation='auto')
                lease = checked.get('launch_lease')
                # runtime_paths reserves a launch port before the prelaunch
                # menu opens. Our exact birth-pinned lease is not a router;
                # instance PID/client evidence is still checked below.
                birth = _process_identity(os.getpid())
                if (isinstance(lease, dict) and type(lease.get('pid')) is int
                        and lease['pid'] == os.getpid() and birth
                        and lease.get('identity') == birth):
                    checked.pop('launch_lease')
                return _inactive_reservation(checked, registry)

            # Keep launch selection fenced through commit. An actual router,
            # including this process, and unknown registration remain blocked.
            if (live_other_routers(Path(config_dir), current_pid=None, process_identity=_process_identity)
                    or any(not offline_reservation(row) for row in reservations['workspaces'].values())):
                _refuse('repair is offline only: stop every registered router, then use the prelaunch storage menu')
            locks.enter_context(exclusive_file_lock(board_path))
            locks.enter_context(exclusive_file_lock(intents.path))
        board = WorkPlanStore(board_path)
        source_path = intents.path if store_name == 'operator_intents' else board_path
        sqlite = intents._sqlite_enabled() if store_name == 'operator_intents' else board._sqlite_enabled()
        with storage.transaction(db_path, write=apply) as db:
            if sqlite:
                found = db.execute('SELECT body,version FROM work_documents WHERE store_name=? AND scope_key=?', (store_name, scope)).fetchone()
                if found is None:
                    _refuse('repair needs an existing operator document; no empty initialization is allowed')
                raw = found[0].encode('utf-8')
                floor = found[1]
            else:
                try:
                    if source_path.stat().st_size > max_bytes:
                        _refuse('repair source exceeds its existing size bound; original preserved')
                    raw = source_path.read_bytes()
                except OSError:
                    _refuse('repair source is missing or unreadable; no empty initialization is allowed')
                floor = 0
            if len(raw) > max_bytes:
                _refuse('repair source exceeds its existing size bound; original preserved')
            if store_name == 'operator_intents':
                try:
                    mirror = board.read_snapshot()
                except WorkStateUnavailable:
                    _refuse('repair needs a current valid board mirror; original preserved')
                amended, proof = _candidate(raw, mirror, key, floor)
                repaired_field = 'source'
                corrected = proof['source']
            else:
                if key != 'metadata':
                    _refuse('board phase repair requires record_key=metadata; node edits are not supported')
                rows = dict(db.execute("SELECT record_key,body FROM work_records WHERE store_name='boards' AND scope_key=?", (scope,))) if sqlite else {}
                mirror = rows
                amended = _board_candidate(raw, rows, floor, sqlite)
                if len(storage._encode(amended).encode('utf-8')) > max_bytes:
                    _refuse('repaired board exceeds its existing size bound; original preserved')
                repaired_field, corrected = 'phase', 'planning'
            # Pin exact corrupt bytes, SQLite version floor, and the *whole*
            # mirror including unrelated board changes since preview.
            pin = storage._encode({'store': store_name, 'scope': scope, 'key': key, 'backend': 'sqlite' if sqlite else 'json',
                                   'raw_sha256': hashlib.sha256(raw).hexdigest(),
                                   'floor': floor, 'mirror': mirror})
            digest = hashlib.sha256(pin.encode()).hexdigest()
            result = {'store_name': store_name, 'scope_key': scope,
                      'backend': 'sqlite' if sqlite else 'json', 'field': repaired_field,
                      'expected_digest': digest, 'version': amended['version'],
                      'corrected_value': corrected, 'applied': False, 'offline_only': True}
            if not apply:
                return result
            if options.get('expected_digest') != digest:
                _refuse('repair preview changed; reread repair-preview and explicitly confirm again')
            # Archive commits before a JSON replace; failure leaves either the
            # untouched original or a durable original + repaired file. SQLite
            # archives and the record update commit/rollback together.
            repair_id = _archive(db, scope, digest, raw, result['backend'])
            if sqlite:
                db.execute('UPDATE work_documents SET body=?,version=?,updated_at=? WHERE store_name=? AND scope_key=?',
                           (storage._encode(amended), amended['version'], time.time(), store_name, scope))
            else:
                db.commit()
                from .durable_json_file import save
                save(source_path, amended)
            return {**result, 'applied': True, 'repair_id': repair_id}
