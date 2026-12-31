"""Durable per-session storage for the Work plan document.

Every mutation runs under an in-process lock plus the cross-process advisory
file lock, re-reads the stored document, applies the change and replaces the
file atomically.  ``expected_version`` turns a write into a compare-and-swap:
a caller holding a stale version is rejected instead of overwriting a newer
plan.  A corrupt file is moved aside, never silently overwritten.
"""

from __future__ import annotations

import copy
import hashlib
import re
import json
import os
import threading
import time
import weakref
from pathlib import Path
from typing import Any, Callable

from ciel_runtime_support.channel_message_repository import exclusive_file_lock
from ciel_runtime_support.work_plan_tree import WorkPlanError, WorkStateUnavailable, empty_document, normalize_document

WORK_PLAN_FILE_NAME = "work-plan.json"
MAX_WORK_PLAN_BYTES = 32 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024
_WINDOWS_IO_RETRY_ATTEMPTS = 50
_PATH_IO_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()
_PATH_IO_LOCKS_GUARD = threading.Lock()


def _path_io_lock(path: Path) -> threading.RLock:
    """In-process per-path lock separating snapshot file reads from atomic replace.

    Creates no files or directories on disk so read_snapshot() stays strictly
    read-only while preventing separate WorkPlanStore instances in the same
    router (for example WorkSessionStore.read_snapshot() vs transaction()) from
    holding the target open during Windows os.replace() (Andy 2026-11-26).
    """
    key = os.path.normcase(str(path.resolve()))
    with _PATH_IO_LOCKS_GUARD:
        lock = _PATH_IO_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_IO_LOCKS[key] = lock
        return lock


def _retry_delay_seconds(attempt: int) -> float:
    return min(0.05, 0.002 * (attempt + 1))


