"""Durable one-shot recovery attempts for already-authorized Work forks."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import secrets
import threading
import time
from pathlib import Path

from .channel_message_repository import exclusive_file_lock
from .work_parallel_primitives import (
    WorkParallelConflict,
    WorkParallelError,
    WorkParallelStateUnavailable,
    integer,
    require,
    text,
    unique_object,
)

PRODUCER = "ciel-runtime/work_parallel_recovery"
SCHEMA = 1
FILE_NAME = "work-parallel-recovery-v1.json"
MAX_ATTEMPTS = 256
# The limit applies to the canonical compact encoding (_encode). The file read
# bound is wider so a record an older build wrote with json.dumps spacing is
# still read and rewritten compact; that spacing let Celly's 259,347-byte
# history reach 263,945 bytes on disk and every recovery read failed
# (2026-12-06).
MAX_BYTES = 256 * 1024
MAX_FILE_BYTES = 2 * MAX_BYTES
# A write that would pass MAX_BYTES first drops the oldest finished attempts.
HISTORY_TRIM_TARGET = MAX_BYTES * 3 // 4
STATES = ("prepared", "slot_acquired", "sending", "delivered", "rolled_back", "uncertain")
OPEN_STATES = frozenset(("prepared", "slot_acquired", "sending", "uncertain"))
_HASH64 = re.compile(r"[0-9a-f]{64}\Z")
_REQUEST_ID = re.compile(r"[!-~]{1,80}\Z")
_FIELDS = frozenset((
    "attempt_id", "request_id", "scope", "lease_id", "item_id", "agent_id",
    "native_name", "generation", "question_digest", "answer_digest",
    "answer_text", "attempt_receipt", "state", "ledger_before_version",
    "ledger_after_version", "rollback_receipt_digest", "operation_digest",
    "outcome", "created_at", "updated_at",
))
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _valid_request_id(value):
    return isinstance(value, str) and _REQUEST_ID.fullmatch(value) is not None


def _digest(value):
    return isinstance(value, str) and _HASH64.fullmatch(value) is not None


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 < value < 1e11


def _answer_digest(answer):
    return hashlib.sha256(answer.encode("utf-8")).hexdigest()


def recovery_path(ledger_path):
    return Path(ledger_path).with_name(FILE_NAME)


def _process_lock(path):
    key = str(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def _empty():
    return {"producer": PRODUCER, "schema": SCHEMA, "version": 0, "attempts": {}}


def _encode(state):
    return json.dumps(state, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def _trim_finished(state, keep=()):
    """Drop the oldest delivered/rolled-back attempts until the record fits.

    Open attempts and the rows this write touched are never dropped, so a
    trim cannot lose an in-flight answer.
    """
    attempts = state["attempts"]
    size = len(_encode(state))
    if size <= MAX_BYTES:
        return 0
    finished = sorted((row for key, row in attempts.items()
                       if row["state"] not in OPEN_STATES and key not in keep),
                      key=lambda row: (row["updated_at"], row["attempt_id"]))
    dropped = 0
    for row in finished:
        if size <= HISTORY_TRIM_TARGET:
            break
        del attempts[row["attempt_id"]]
        dropped += 1
        size = len(_encode(state))
    return dropped


def _validate(state):
    require(type(state) is dict and set(state) == {"producer", "schema", "version", "attempts"},
            "Work recovery state fields")
    require(state["producer"] == PRODUCER and state["schema"] == SCHEMA and integer(state["version"]),
            "Work recovery schema/version")
    require(type(state["attempts"]) is dict and len(state["attempts"]) <= MAX_ATTEMPTS,
            "Work recovery attempt bound")
    nested_ids = set()
    open_leases = {}
    request_ids = set()
    for attempt_id, row in state["attempts"].items():
        require(type(row) is dict and set(row) == _FIELDS, "Work recovery attempt fields")
        require(row["attempt_id"] == attempt_id and _digest(attempt_id),
                "Work recovery attempt identity")
        nested_ids.add(attempt_id)
        require(_valid_request_id(row["request_id"]), "Work recovery request id")
        request_identity = (row["scope"], row["request_id"])
        require(request_identity not in request_ids, "duplicate Work recovery request")
        request_ids.add(request_identity)
        for field in ("scope", "lease_id", "item_id", "agent_id", "native_name"):
            require(text(row[field], 200), "Work recovery " + field)
        require(integer(row["generation"], 1) and _digest(row["question_digest"]),
                "Work recovery generation/question")
        require(row["answer_digest"] is None or _digest(row["answer_digest"]),
                "Work recovery answer digest")
        answer = row["answer_text"]
        require(answer is None or (isinstance(answer, str) and answer.strip() and len(answer) <= 2000
                                   and "\0" not in answer), "Work recovery answer text")
        require((answer is None) == (row["answer_digest"] is None)
                and (answer is None or _answer_digest(answer) == row["answer_digest"]),
                "Work recovery answer digest")
        require(_digest(row["attempt_receipt"]), "Work recovery attempt receipt")
        require(integer(row["ledger_before_version"])
                and (row["ledger_after_version"] is None or integer(row["ledger_after_version"])),
                "Work recovery ledger versions")
        require(row["state"] in STATES and _time(row["created_at"]) and _time(row["updated_at"])
                and row["updated_at"] >= row["created_at"], "Work recovery state/times")
        if row["state"] == "prepared":
            require(row["ledger_after_version"] is None and row["outcome"] is None
                    and row["rollback_receipt_digest"] is None and row["operation_digest"] is None,
                    "prepared Work recovery attempt")
        elif row["state"] in ("slot_acquired", "sending", "uncertain"):
            require(row["ledger_after_version"] is not None and row["outcome"] is None
                    and row["rollback_receipt_digest"] is None and row["operation_digest"] is None,
                    "open Work recovery attempt")
        elif row["state"] == "delivered":
            require(row["ledger_after_version"] is not None and row["outcome"] == "delivered"
                    and row["rollback_receipt_digest"] is None and row["operation_digest"] is None,
                    "delivered Work recovery attempt")
        else:
            require(row["outcome"] == "rolled_back"
                    and _digest(row["rollback_receipt_digest"]) and _digest(row["operation_digest"]),
                    "rolled back Work recovery attempt")
        if row["state"] in OPEN_STATES:
            key = (row["scope"], row["lease_id"])
            require(key not in open_leases, "multiple open Work recovery attempts")
            open_leases[key] = attempt_id
    require(len(nested_ids) == len(state["attempts"]), "Work recovery attempt identity")


class WorkParallelRecoveryStore:
    """Strict-CAS lease-keyed journal, independent of the legacy ledger schema."""

    def __init__(self, ledger_path):
        self.path = recovery_path(ledger_path)
        self._lock = _process_lock(str(self.path.resolve()))

    @classmethod
    def beside(cls, ledger_path):
        return cls(ledger_path)

    def _read_unlocked(self):
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return _empty()
        if len(raw) > MAX_FILE_BYTES:
            raise WorkParallelStateUnavailable("Work recovery state exceeds its limit; left unchanged")
        try:
            state = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            _validate(state)
        except (UnicodeDecodeError, ValueError, TypeError, KeyError, OverflowError,
                RecursionError, WorkParallelError) as error:
            raise WorkParallelStateUnavailable(
                "Work recovery state is unreadable; left unchanged") from error
        if len(_encode(state)) > MAX_FILE_BYTES:
            raise WorkParallelStateUnavailable("Work recovery state exceeds its limit; left unchanged")
        return state

    def _save(self, state):
        _validate(state)
        from .durable_json_file import write_bytes
        raw = _encode(state)
        require(len(raw) <= MAX_BYTES, "Work recovery state exceeds its limit")
        write_bytes(self.path, raw)

    def _sqlite_enabled(self):
        from .work_sqlite_store import is_sqlite_authoritative
        return is_sqlite_authoritative(self.path.with_name("work-parallel.db"), "recovery")

    def migrate_storage(self, *, writers_quiesced=False):
        from .work_sqlite_store import migrate_json_document
        db_path = self.path.with_name("work-parallel.db")
        result = migrate_json_document(db_path, "recovery", "", self.path, self._read_unlocked, writers_quiesced=writers_quiesced, authority_key="recovery")
        return result

    def read_snapshot(self):
        if self._sqlite_enabled():
            from .work_sqlite_store import read_document
            state = read_document(self.path.with_name("work-parallel.db"), "recovery", "")
            state = _empty() if state is None else state
            _validate(state)
            return state
        return self._read_unlocked()

    def read(self):
        if self._sqlite_enabled():
            return self.read_snapshot()
        with self._lock, exclusive_file_lock(self.path):
            return self._read_unlocked()

    @staticmethod
    def _bounded(fn):
        """Apply fn, then trim finished history the write did not touch."""
        def apply(state):
            before = copy.deepcopy(state["attempts"])
            result = fn(state)
            touched = {key for key, row in state["attempts"].items() if before.get(key) != row}
            _trim_finished(state, keep=touched)
            return result
        return apply

    def _change_locked(self, fn, expected_version):
        require(integer(expected_version), "expected Work recovery version required")
        if self._sqlite_enabled():
            from .work_sqlite_store import change_document
            state, result = change_document(
                self.path.with_name("work-parallel.db"), "recovery", "", self._bounded(fn),
                default_factory=_empty, expected_version=expected_version,
                validate=_validate, conflict_message="Work recovery state changed; reread",
            )
            return copy.deepcopy(state), copy.deepcopy(result)
        before = self._read_unlocked()
        if before["version"] != expected_version:
            raise WorkParallelConflict("Work recovery state changed; reread")
        state = copy.deepcopy(before)
        result = self._bounded(fn)(state)
        if state != before:
            state["version"] += 1
            self._save(state)
        return copy.deepcopy(state), copy.deepcopy(result)

    def _change(self, fn, expected_version):
        with self._lock, exclusive_file_lock(self.path):
            return self._change_locked(fn, expected_version)

    def open_for_lease(self, scope, lease_id):
        require(text(scope, 200) and text(lease_id, 200), "Work recovery lookup")
        state = self.read_snapshot()
        rows = [copy.deepcopy(row) for row in state["attempts"].values()
                if row["scope"] == scope and row["lease_id"] == lease_id and row["state"] in OPEN_STATES]
        require(len(rows) <= 1, "multiple open Work recovery attempts")
        return rows[0] if rows else None

    def prepare(self, facts, *, attempt_id, request_id, answer, attempt_receipt,
                ledger_before_version, expected_version, now=None):
        stamp = time.time() if now is None else now
        require(_time(stamp), "Work recovery clock")
        require(_digest(attempt_id) and _valid_request_id(request_id),
                "Work recovery attempt/request")
        require(_digest(attempt_receipt) and integer(ledger_before_version),
                "Work recovery receipt/ledger version")
        require(type(facts) is dict, "Work recovery facts")
        for field in ("scope", "lease_id", "item_id", "agent_id", "native_name"):
            require(text(facts.get(field), 200), "Work recovery " + field)
        require(integer(facts.get("generation"), 1)
                and _digest(facts.get("question_digest")),
                "Work recovery generation/question")
        require(answer is None or (isinstance(answer, str) and answer.strip()
                                   and len(answer) <= 2000 and "\0" not in answer),
                "Work recovery answer text")

        def apply(state):
            existing = next((row for row in state["attempts"].values()
                             if row["scope"] == facts["scope"] and row["request_id"] == request_id), None)
            row = {
                "attempt_id": attempt_id, "request_id": request_id,
                "scope": facts["scope"], "lease_id": facts["lease_id"],
                "item_id": facts["item_id"], "agent_id": facts["agent_id"],
                "native_name": facts["native_name"], "generation": facts["generation"],
                "question_digest": facts["question_digest"],
                "answer_digest": None if answer is None else _answer_digest(answer),
                "answer_text": answer,
                "attempt_receipt": attempt_receipt, "state": "prepared",
                "ledger_before_version": ledger_before_version,
                "ledger_after_version": None,
                "rollback_receipt_digest": None, "operation_digest": None,
                "outcome": None, "created_at": stamp, "updated_at": stamp,
            }
            if existing is not None:
                same = {field: existing[field] for field in _FIELDS}
                for field in ("attempt_id", "created_at", "updated_at",
                              "state", "ledger_after_version", "rollback_receipt_digest",
                              "operation_digest", "outcome"):
                    same.pop(field, None)
                candidate = {field: row[field] for field in same}
                require(same == candidate, "Work recovery request changed")
                return existing
            open_rows = [item for item in state["attempts"].values()
                         if item["scope"] == facts["scope"] and item["lease_id"] == facts["lease_id"]
                         and item["state"] in OPEN_STATES]
            if open_rows:
                require(len(open_rows) == 1 and open_rows[0]["question_digest"] == facts["question_digest"],
                        "Work recovery already in progress")
                return open_rows[0]
            if len(state["attempts"]) >= MAX_ATTEMPTS:
                terminal = sorted((item for item in state["attempts"].values()
                                   if item["state"] not in OPEN_STATES),
                                  key=lambda item: (item["created_at"], item["attempt_id"]))
                require(terminal, "Work recovery history bound")
                del state["attempts"][terminal[0]["attempt_id"]]
            state["attempts"][attempt_id] = row
            return row

        return self._change(apply, expected_version)

    def mark_slot_acquired(self, attempt_id, ledger_after_version, *, expected_version, now=None):
        stamp = time.time() if now is None else now
        require(_digest(attempt_id) and integer(ledger_after_version) and _time(stamp),
                "Work recovery slot transition")

        def apply(state):
            row = state["attempts"].get(attempt_id)
            require(row is not None, "unknown Work recovery attempt")
            if row["state"] == "slot_acquired":
                require(row["ledger_after_version"] == ledger_after_version,
                        "Work recovery slot replay changed")
                return row
            require(row["state"] == "prepared", "Work recovery slot transition")
            require(ledger_after_version > row["ledger_before_version"], "Work recovery slot ledger version")
            row.update(state="slot_acquired", ledger_after_version=ledger_after_version,
                       updated_at=max(stamp, row["created_at"]))
            return row

        return self._change(apply, expected_version)

    def cancel_prepared(self, attempt_id, *, expected_version):
        """Retire a pre-slot attempt after the host proved no slot was acquired."""
        def apply(state):
            row = state["attempts"].get(attempt_id)
            require(row is not None and row["state"] == "prepared", "Work recovery already advanced")
            row.update(state="rolled_back", outcome="rolled_back",
                       rollback_receipt_digest=hashlib.sha256((attempt_id + ":no-slot").encode()).hexdigest(),
                       operation_digest=hashlib.sha256((attempt_id + ":cancel").encode()).hexdigest(),
                       updated_at=max(time.time(), row["updated_at"]))
            return row
        return self._change(apply, expected_version)

    def consume(self, attempt_id, *, expected_version):
        """Claim the native-send boundary once; a replay never authorizes a send."""
        def apply(state):
            row = state["attempts"].get(attempt_id)
            require(row is not None and row["state"] == "slot_acquired",
                    "Work recovery send already claimed or unavailable")
            row.update(state="sending", updated_at=max(time.time(), row["updated_at"]))
            return row
        return self._change(apply, expected_version)

    def status(self, scope):
        """Host status rows (answer text and receipts withheld)."""
        require(text(scope, 200), "Work recovery lookup")
        state = self.read_snapshot()
        rows = []
        for row in state["attempts"].values():
            if row["scope"] != scope:
                continue
            rows.append({key: copy.deepcopy(row[key]) for key in (
                "attempt_id", "request_id", "lease_id", "item_id", "agent_id",
                "native_name", "generation", "question_digest", "answer_digest",
                "state", "ledger_before_version", "ledger_after_version", "outcome",
                "created_at", "updated_at")})
        rows.sort(key=lambda row: (row["updated_at"], row["attempt_id"]), reverse=True)
        return {"version": state["version"],
                "open_attempts": [row for row in rows if row["state"] in OPEN_STATES][:8],
                "attempts": rows[:32]}

    def ping(self, scope):
        """Host/projection no-write read: validates the durable file."""
        require(text(scope, 200), "Work recovery lookup")
        state = self.read_snapshot()
        return {"recovery_state": "ok" if state else "empty", "version": state["version"]}

    def complete(self, attempt_id, *, outcome, ledger_after_version=None,
                 rollback_receipt_digest=None, operation_digest=None,
                 expected_version, attempt_receipt=None, now=None):
        stamp = time.time() if now is None else now
        require(_digest(attempt_id) and outcome in ("sent", "failed", "uncertain") and _time(stamp),
                "Work recovery completion")

        def apply(state):
            row = state["attempts"].get(attempt_id)
            require(row is not None, "unknown Work recovery attempt")
            require(attempt_receipt is None or row["attempt_receipt"] == attempt_receipt,
                    "Work recovery attempt receipt changed")
            target = {"sent": "delivered", "failed": "rolled_back",
                      "uncertain": "uncertain"}[outcome]
            final = {"sent": "delivered", "failed": "rolled_back",
                     "uncertain": None}[outcome]
            required_rollback = rollback_receipt_digest if outcome == "failed" else None
            required_operation = operation_digest if outcome == "failed" else None
            if outcome == "failed":
                require(_digest(required_rollback) and _digest(required_operation),
                        "Work recovery rollback proof")
            else:
                require(rollback_receipt_digest is None and operation_digest is None,
                        "Work recovery unexpected rollback proof")
            if row["state"] == target:
                if ledger_after_version is not None:
                    require(row["ledger_after_version"] == ledger_after_version,
                            "Work recovery completion replay changed")
                require(row["outcome"] == final
                        and row["rollback_receipt_digest"] == required_rollback
                        and row["operation_digest"] == required_operation,
                        "Work recovery completion replay changed")
                return row
            require(row["state"] in ("prepared", "slot_acquired", "sending", "uncertain"),
                    "Work recovery is no longer completable")
            if row["state"] == "prepared":
                require(ledger_after_version is not None and ledger_after_version == row["ledger_before_version"] + 1,
                        "Work recovery slot ledger version")
                if outcome == "sent":
                    require(row["ledger_before_version"] + 1 == ledger_after_version,
                            "Work recovery completion slot")
                row["ledger_after_version"] = ledger_after_version
            elif ledger_after_version is not None:
                require(row["ledger_after_version"] == ledger_after_version,
                        "Work recovery slot ledger version")
            row.update(state=target, outcome=final,
                       rollback_receipt_digest=required_rollback,
                       operation_digest=required_operation,
                       updated_at=max(stamp, row["created_at"]))
            return row

        return self._change(apply, expected_version)


def new_attempt_credentials():
    """One private receipt for a future durable recovery attempt."""
    attempt_id = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
    attempt_receipt = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
    return attempt_id, attempt_receipt