def _read_bounded(handle: Any, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes without asking for a ``limit``-sized buffer.

    ``read(32 MiB + 1)`` cost about 6 ms even for a 600-byte board on Windows
    (2026-11-08), and the handle stayed open that long. Windows refuses
    ``os.replace`` onto an open file, so a concurrent writer's retries ran out.
    """

    chunks: list[bytes] = []
    total = 0
    while total <= limit:
        chunk = handle.read(min(READ_CHUNK_BYTES, limit + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)

# Observers are process-wide so writes through independently constructed stores
# reach the same subscriber. Events are invalidations, not an ordered journal.
WorkPlanChangeCallback = Callable[[Path, dict[str, Any], dict[str, Any]], Any]
_OBSERVERS: dict[object, WorkPlanChangeCallback] = {}
_OBSERVERS_LOCK = threading.Lock()


def subscribe_work_plan_changes(callback: WorkPlanChangeCallback) -> Callable[[], None]:
    """Subscribe to commits from all stores in this process.

    ``callback(path, before, after)`` receives detached documents after atomic
    replacement and outside store/file/observer locks. Filter by exact store path
    and project only safe fields before forwarding an event to external clients.
    Concurrent commits can deliver out of order; consumers must compare versions
    or reread. Unsubscribe is idempotent; an already captured callback may finish.
    Callback failures cannot roll back or fail a committed transaction.
    """

    if not callable(callback):
        raise TypeError("Work plan change callback must be callable")
    token = object()
    with _OBSERVERS_LOCK:
        _OBSERVERS[token] = callback

    def unsubscribe() -> None:
        with _OBSERVERS_LOCK:
            _OBSERVERS.pop(token, None)

    return unsubscribe


def _notify_changes(path: Path, before: dict[str, Any], after: dict[str, Any]) -> None:
    with _OBSERVERS_LOCK:
        callbacks = tuple(_OBSERVERS.values())
    for callback in callbacks:
        try:
            callback(path, copy.deepcopy(before), copy.deepcopy(after))
        except Exception:
            pass


class WorkPlanConflict(WorkPlanError):
    """The stored plan changed since the caller read it."""


class WorkPlanStore:
    def __init__(self, path: Path, *, log: Callable[[str, str], Any] | None = None) -> None:
        self.path = Path(path).resolve()
        self._lock = threading.RLock()
        self._log = log

    def _sqlite_location(self):
        # Session boards share the workspace DB, never a DB per conversation.
        if self.path.parent.parent.name == 'work-sessions':
            return self.path.parent.parent.parent / 'work-state.db', self.path.parent.name
        return self.path.parent / 'work-state.db', self.path.name

    def _sqlite_enabled(self):
        from .work_sqlite_store import is_sqlite_authoritative
        db, scope = self._sqlite_location()
        return is_sqlite_authoritative(db, 'board:' + scope)

    def _read_sqlite(self):
        from .work_sqlite_store import load_keyed_store
        from .work_parallel_primitives import WorkParallelConflict
        db, scope = self._sqlite_location()
        try:
            doc = load_keyed_store(db, 'boards', scope, 'nodes')
            if doc is None:
                return empty_document()
            order = doc.pop('_sqlite_node_order', [])
            rows = doc['nodes']
            if set(order) != set(rows) or len(order) != len(rows):
                raise WorkStateUnavailable('invalid Work plan node ordering in SQLite')
            doc['nodes'] = [rows[key] for key in order]
            return normalize_document(doc)
        except (WorkStateUnavailable, WorkParallelConflict):
            raise
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
            raise WorkStateUnavailable('invalid Work plan in SQLite; original preserved') from error

    @staticmethod
    def _sqlite_node_meta(_key, row):
        return {'state': row.get('status'), 'priority': row.get('priority'),
                'created_at': row.get('created_at'), 'updated_at': row.get('updated_at'),
                'terminal_at': row.get('updated_at') if row.get('status') == 'done' else None}

    def _write_sqlite(self, doc):
        from .work_sqlite_store import save_keyed_store
        db, scope = self._sqlite_location()
        stored = copy.deepcopy(doc)
        stored['_sqlite_node_order'] = [r['id'] for r in stored['nodes']]
        stored['nodes'] = {r['id']: r for r in stored['nodes']}
        save_keyed_store(db, 'boards', scope, stored, 'nodes', extract_meta=self._sqlite_node_meta)

    def migrate_storage(self, *, writers_quiesced=False):
        from .work_sqlite_store import migrate_json_keyed_store
        db, scope = self._sqlite_location()
        def loader():
            doc = self._read_unlocked()
            doc['_sqlite_node_order'] = [r['id'] for r in doc['nodes']]
            doc['nodes'] = {r['id']: r for r in doc['nodes']}
            return doc
        result = migrate_json_keyed_store(db, 'boards', scope, 'nodes', self.path, loader,
                                         extract_meta=self._sqlite_node_meta,
                                         writers_quiesced=writers_quiesced, authority_key='board:' + scope)
        return result

    def exists(self):
        if self._sqlite_enabled():
            from .work_sqlite_store import has_document
            db, scope = self._sqlite_location()
            return has_document(db, 'boards', scope)
        return self.path.is_file()

    def read(self) -> dict[str, Any]:
        with self._lock, exclusive_file_lock(self.path):
            return self._read_unlocked()

    def read_snapshot(self) -> dict[str, Any]:
        """Read one bounded snapshot without locks, directory creation or quarantine.

        This is intended for status/event consumers that must not create lock-file
        sidecars or mutate a corrupt artifact merely by observing it.
        """

        if self._sqlite_enabled():
            return self._read_sqlite()
        payload = None
        io_lock = _path_io_lock(self.path)
        for attempt in range(_WINDOWS_IO_RETRY_ATTEMPTS):
            try:
                with io_lock:
                    with self.path.open("rb") as handle:
                        payload = _read_bounded(handle, MAX_WORK_PLAN_BYTES)
                break
            except FileNotFoundError:
                return empty_document()
            except PermissionError as error:
                if attempt == _WINDOWS_IO_RETRY_ATTEMPTS - 1:
                    raise WorkStateUnavailable("work plan snapshot could not be read") from error
                time.sleep(_retry_delay_seconds(attempt))
            except OSError as error:
                raise WorkStateUnavailable("work plan snapshot could not be read") from error
        if payload is None:
            raise WorkStateUnavailable("work plan snapshot could not be read")
        if len(payload) > MAX_WORK_PLAN_BYTES:
            raise WorkStateUnavailable("work plan snapshot exceeds the size limit")
        try:
            return normalize_document(json.loads(payload.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
            raise WorkStateUnavailable("invalid Work plan snapshot") from error

    def transaction(
        self,
        mutate: Callable[[dict[str, Any]], Any],
        *,
        expected_version: int | None = None,
        semantic: bool = True,
        audit_only: bool = False,
        host_fact: bool = False,
        _deferred_notifications: list | None = None,
    ) -> tuple[dict[str, Any], Any]:
        """Apply ``mutate`` to a copy and persist it atomically.

        ``semantic=False`` is reserved for the side-wake ledger. It may change
        only nested ``side_handoffs[*].wake`` values and deliberately preserves
        the Work CAS version and semantic ``updated_at`` timestamp.
        ``audit_only=True`` is reserved for operator audit receipts. It may change
        only ``rest_operations`` and preserves the version and timestamp too: an
        audit receipt is not a plan change, and a version bump would invalidate
        leases whose approval is pinned to the board version.
        ``host_fact=True`` is reserved for the Work host's fork records: start
        times (work_fork_start_trace) and tokens (work_fork_usage). It may change
        only nodes' ``fork_starts`` and ``fork_tokens`` and preserves the version
        and timestamp for the same reason.
        """

        if expected_version is not None and type(expected_version) is not int:
            raise WorkPlanError("expected_version must be an integer")
        notification: tuple[dict[str, Any], dict[str, Any]] | None = None
        with self._lock, exclusive_file_lock(self.path):
            current = self._read_unlocked()
            if expected_version is not None and expected_version != current["version"]:
                if expected_version > current["version"]:
                    # Never-issued version: the caller guessed past an
                    # unchanged commit. Nothing else changed the plan.
                    raise WorkPlanConflict(
                        f"expected_version {expected_version} was never issued; the current version is "
                        f"{current['version']}. Use expected_version={current['version']}; versions advance "
                        "only when a change commits"
                    )
                raise WorkPlanConflict(
                    f"the plan changed (stored version {current['version']}, expected {expected_version}); "
                    "call work_status and retry"
                )
            working = copy.deepcopy(current)
            result = mutate(working)
            plan_change = semantic and not audit_only and not host_fact
            if plan_change:
                from .work_wait_clock import stamp_transitions
                stamp_transitions(current, working, now=time.time())
            if host_fact and working != current:
                before_masked, after_masked = copy.deepcopy(current), copy.deepcopy(working)
                for document in (before_masked, after_masked):
                    for node in document.get("nodes", []):
                        if isinstance(node, dict):
                            node.pop("fork_starts", None)
                            node.pop("fork_tokens", None)
                if before_masked != after_masked:
                    raise WorkPlanError("host fact transaction may change only fork start and token records")
            if audit_only and working != current:
                before_masked, after_masked = copy.deepcopy(current), copy.deepcopy(working)
                for document in (before_masked, after_masked):
                    document.pop("rest_operations", None)
                if before_masked != after_masked:
                    raise WorkPlanError("audit transaction may change only REST operation receipts")
            if not semantic and working != current:
                before_masked, after_masked = copy.deepcopy(current), copy.deepcopy(working)
                for document in (before_masked, after_masked):
                    for row in document.get("side_handoffs", {}).values():
                        if isinstance(row, dict):
                            row.pop("wake", None)
                if before_masked != after_masked:
                    raise WorkPlanError("non-semantic transaction may change only side handoff wake state")
            if working != current:
                if plan_change:
                    working["version"] = current["version"] + 1
                    working["updated_at"] = time.time()
                else:
                    working["version"] = current["version"]
                    working["updated_at"] = current["updated_at"]
                removed_ids = {node['id'] for node in current['nodes']} - {node['id'] for node in working['nodes']}
                if removed_ids:
                    removed_payload = {
                        'schema': 1, 'before_version': current['version'],
                        'after_version': working['version'], 'removed_at': time.time(),
                        'active_root': current.get('active_root'),
                        'nodes': [node for node in current['nodes'] if node['id'] in removed_ids],
                    }
                    if self._sqlite_enabled():
                        from .work_sqlite_store import archive_record
                        db, scope = self._sqlite_location()
                        archive_record(db, 'removed_work', scope,
                                       f'{current["version"]}-{time.time_ns()}',
                                       removed_payload, terminal_at=removed_payload['removed_at'],
                                       reason='board_node_removed')
                    else:
                        # Commit recovery evidence first. A failed board replacement
                        # may leave an unused archive, never a deletion without one.
                        from .durable_json_file import save
                        archive = self.path.parent / 'removed-work' / f'{current["version"]}-{time.time_ns()}.json'
                        save(archive, removed_payload)
                self._write_unlocked(working)
                notification = (copy.deepcopy(current), copy.deepcopy(working))
                current = working
        if notification is not None:
            if _deferred_notifications is not None:
                _deferred_notifications.append((self.path, *notification))
            else:
                _notify_changes(self.path, *notification)
        return current, result

    def expire_completed(self, *, now: float | None = None) -> int:
        from .work_plan_tree import expire_completed
        if not self.exists() or self.path.is_symlink():
            return 0
        _, removed = self.transaction(lambda doc: expire_completed(doc, now=now))
        return removed

    def _read_unlocked(self) -> dict[str, Any]:
        if self._sqlite_enabled():
            return self._read_sqlite()
        try:
            with self.path.open("rb") as handle:
                payload = _read_bounded(handle, MAX_WORK_PLAN_BYTES)
        except FileNotFoundError:
            return empty_document()
        except OSError as error:
            raise WorkStateUnavailable("work plan could not be read") from error
        if len(payload) > MAX_WORK_PLAN_BYTES:
            raise WorkStateUnavailable("work plan exceeds the size limit")
        try:
            return normalize_document(json.loads(payload.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
            quarantine = self.path.with_name(f"{self.path.name}.corrupt-{time.time_ns()}")
            try:
                with _path_io_lock(self.path):
                    os.replace(self.path, quarantine)
            except OSError as move_error:
                raise WorkStateUnavailable("invalid Work plan could not be quarantined; writes are blocked") from move_error
            if self._log is not None:
                self._log("WARN", f"work_plan_quarantined path={quarantine} reason={type(error).__name__}")
            raise WorkStateUnavailable("invalid Work plan was quarantined; inspect the saved file before rebuilding") from error

    def _write_unlocked(self, doc: dict[str, Any]) -> None:
        if self._sqlite_enabled():
            self._write_sqlite(doc)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        payload = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
        if len(payload) > MAX_WORK_PLAN_BYTES:
            raise WorkPlanError("work plan exceeds the size limit")
        io_lock = _path_io_lock(self.path)
        try:
            with temporary.open("wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            with io_lock:
                for attempt in range(_WINDOWS_IO_RETRY_ATTEMPTS):
                    try:
                        os.replace(temporary, self.path)
                        break
                    except PermissionError:
                        if attempt == _WINDOWS_IO_RETRY_ATTEMPTS - 1:
                            raise
                        time.sleep(_retry_delay_seconds(attempt))
        finally:
            temporary.unlink(missing_ok=True)


_STORES: dict[str, WorkPlanStore] = {}
_STORES_LOCK = threading.Lock()


def session_work_plan_store(state_dir: Path, session_id: str, *,
                            log: Callable[[str, str], Any] | None = None) -> WorkPlanStore:
    """One store per exact conversation, never the legacy workspace-wide plan.

    Clients qualify the conversation id with their runtime (claude:/codex:).
    A missing identity must fail closed rather than select a shared default.
    Hashing keeps caller-controlled identifiers out of filesystem paths.
    """

    if not isinstance(session_id, str) or not re.fullmatch(r"(?:claude|codex):[A-Za-z0-9_-]{1,200}", session_id):
        raise WorkPlanError("a runtime-qualified conversation session_id is required (claude:<id> or codex:<id>)")
    from .work_session_lineage import WorkSessionStore
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
    path = Path(state_dir) / "work-sessions" / digest / WORK_PLAN_FILE_NAME
    key = os.path.normcase(str(path.resolve()))
    with _STORES_LOCK:
        store = _STORES.get(key)
        if store is None:
            store = WorkSessionStore(Path(state_dir), session_id, store_factory=WorkPlanStore,
                                     notify=_notify_changes, log=log)
            _STORES[key] = store
        return store
