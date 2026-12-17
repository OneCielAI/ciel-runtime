"""Host-owned coordination state for native Work forks.

The sidecar is intentionally independent of ``work-parallel.json`` and has its
own CAS version. It stores assignment manifests and bounded outcome records,
never prompts, transcripts, reasoning, tool input/output, tokens or worker
capabilities.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path

from .channel_message_repository import exclusive_file_lock
from .work_parallel import (MISSING_FILE, TERMINAL_STATES, UNFINISHED_LEASE_REFERENCES, UNFINISHED_REVIEW_ITEMS,
                            WorkParallelConflict, WorkParallelError, WorkParallelStateUnavailable, digest, integer,
                            item_key, number, read_raw_json, require, sidecar_lease_refs, text, unique_object)

MAX_BYTES = 12 * 1024 * 1024
MAX_ROOTS = 2_000
MAX_RUNS = 12_000
MAX_RECEIPTS = 32_000
MAX_DETAILS = 16_000
MAX_ARCHIVE = 1_000
MAX_DIAGNOSTICS = 200
MAX_ARRAY = 100
MAX_TEXT = 2_000
MAX_EXIT_ATTEMPTS = 100
ARCHIVE_SECONDS = 30 * 24 * 60 * 60
# A write that would pass MAX_BYTES first evicts the oldest finished history
# (archive rows and the receipts of runs no longer live) down to this target.
HISTORY_TRIM_TARGET = MAX_BYTES * 3 // 4
# History this young may still be read by a finalization in progress.
HISTORY_PROTECT_SECONDS = 24 * 60 * 60
RECEIPT_KINDS = ("completion", "handoff", "question", "review", "host_salvage", "main_takeover")
NATIVE_STATUSES = ("pending", "running", "waiting", "idle", "completed", "failed", "killed", "missing")
RUN_STATES = ("reserved", "bound", "active", "waiting", "terminal", "handed_off", "superseded")
RECOVERY_STATES = ("none", "pending", "resuming", "rebound", "replacement", "failed", "salvaged")
DIAGNOSTIC_CODES = ("capacity", "launch_rate", "disabled", "paused", "no_candidate", "stale_approval",
                    "duplicate_assignment", "native_uncertain", "recovery_failed", "archive_failed",
                    "workspace_mismatch", "review_pending")
ARCHIVE_OUTCOME_FIELDS = frozenset(("state", "outcome", "receipt_digest", "artifact_digest",
                                    "proof_digest", "item_status", "published"))
RUN_FIELDS = frozenset(("scope", "lease_id", "item_id", "root_id", "priority", "role", "generation",
                        "approval_generation", "fingerprint", "agent_id", "agent_name", "state", "workspace",
                        "reserved_at", "bound_at", "state_changed_at", "native_status", "native_seen_at",
                        "exit", "exit_attempts", "recovery", "replaced_by", "assigned_todos"))


def empty_state():
    return {"schema": 1, "version": 0, "root_generations": {}, "runs": {}, "receipts": {},
            "details": {}, "scheduler": {"cursors": {}, "diagnostics": []}, "archive": [],
            "archive_dropped": 0}


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _sha(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _optional_text(value, limit=200):
    return value is None or text(value, limit)


def _optional_time(value):
    return value is None or number(value, 1e15)


def _root_key(scope, root_id):
    require(text(scope, 200) and text(root_id, 200), "root identity")
    return scope + "\0" + root_id


def _bounded_strings(value, name, *, limit=MAX_ARRAY, chars=MAX_TEXT):
    require(type(value) is list and len(value) <= limit and all(text(item, chars) for item in value), name)


def normalize_worker_handoff(detail):
    """Accept prose reports without claiming unobserved Git or completion facts."""
    body = copy.deepcopy(detail)
    for field in ("done", "remaining", "blockers"):
        value = body.get(field)
        if value is None:
            body[field] = []
        elif isinstance(value, str):
            body[field] = [value] if value else []
    workspace = body.get("workspace")
    if isinstance(workspace, str):
        # A supplied path is useful evidence, not a verified clean Git snapshot.
        # Keep it verbatim as a note instead of manufacturing branch/head/dirty.
        if workspace and isinstance(body.get("blockers"), list):
            body["blockers"].append(workspace)
        body["workspace"] = None
    else:
        body.setdefault("workspace", None)
    return body


def _workspace(value, *, optional=False):
    if optional and value is None:
        return
    if type(value) is not dict:
        raise WorkParallelError(
            "workspace fields: workspace must be an object with exactly "
            "branch, changed_files, diff_stat, dirty, head, path (got " + type(value).__name__ + ")")
    _require_fields(value, "workspace", ("path", "branch", "head", "dirty", "changed_files", "diff_stat"),
                    subject="workspace")
    _require_text(value["path"], "workspace identity", "path")
    _require_text(value["branch"], "workspace identity", "branch", limit=500)
    _require_text(value["head"], "workspace identity", "head", limit=200)
    require(type(value["dirty"]) is bool, "workspace state: dirty must be a boolean")
    _require_text(value["diff_stat"], "workspace state", "diff_stat")
    _bounded_strings(value["changed_files"], "workspace changed files", chars=MAX_TEXT)


def _manifest_workspace(value):
    if value is None:
        return
    require(type(value) is dict and set(value) == {"path", "branch", "head"}, "manifest workspace fields")
    require(text(value["path"], MAX_TEXT) and text(value["branch"], 500) and text(value["head"], 200),
            "manifest workspace")


def _require_fields(body, label, required, optional=(), *, subject="detail"):
    """Refuse an object whose keys differ, naming what it needs and what it got.

    A bare "question fields" / "workspace fields" left a fork unable to correct
    its report (Andy 2026-11-21/22); nothing is written before this check.
    """
    keys = set(body)
    if set(required) <= keys <= set(required) | set(optional):
        return
    needed = ", ".join(sorted(required))
    extra = (" (optional: " + ", ".join(sorted(optional)) + ")") if optional else ""
    got = ", ".join(sorted(str(key)[:64] for key in keys)[:20]) or "none"
    raise WorkParallelError(f"{label} fields: {subject} needs exactly {needed}{extra}; got {got}")


def _require_text(value, label, field, limit=MAX_TEXT):
    """Refuse non-string, empty, NUL or over-limit text, naming the field and limit."""
    if text(value, limit):
        return
    if not isinstance(value, str):
        raise WorkParallelError(f"{label} {field}: non-empty string up to {limit} chars required")
    if not value:
        raise WorkParallelError(f"{label} {field}: empty string (1..{limit} chars required)")
    if chr(0) in value:
        raise WorkParallelError(f"{label} {field}: NUL byte not allowed")
    raise WorkParallelError(f"{label} {field}: {len(value)} chars exceeds max {limit}; shorten or put full details in a file")


def _validate_detail(kind, body):
    require(type(body) is dict, "receipt body")
    if kind == "completion":
        _require_fields(body, "completion", ("summary", "coverage", "verification"), ("workspace",))
        _require_text(body["summary"], "completion text", "summary")
        _require_text(body["verification"], "completion text", "verification")
        coverage = body["coverage"]
        require(type(coverage) is list and len(coverage) <= MAX_ARRAY, "completion coverage")
        for row in coverage:
            if type(row) is not dict:
                raise WorkParallelError("completion coverage fields: each row must be an object with item_id, verified (optional: evidence_digest)")
            _require_fields(row, "completion coverage", ("item_id", "verified"), ("evidence_digest",), subject="coverage row")
            require(text(row["item_id"], 200) and type(row["verified"]) is bool, "completion coverage values")
            require("evidence_digest" not in row or digest(row["evidence_digest"]), "coverage evidence digest")
        if "workspace" in body:
            _workspace(body["workspace"], optional=True)
    elif kind in ("handoff", "host_salvage", "main_takeover"):
        _require_fields(body, "handoff", ("done", "remaining", "blockers", "workspace", "next_step"))
        for field in ("done", "remaining", "blockers"):
            _bounded_strings(body[field], "handoff " + field)
        # Both a worker handoff and a host salvage can come from an assignment
        # without a Git worktree. The report boundary checks the lease binding.
        _workspace(body["workspace"], optional=True)
        _require_text(body["next_step"], "handoff", "next_step")
    elif kind == "question":
        _require_fields(
            body, "question", ("question", "blocking_todos", "decision_needed"),
            ("waiting_on", "release_hint"))
        _require_text(body["question"], "question text", "question")
        _require_text(body["decision_needed"], "question text", "decision_needed")
        _bounded_strings(body["blocking_todos"], "question blocking todos", chars=200)
        if ("waiting_on" in body) != ("release_hint" in body):
            raise WorkParallelError(
                "question_wait requires waiting_on and a structured release_hint before parking")
        if "waiting_on" in body:
            waiting_on = body["waiting_on"]
            if not isinstance(waiting_on, str):
                raise WorkParallelError(
                    "question_wait waiting_on: non-empty string up to 120 chars required")
            _require_text(waiting_on, "question_wait", "waiting_on", 120)
            if waiting_on != " ".join(waiting_on.split()):
                raise WorkParallelError(
                    "question_wait waiting_on must be one normalized, non-empty line")
            hint = body["release_hint"]
            hint_shape = ("question release_hint needs condition and lookup "
                          "(1..600 chars each; optional prompt 1..400)")
            if type(hint) is not dict or not {"condition", "lookup"} <= set(hint) <= {
                    "condition", "lookup", "prompt", "check"}:
                raise WorkParallelError(hint_shape)
            for field, limit in (("condition", 600), ("lookup", 600), ("prompt", 400)):
                if field not in hint:
                    continue
                if (not isinstance(hint[field], str) or not hint[field].strip()
                        or hint[field] != " ".join(hint[field].split())):
                    raise WorkParallelError(hint_shape)
                _require_text(hint[field], "question release_hint", field, limit)
            if "check" in hint:
                from .work_wait_check_contract import CheckError, normalize_check
                try:
                    normalize_check(hint['check'])
                except CheckError as error:
                    raise WorkParallelError(str(error)) from None
    elif kind == "review":
        _require_fields(body, "review", ("receipt_id", "pass", "coverage", "findings", "verification"))
        require(text(body["receipt_id"], 200) and type(body["pass"]) is bool, "review values")
        _require_text(body["verification"], "review values", "verification")
        _bounded_strings(body["coverage"], "review coverage")
        _bounded_strings(body["findings"], "review findings")
    else:
        raise WorkParallelError("receipt kind")
    require(len(_canonical(body)) <= 131_072, "receipt body byte limit")


def _validate_archive_summary(summary):
    require(type(summary) is dict and set(summary) <= ARCHIVE_OUTCOME_FIELDS, "archive summary fields")
    for key, value in summary.items():
        if key in ("receipt_digest", "artifact_digest", "proof_digest"):
            require(value is None or digest(value), "archive digest")
        elif key == "published":
            require(type(value) is bool, "archive published")
        else:
            require(text(value, 500), "archive outcome")


def _validate_root(key, row):
    require(type(row) is dict and set(row) == {"scope", "root_id", "phase", "scope_digest",
            "approval_generation", "updated_at"}, "root generation fields")
    require(key == _root_key(row["scope"], row["root_id"]), "root generation identity")
    require(row["phase"] in ("planning", "executing") and digest(row["scope_digest"]), "root approval")
    require(integer(row["approval_generation"]) and number(row["updated_at"], 1e15), "root generation")


def _validate_run(lease_id, row):
    require(type(row) is dict and set(row) == RUN_FIELDS, "run fields")
    require(row["lease_id"] == lease_id and all(text(row[key], 200) for key in ("scope", "lease_id", "item_id", "root_id")),
            "run identity")
    require(row["priority"] in ("P1", "P2", "P3", "P4", "P5") and row["role"] in ("worker", "reviewer", "resume"),
            "run priority/role")
    require(integer(row["generation"], 1) and integer(row["approval_generation"], 1)
            and digest(row["fingerprint"]), "run generation/fingerprint")
    require(_optional_text(row["agent_id"]) and _optional_text(row["agent_name"]), "run agent")
    require(row["state"] in RUN_STATES and (row["native_status"] is None or row["native_status"] in NATIVE_STATUSES),
            "run state")
    _manifest_workspace(row["workspace"])
    _bounded_strings(row["assigned_todos"], "assigned todos", chars=200)
    require(number(row["reserved_at"], 1e15) and _optional_time(row["bound_at"])
            and number(row["state_changed_at"], 1e15) and _optional_time(row["native_seen_at"]), "run times")
    exit_row = row["exit"]
    require(exit_row is None or (type(exit_row) is dict and set(exit_row) == {"kind", "digest"}
            and exit_row["kind"] in RECEIPT_KINDS and digest(exit_row["digest"])), "run exit")
    require(integer(row["exit_attempts"], 0, MAX_EXIT_ATTEMPTS), "exit attempts")
    recovery = row["recovery"]
    require(type(recovery) is dict and set(recovery) == {"state", "attempts", "error_code"}
            and recovery["state"] in RECOVERY_STATES and integer(recovery["attempts"], 0, MAX_EXIT_ATTEMPTS)
            and _optional_text(recovery["error_code"], 80), "run recovery")
    require(_optional_text(row["replaced_by"]), "run replacement")


def validate(state):
    require(type(state) is dict and set(state) == {"schema", "version", "root_generations", "runs", "receipts",
            "details", "scheduler", "archive", "archive_dropped"}, "coordination fields")
    require(state["schema"] == 1 and integer(state["version"]), "coordination schema/version")
    require(type(state["root_generations"]) is dict and len(state["root_generations"]) <= MAX_ROOTS, "root bound")
    for key, row in state["root_generations"].items():
        _validate_root(key, row)
    require(type(state["runs"]) is dict and len(state["runs"]) <= MAX_RUNS, "run bound")
    for key, row in state["runs"].items():
        _validate_run(key, row)
    require(type(state["details"]) is dict and len(state["details"]) <= MAX_DETAILS, "detail bound")
    for key, row in state["details"].items():
        require(digest(key) and type(row) is dict and set(row) == {"kind", "body"} and row["kind"] in RECEIPT_KINDS,
                "detail record")
        _validate_detail(row["kind"], row["body"])
        require(_sha(row["body"]) == key, "detail digest mismatch")
    require(type(state["receipts"]) is dict and len(state["receipts"]) <= MAX_RECEIPTS, "receipt bound")
    for key, row in state["receipts"].items():
        require(digest(key) and type(row) is dict and set(row) == {"digest", "lease_id", "kind", "created_at"}
                and row["digest"] == key and text(row["lease_id"], 200) and row["kind"] in RECEIPT_KINDS
                and number(row["created_at"], 1e15) and key in state["details"], "receipt record")
    scheduler = state["scheduler"]
    require(type(scheduler) is dict and set(scheduler) == {"cursors", "diagnostics"}, "scheduler fields")
    require(type(scheduler["cursors"]) is dict and len(scheduler["cursors"]) <= MAX_ROOTS, "cursor bound")
    for scope, cursor in scheduler["cursors"].items():
        require(text(scope, 200) and (cursor is None or text(cursor, 200)), "scheduler cursor")
    require(type(scheduler["diagnostics"]) is list and len(scheduler["diagnostics"]) <= MAX_DIAGNOSTICS, "diagnostic bound")
    for row in scheduler["diagnostics"]:
        require(type(row) is dict and set(row) == {"scope", "priority", "code", "count", "at"}
                and text(row["scope"], 200) and row["priority"] in ("P1", "P2", "P3", "P4", "P5")
                and row["code"] in DIAGNOSTIC_CODES and integer(row["count"], 1)
                and number(row["at"], 1e15), "diagnostic record")
    require(type(state["archive"]) is list and len(state["archive"]) <= MAX_ARCHIVE, "archive bound")
    for row in state["archive"]:
        require(type(row) is dict and set(row) == {"run", "summary", "archived_at"}, "archive fields")
        _validate_run(row["run"]["lease_id"], row["run"])
        _validate_archive_summary(row["summary"])
        require(number(row["archived_at"], 1e15), "archive time")
    require(integer(state["archive_dropped"]), "archive dropped count")


def ended_lease_ids(coordination_path, *, cutoff):
    """Lease IDs whose run is finished history, or None when that cannot be known.

    A lease is ended when the sibling ledger (``work-parallel.json``) holds it
    in a terminal state without a slot, its recorded terminal observation (when
    the ledger has one: unreported/orphaned) is older than ``cutoff``, and no
    unfinished sidecar row (review, stranded result, P0 intent/send, recovery
    attempt, wait-boost record) still names it. Both files are read raw,
    without their locks: the coordination lock is held by the caller, and the
    ledger's own trim reads this file the same way. A terminal ledger state is
    final; a stranded no-report result that can still resume its lease is an
    unfinished stranded row and stays named. A run whose lease is missing from
    the ledger is not counted as ended. Fail closed: an unreadable or malformed
    ledger or sidecar returns None.

    Any lease of an item that still has an unfinished main review also stays:
    closing a decided rework can need the successor run of the same item as its
    last lineage evidence (work_parallel_mcp._closed_rework_already_archived).

    Evicting a run also ends the idempotent replay of its ``host_salvage``
    receipt (that call then reports the record missing); the mod only salvages
    running leases, and the run is evicted no earlier than 24 h after the end.
    The ledger is read before the sidecars: a stranded no-report intent is
    written before its lease turns terminal.
    """
    parent = Path(coordination_path).parent
    ledger_path = parent / "work-parallel.json"
    from .work_parallel_sqlite import SqliteStateBackend, sqlite_path_for

    if sqlite_path_for(ledger_path).exists():
        try:
            ledger = SqliteStateBackend(ledger_path).read()
        except (OSError, ValueError):
            return None
    else:
        ledger = read_raw_json(ledger_path)
    if ledger is MISSING_FILE:
        return set()
    leases = ledger.get("leases") if type(ledger) is dict else None
    if type(leases) is not dict or not all(type(row) is dict for row in leases.values()):
        return None
    named = sidecar_lease_refs(parent, UNFINISHED_LEASE_REFERENCES)
    items = sidecar_lease_refs(parent, UNFINISHED_REVIEW_ITEMS)
    if named is None or items is None:
        return None
    ended = set()
    for key, row in leases.items():
        if (row.get("state") not in TERMINAL_STATES or row.get("slot") is not False or key in named
                or item_key(row.get("scope"), row.get("item_id")) in items):
            continue
        terminal = row.get("terminal")
        if terminal is not None and not isinstance(terminal, dict):
            return None
        terminal = terminal or {}
        if terminal.get("reason") == "main_takeover":
            continue
        observed = terminal.get("observed_at")
        if observed is not None and not (type(observed) in (int, float) and observed < cutoff):
            continue
        ended.add(key)
    return ended


def _last_activity(row, receipts):
    stamps = [row[key] for key in ("reserved_at", "bound_at", "state_changed_at", "native_seen_at")
              if row[key] is not None]
    return max(stamps + [receipt["created_at"] for receipt in receipts])


def _trim_history(state, size, *, now, ended=None, touched=frozenset(), target=None,
                  retention_seconds=None):
    """Evict the oldest finished history until the canonical size reaches HISTORY_TRIM_TARGET.

    Celly 2026-11-22: nothing ever removed archive rows below MAX_ARCHIVE or the
    receipts of runs that had left `runs`, so the file reached 2,097,109 of
    2,097,152 bytes and every reserve and fork report failed with "coordination
    byte limit". History is archive rows and receipt/detail pairs whose run is
    no longer live; live runs, their receipts and history younger than
    HISTORY_PROTECT_SECONDS stay. Evicted archive rows count in archive_dropped,
    the same as the existing count and age bounds. `size` is the caller's
    measured size; the caller measures again after this.

    Celly 2026-12-02: 2,097,073 bytes again, ~600 of 638 runs belonging to
    leases the ledger had already ended, which the rule above kept as live.
    When archive rows and orphaned receipts are not enough, ``ended()`` is
    asked (only then: it reads the ledger and sidecars, see ended_lease_ids;
    None evicts no run) and the runs of those leases go next, least recently
    active first, each with every receipt and detail it owns, when the run's
    last activity and all its receipts are older than HISTORY_PROTECT_SECONDS
    and this write did not create or change it (``touched``). Each evicted run
    counts in archive_dropped.
    """
    target = HISTORY_TRIM_TARGET if target is None else target
    live = set(state["runs"])
    cutoff = now - (HISTORY_PROTECT_SECONDS if retention_seconds is None else retention_seconds)
    queue = [(row["archived_at"], 0, index) for index, row in enumerate(state["archive"])
             if row["archived_at"] < cutoff]
    queue += [(row["created_at"], 1, key) for key, row in state["receipts"].items()
              if row["lease_id"] not in live and row["created_at"] < cutoff]
    queue.sort()
    archived = set()
    for _, kind, ref in queue:
        if size <= target:
            break
        if kind == 0:
            archived.add(ref)
            size -= len(_canonical(state["archive"][ref])) + 1
        else:
            size = _drop_receipt(state, ref, size)
    if archived:
        state["archive"] = [row for index, row in enumerate(state["archive"]) if index not in archived]
        state["archive_dropped"] += len(archived)
    if size <= target or ended is None:
        return
    ended = ended()
    if not ended:
        return
    owned = {}
    for key, row in state["receipts"].items():
        owned.setdefault(row["lease_id"], []).append(key)
    runs = []
    for lease_id, row in state["runs"].items():
        if lease_id not in ended or lease_id in touched:
            continue
        last = _last_activity(row, [state["receipts"][key] for key in owned.get(lease_id, ())])
        if last < cutoff:
            runs.append((last, lease_id))
    runs.sort()
    for _, lease_id in runs:
        if size <= target:
            break
        size -= len(_canonical(lease_id)) + len(_canonical(state["runs"].pop(lease_id))) + 2
        for key in owned.get(lease_id, ()):
            size = _drop_receipt(state, key, size)
        state["archive_dropped"] += 1


def _drop_receipt(state, key, size):
    for table in ("receipts", "details"):
        size -= len(_canonical(key)) + len(_canonical(state[table].pop(key))) + 2
    return size


class WorkCoordinationStore:
    """Separate, versioned CAS store; a read of a missing file creates nothing."""

    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self._lock = threading.RLock()

    def _read(self):
        try:
            with self.path.open("rb") as handle:
                raw = handle.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return empty_state()
        if len(raw) > MAX_BYTES:
            raise WorkParallelStateUnavailable("coordination byte limit")
        try:
            state = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            validate(state)
            return state
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as error:
            raise WorkParallelStateUnavailable("corrupt Work coordination state; writes blocked") from error

    def _sqlite_enabled(self):
        from .work_sqlite_store import is_sqlite_authoritative
        return is_sqlite_authoritative(self.path.with_name("work-parallel.db"), "coordination")

    def _read_sqlite(self):
        from .work_sqlite_store import load_keyed_store, list_records
        db_path = self.path.with_name("work-parallel.db")
        doc = load_keyed_store(db_path, "coordination", "", "runs")
        if doc is None:
            return empty_state()
        doc["receipts"] = {r["record_key"]: r["body"] for r in list_records(db_path, "coordination_receipts", "", limit=100_000)}
        doc["details"] = {r["record_key"]: r["body"] for r in list_records(db_path, "coordination_details", "", limit=100_000)}
        validate(doc)
        return doc

    @staticmethod
    def _run_meta(_key, row):
        return {
            "state": row.get("state") or "",
            "created_at": row.get("reserved_at"),
            "updated_at": row.get("state_changed_at") or row.get("reserved_at"),
            "terminal_at": row.get("state_changed_at") if row.get("state") in ("terminal", "handed_off", "superseded") else None,
        }

    def _save_sqlite(self, before, state, *, db=None):
        from contextlib import nullcontext
        from .work_sqlite_store import transaction, _encode
        db_path = self.path.with_name("work-parallel.db")
        now = time.time()
        meta = {k: v for k, v in state.items() if k not in ("runs", "receipts", "details")}
        with (transaction(db_path, write=True) if db is None else nullcontext(db)) as db:
            current = db.execute(
                "SELECT version FROM work_documents WHERE store_name='coordination' AND scope_key=''"
            ).fetchone()
            if current is not None and current[0] != before.get('version'):
                raise WorkParallelConflict('Work coordination changed; reread')
            db.execute(
                "INSERT INTO work_documents(store_name, scope_key, version, updated_at, body) "
                "VALUES('coordination', '', ?, ?, ?) "
                "ON CONFLICT(store_name, scope_key) DO UPDATE SET "
                "version=excluded.version, updated_at=excluded.updated_at, body=excluded.body",
                (int(state["version"]), now, _encode(meta)),
            )
            for store_name, field in (("coordination", "runs"),
                                      ("coordination_receipts", "receipts"),
                                      ("coordination_details", "details")):
                old_map = before.get(field) if isinstance(before.get(field), dict) else {}
                new_map = state.get(field) if isinstance(state.get(field), dict) else {}
                removed = set(old_map) - set(new_map)
                if removed:
                    db.executemany(
                        "DELETE FROM work_records WHERE store_name=? AND scope_key='' AND record_key=?",
                        ((store_name, k) for k in removed),
                    )
                upserts = []
                for k, val in new_map.items():
                    if k in old_map and old_map[k] == val:
                        continue
                    m = self._run_meta(k, val) if field == "runs" else {
                        "state": (val.get("kind") if isinstance(val, dict) else "") or "",
                        "created_at": (val.get("created_at") if isinstance(val, dict) else None),
                        "updated_at": (val.get("created_at") if isinstance(val, dict) else None),
                        "terminal_at": None,
                    }
                    upserts.append((
                        store_name, "", str(k), str(m.get("state") or ""), "", "",
                        float(m["created_at"]) if m.get("created_at") is not None else now,
                        float(m["updated_at"]) if m.get("updated_at") is not None else now,
                        float(m["terminal_at"]) if m.get("terminal_at") is not None else None,
                        _encode(val),
                    ))
                if upserts:
                    db.executemany(
                        "INSERT INTO work_records("
                        "store_name, scope_key, record_key, state, priority, source_kind, "
                        "created_at, updated_at, terminal_at, body) VALUES(?,?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(store_name, scope_key, record_key) DO UPDATE SET "
                        "state=excluded.state, priority=excluded.priority, source_kind=excluded.source_kind, "
                        "created_at=excluded.created_at, updated_at=excluded.updated_at, "
                        "terminal_at=excluded.terminal_at, body=excluded.body",
                        upserts,
                    )

    def migrate_storage(self, *, writers_quiesced=False):
        from .work_sqlite_store import (
            _set_authority, has_document, integrity_check, mark_sqlite_authoritative, transaction,
        )
        if not writers_quiesced:
            raise WorkParallelError("migration_blocked: legacy writer quiescence must be verified")
        db_path = self.path.with_name("work-parallel.db")
        with self._lock, exclusive_file_lock(self.path):
            if self._sqlite_enabled():
                return {"status": "already", "store_name": "coordination"}
            if not self.path.exists():
                mark_sqlite_authoritative(db_path, "coordination")
                return {"status": "already" if has_document(db_path, "coordination", "") else "absent",
                        "store_name": "coordination"}
            raw_bytes = self.path.read_bytes()
            data = self._read()
            if has_document(db_path, "coordination", ""):
                existing = self._read_sqlite()
                if existing != data:
                    raise WorkParallelConflict("migration_blocked: existing SQLite coordination differs from legacy source; both retained")
                status = "already"
            else:
                status = "migrated"
            with transaction(db_path, write=True) as db:
                if status == "migrated":
                    # Rows, audit and authority must roll back together if the
                    # source changes or cutover fails; JSON stays authoritative.
                    self._save_sqlite({"runs": {}, "receipts": {}, "details": {}}, data, db=db)
                db.execute(
                    "INSERT INTO work_import_audit(store_name, scope_key, source_name, sha256, record_count, status, imported_at) "
                    "VALUES('coordination', '', ?, ?, ?, ?, ?)",
                    (self.path.name, hashlib.sha256(raw_bytes).hexdigest(),
                     len(data.get("runs", {})), status, time.time()),
                )
                if self.path.read_bytes() != raw_bytes:
                    raise WorkParallelConflict("legacy coordination changed during migration; retry")
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise WorkParallelStateUnavailable("SQLite verification failed after importing coordination; legacy file retained")
                _set_authority(db, "coordination")
            if not integrity_check(db_path)["ok"]:
                raise WorkParallelStateUnavailable("SQLite verification failed after importing coordination; legacy file retained")
            return {"status": status, "store_name": "coordination", "records": len(data.get("runs", {}))}

    def read(self):
        if self._sqlite_enabled():
            return self._read_sqlite()
        from .work_parallel_primitives import PARALLEL_JSON_CACHE
        cached, stat_key = PARALLEL_JSON_CACHE.get(self.path)
        if cached is not None:
            return cached
        if stat_key is None:
            return empty_state()
        with self._lock, exclusive_file_lock(self.path):
            state = self._read()
            PARALLEL_JSON_CACHE.put(self.path, state)
            return state

    def _change(self, fn, expected_version):
        from .work_parallel_primitives import PARALLEL_JSON_CACHE
        require(integer(expected_version), "expected_version required")
        if self._sqlite_enabled():
            with self._lock:
                before = self._read_sqlite()
                if before["version"] != expected_version:
                    raise WorkParallelConflict("Work coordination changed; reread")
                state = copy.deepcopy(before)
                result = fn(state)
                if state != before:
                    state["version"] += 1
                    validate(state)
                    # The same history rule as the JSON store: SQLite removes the
                    # file ceiling, not the program's bounded-history contract.
                    raw = _canonical(state)
                    if len(raw) > MAX_BYTES:
                        now = time.time()
                        touched = {key for key, row in state["runs"].items() if before["runs"].get(key) != row}
                        _trim_history(state, len(raw), now=now, touched=touched,
                                      ended=lambda: ended_lease_ids(self.path, cutoff=now - HISTORY_PROTECT_SECONDS))
                        validate(state)
                    if state['archive_dropped'] > before['archive_dropped']:
                        from .work_sqlite_store import archive_record
                        archive_record(self.path.with_name("work-parallel.db"), "coordination_history", "",
                                       str(before["version"]), before, reason="coordination_trim")
                    self._save_sqlite(before, state)
                return copy.deepcopy(state), copy.deepcopy(result)
        with self._lock, exclusive_file_lock(self.path):
            before = self._read()
            if before["version"] != expected_version:
                raise WorkParallelConflict("Work coordination changed; reread")
            state = copy.deepcopy(before)
            result = fn(state)
            if state != before:
                state["version"] += 1
                validate(state)
                raw = _canonical(state)
                if len(raw) > MAX_BYTES:
                    now = time.time()
                    touched = {key for key, row in state["runs"].items() if before["runs"].get(key) != row}
                    _trim_history(state, len(raw), now=now, touched=touched,
                                  ended=lambda: ended_lease_ids(self.path, cutoff=now - HISTORY_PROTECT_SECONDS))
                    validate(state)
                    raw = _canonical(state)
                require(len(raw) <= MAX_BYTES, "coordination byte limit")
                if state['archive_dropped'] > before['archive_dropped']:
                    # Keep the last committed source before publishing a pruning write.
                    from .durable_json_file import save
                    snapshot = self.path.parent / 'work-coordination-history' / f"{before['version']}.json"
                    if not snapshot.exists():
                        save(snapshot, before)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
                try:
                    with tmp.open("xb") as handle:
                        handle.write(raw)
                        handle.flush()
                        os.fsync(handle.fileno())
                    for attempt in range(20):
                        try:
                            os.replace(tmp, self.path)
                            break
                        except PermissionError:
                            if attempt == 19:
                                raise
                            time.sleep(.002)
                finally:
                    tmp.unlink(missing_ok=True)
                PARALLEL_JSON_CACHE.put(self.path, state, committed=True)
            return copy.deepcopy(state), copy.deepcopy(result)

    def expire_history(self, *, now, expected_version):
        """Prune expired coordination records before pruning their ledger rows."""
        def apply(state):
            before = state['archive_dropped']
            _trim_history(state, len(_canonical(state)), now=now, target=0, retention_seconds=ARCHIVE_SECONDS,
                          ended=lambda: ended_lease_ids(self.path, cutoff=now - ARCHIVE_SECONDS))
            return state['archive_dropped'] - before
        return self._change(apply, expected_version)[1]

    def reconcile_roots(self, scope, roots, *, expected_version):
        require(text(scope, 200) and type(roots) is list and len(roots) <= MAX_ROOTS, "root reconciliation")
        clean = {}
        for root in roots:
            require(type(root) is dict and set(root) == {"root_id", "phase", "scope_digest"}, "root fields")
            require(text(root["root_id"], 200) and root["phase"] in ("planning", "executing")
                    and digest(root["scope_digest"]), "root values")
            require(root["root_id"] not in clean, "duplicate root")
            clean[root["root_id"]] = copy.deepcopy(root)
        stamp = time.time()
        def apply(state):
            result = {}
            for root_id, incoming in clean.items():
                key = _root_key(scope, root_id)
                old = state["root_generations"].get(key)
                generation = 0 if old is None else old["approval_generation"]
                entered = incoming["phase"] == "executing" and (old is None or old["phase"] != "executing")
                scope_changed = (incoming["phase"] == "executing" and old is not None
                                 and old["phase"] == "executing" and old["scope_digest"] != incoming["scope_digest"])
                if entered or scope_changed:
                    generation += 1
                row = {"scope": scope, **incoming, "approval_generation": generation, "updated_at": stamp}
                if old is not None and all(old[k] == row[k] for k in row if k != "updated_at"):
                    row["updated_at"] = old["updated_at"]
                state["root_generations"][key] = row
                result[root_id] = generation
            return result
        return self._change(apply, expected_version)

    def record_assignment(self, scope, lease_id, manifest, *, expected_version,
                          dispatch_without_approval=False, p0_intent=None):
        require(text(scope, 200) and text(lease_id, 200) and type(manifest) is dict, "assignment identity")
        fields = {"item_id", "root_id", "priority", "role", "generation", "approval_generation",
                  "assigned_todos", "fingerprint", "workspace", "created_at"}
        require(set(manifest) == fields, "assignment manifest fields")
        require(text(manifest["item_id"], 200) and text(manifest["root_id"], 200)
                and manifest["priority"] in ("P1", "P2", "P3", "P4", "P5")
                and manifest["role"] in ("worker", "reviewer", "resume"), "assignment manifest identity")
        require(integer(manifest["generation"], 1) and integer(manifest["approval_generation"], 1)
                and digest(manifest["fingerprint"]) and number(manifest["created_at"], 1e15), "assignment manifest values")
        _bounded_strings(manifest["assigned_todos"], "assigned todos", chars=200)
        _manifest_workspace(manifest["workspace"])
        require(type(dispatch_without_approval) is bool
                and (not dispatch_without_approval or type(p0_intent) is dict),
                "P0 assignment authorization")
        expected_run = {"scope": scope, "lease_id": lease_id,
                        **{key: copy.deepcopy(value) for key, value in manifest.items()
                           if key != "created_at"},
                        "agent_id": None, "agent_name": None, "state": "reserved",
                        "reserved_at": manifest["created_at"], "bound_at": None,
                        "state_changed_at": manifest["created_at"], "native_status": None,
                        "native_seen_at": None, "exit": None, "exit_attempts": 0,
                        "recovery": {"state": "none", "attempts": 0, "error_code": None},
                        "replaced_by": None}
        def apply(state):
            existing = state["runs"].get(lease_id)
            if existing is not None:
                require(existing == expected_run,
                        "assignment already exists with a different manifest")
                return existing
            root = state["root_generations"].get(_root_key(scope, manifest["root_id"]))
            if dispatch_without_approval:
                from .work_parallel_p0 import WorkParallelP0Store
                intent = WorkParallelP0Store.beside(self.path.with_name("work-parallel.json")).exact_intent(
                    p0_intent, states={"reserved", "spawning", "bound", "terminal"})
                require(intent["lease_id"] == lease_id and intent["scope"] == scope
                        and intent["item_id"] == manifest["item_id"]
                        and intent["root_id"] == manifest["root_id"]
                        and intent["dispatch_without_approval"] is True,
                        "P0 assignment authorization")
            else:
                require(root is not None and root["phase"] == "executing"
                        and root["approval_generation"] == manifest["approval_generation"],
                        "stale root approval")
            require(len(state["runs"]) < MAX_RUNS, "run capacity reached")
            run = {"scope": scope, "lease_id": lease_id,
                   **{key: copy.deepcopy(value) for key, value in manifest.items() if key != "created_at"},
                   "agent_id": None, "agent_name": None, "state": "reserved",
                   "reserved_at": manifest["created_at"], "bound_at": None,
                   "state_changed_at": manifest["created_at"], "native_status": None,
                   "native_seen_at": None, "exit": None, "exit_attempts": 0,
                   "recovery": {"state": "none", "attempts": 0, "error_code": None},
                   "replaced_by": None}
            _validate_run(lease_id, run)
            state["runs"][lease_id] = run
            return run
        return self._change(apply, expected_version)

    def attach_workspace(self, lease_id, workspace, *, expected_version):
        _manifest_workspace(workspace)
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["state"] == "reserved" and run["agent_id"] is None,
                    "run workspace is not attachable")
            if run["workspace"] is not None:
                require(run["workspace"] == workspace, "run workspace changed")
                return run
            run["workspace"] = copy.deepcopy(workspace)
            return run
        return self._change(apply, expected_version)

    def cancel_reserved(self, lease_id, *, outcome, expected_version):
        """Retire a generation that never launched; it owns no native worker."""
        require(text(outcome, 500), "cancel outcome")
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["state"] == "reserved" and run["agent_id"] is None,
                    "run is not an unbound reservation")
            run["state"] = "terminal"
            run["state_changed_at"] = stamp
            self._archive(state, run, {"state": "terminal", "outcome": outcome}, stamp)
            state["runs"].pop(lease_id)
            return run
        return self._change(apply, expected_version)

    def cancel_unbound_runs(self, lease_ids, *, outcome, expected_version):
        """Retire many never-launched generations in one write (reconciliation).

        The same rule as ``cancel_reserved``, applied to each id; an id that is
        no longer an unbound reservation is skipped, never forced.
        """
        require(text(outcome, 500) and type(lease_ids) in (list, tuple, set, frozenset)
                and all(text(value, 200) for value in lease_ids), "cancel batch")
        stamp = time.time()
        def apply(state):
            done = []
            for lease_id in sorted(set(lease_ids)):
                run = state["runs"].get(lease_id)
                if run is None or run["state"] != "reserved" or run["agent_id"] is not None:
                    continue
                run["state"] = "terminal"
                run["state_changed_at"] = stamp
                self._archive(state, run, {"state": "terminal", "outcome": outcome}, stamp)
                state["runs"].pop(lease_id)
                done.append(lease_id)
            return done
        return self._change(apply, expected_version)

    def bind_run(self, lease_id, agent_id, agent_name, *, expected_version):
        require(text(lease_id, 200) and text(agent_id, 200) and text(agent_name, 200), "run binding")
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["state"] == "reserved" and run["agent_id"] is None, "run is not bindable")
            require(not any(row["agent_id"] == agent_id and row["state"] not in ("terminal", "superseded", "handed_off")
                            for row in state["runs"].values()), "agent already bound")
            run.update(agent_id=agent_id, agent_name=agent_name, state="bound", bound_at=stamp,
                       state_changed_at=stamp, native_status="pending", native_seen_at=stamp)
            return run
        return self._change(apply, expected_version)

    def update_native(self, lease_id, status, *, expected_version, parked=False):
        require(text(lease_id, 200) and status in NATIVE_STATUSES, "native status")
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["agent_id"] is not None, "unknown bound run")
            kind = (run["exit"] or {}).get("kind")
            # Question-bearing forks can run again on the same native id.
            # Preserve the receipt/parked state below, not an obsolete failure
            # observation that disagrees with the current native agent list.
            require(kind == "question" or run["native_status"] not in ("completed", "failed", "killed")
                    or run["native_status"] == status, "terminal native status is immutable")
            parked_question = parked is True and kind == "question"
            if run["native_status"] == status and not (parked_question and run["state"] != "waiting"):
                return run
            run["native_status"] = status
            run["native_seen_at"] = stamp
            run["state_changed_at"] = stamp
            # A durable terminal exit receipt is authoritative. A fork is still
            # listed as running while it finishes the turn in which it reported,
            # so a native observation must never reopen that run: the main
            # review's archive stage requires it terminal. A run an older build
            # reopened is restored to its receipt's state. A question receipt is
            # not an exit; once resumed it runs again, but while its ledger
            # lease stays parked (waiting_input, slot=False), a late running
            # observation from the question turn must not reopen it to active.
            if kind is not None and kind != "question":
                run["state"] = "handed_off" if kind in ("handoff", "host_salvage", "main_takeover") else "terminal"
                return run
            if parked_question:
                run["state"] = "waiting"
                return run
            if status in ("pending", "running"):
                run["state"] = "active"
            elif status == "waiting":
                run["state"] = "waiting"
            elif status in ("completed", "failed", "killed"):
                run["state"] = "terminal"
            return run
        return self._change(apply, expected_version)

    def persist_receipt(self, lease_id, kind, body=None, *, detail=None, detail_digest=None,
                        expected_version):
        require(text(lease_id, 200) and kind in RECEIPT_KINDS, "receipt identity")
        require((body is None) != (detail is None), "exactly one receipt body/detail required")
        body = detail if detail is not None else body
        _validate_detail(kind, body)
        body = copy.deepcopy(body)
        receipt_digest = _sha(body)
        require(detail_digest is None or (digest(detail_digest) and detail_digest == receipt_digest),
                "receipt detail digest mismatch")
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None, "unknown run")
            prior_detail = state["details"].get(receipt_digest)
            detail_row = {"kind": kind, "body": body}
            if prior_detail is not None and prior_detail != detail_row:
                raise WorkParallelConflict("receipt digest collision")
            prior = state["receipts"].get(receipt_digest)
            if prior is not None:
                require(prior["lease_id"] == lease_id and prior["kind"] == kind, "receipt already belongs to another run")
                return receipt_digest
            # A completion is the run's final exit: no later receipt (for
            # example a host salvage) may replace it and reopen review facts.
            require((run["exit"] or {}).get("kind") != "completion", "completed run exit receipt is final")
            require(len(state["details"]) < MAX_DETAILS and len(state["receipts"]) < MAX_RECEIPTS, "receipt capacity reached")
            state["details"][receipt_digest] = detail_row
            state["receipts"][receipt_digest] = {"digest": receipt_digest, "lease_id": lease_id,
                                                   "kind": kind, "created_at": stamp}
            run["exit"] = {"kind": kind, "digest": receipt_digest}
            run["state_changed_at"] = stamp
            if kind in ("handoff", "host_salvage", "main_takeover"):
                run["state"] = "handed_off"
            elif kind == "question":
                run["state"] = "waiting"
            else:
                run["state"] = "terminal"
            return receipt_digest
        return self._change(apply, expected_version)

    def detail(self, detail_digest):
        require(digest(detail_digest), "detail digest")
        state = self.read()
        row = state["details"].get(detail_digest)
        require(row is not None, "unknown receipt detail")
        return copy.deepcopy(row["body"])

    def exit_attempt(self, lease_id, *, expected_version):
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["exit_attempts"] < MAX_EXIT_ATTEMPTS, "unknown run or exit attempt bound")
            run["exit_attempts"] += 1
            return run["exit_attempts"]
        return self._change(apply, expected_version)

    def mark_recovery(self, lease_id, state_value, *, error_code=None, expected_version):
        require(state_value in RECOVERY_STATES and state_value != "none", "recovery state")
        require(error_code is None or text(error_code, 80), "recovery error code")
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None, "unknown run")
            attempts = run["recovery"]["attempts"] + 1
            require(attempts <= MAX_EXIT_ATTEMPTS, "recovery attempt bound")
            run["recovery"] = {"state": state_value, "attempts": attempts, "error_code": error_code}
            return run["recovery"]
        return self._change(apply, expected_version)

    @staticmethod
    def _archive(state, run, summary, stamp):
        _validate_archive_summary(summary)
        state["archive"].append({"run": copy.deepcopy(run), "summary": copy.deepcopy(summary), "archived_at": stamp})
        cutoff = stamp - ARCHIVE_SECONDS
        kept = [row for row in state["archive"] if row["archived_at"] >= cutoff]
        dropped = len(state["archive"]) - len(kept)
        if len(kept) > MAX_ARCHIVE:
            dropped += len(kept) - MAX_ARCHIVE
            kept = kept[-MAX_ARCHIVE:]
        state["archive"] = kept
        state["archive_dropped"] += dropped

    def supersede(self, old_lease_id, new_lease_id, *, expected_version):
        stamp = time.time()
        def apply(state):
            old = state["runs"].get(old_lease_id)
            new = state["runs"].get(new_lease_id)
            require(old is not None and new is not None and old["item_id"] == new["item_id"], "invalid replacement")
            require(old["replaced_by"] in (None, new_lease_id), "run already replaced")
            old["replaced_by"] = new_lease_id
            old["state"] = "superseded"
            old["state_changed_at"] = stamp
            self._archive(state, old, {"state": "superseded", "outcome": "replacement"}, stamp)
            state["runs"].pop(old_lease_id)
            return new
        return self._change(apply, expected_version)

    def diagnostic(self, scope, priority, code, *, expected_version):
        require(text(scope, 200) and priority in ("P1", "P2", "P3", "P4", "P5")
                and code in DIAGNOSTIC_CODES, "diagnostic")
        stamp = time.time()
        def apply(state):
            rows = state["scheduler"]["diagnostics"]
            if rows and all(rows[-1][key] == value for key, value in (("scope", scope), ("priority", priority), ("code", code))):
                rows[-1]["count"] += 1
                rows[-1]["at"] = stamp
            else:
                rows.append({"scope": scope, "priority": priority, "code": code, "count": 1, "at": stamp})
                state["scheduler"]["diagnostics"] = rows[-MAX_DIAGNOSTICS:]
            return state["scheduler"]["diagnostics"][-1]
        return self._change(apply, expected_version)

    def restore_completion_terminal(self, lease_id, receipt_digest, *, expected_version):
        """Restore a completed run an older build reopened, by its exact receipt.

        The digest is the completion receipt main reviewed. A different exit, a
        different digest or a missing durable receipt stays refused, so the
        archive stage remains blocked with an explicit reason.
        """
        require(text(lease_id, 200) and digest(receipt_digest), "completion restore identity")
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None, "run is not terminal: coordination run missing")
            exit_row = run["exit"] or {}
            receipt = state["receipts"].get(receipt_digest)
            require(exit_row == {"kind": "completion", "digest": receipt_digest}
                    and receipt is not None and receipt["lease_id"] == lease_id
                    and receipt["kind"] == "completion",
                    "run is not terminal: completion receipt does not match the reviewed receipt")
            if run["state"] != "terminal":
                run["state"] = "terminal"
                run["state_changed_at"] = stamp
            return run
        return self._change(apply, expected_version)

    def archive_terminal(self, lease_id, summary, *, expected_version):
        _validate_archive_summary(summary)
        stamp = time.time()
        def apply(state):
            run = state["runs"].get(lease_id)
            require(run is not None and run["state"] in ("terminal", "handed_off", "superseded"), "run is not terminal")
            self._archive(state, run, summary, stamp)
            state["runs"].pop(lease_id)
            return state["archive"][-1]
        return self._change(apply, expected_version)

    def projection(self, scope, *, limit=50, host_view=False):
        require(text(scope, 200) and integer(limit, 1, 200), "projection")
        state = self.read()
        runs = [copy.deepcopy(row) for row in state["runs"].values() if row["scope"] == scope]
        runs.sort(key=lambda row: (row["reserved_at"], row["lease_id"]), reverse=True)
        # The authenticated host reconciles every open lease, including an old
        # submitted result after restart. Applying the model's recent-row cap
        # hid its exact completion receipt forever (KOBE, 69 runs). Storage's
        # MAX_RUNS/MAX_BYTES still bound this host-only list; detail stays out.
        visible_runs = runs if host_view else runs[:limit]
        lease_ids = {run["lease_id"] for run in visible_runs}
        receipts = [{key: row[key] for key in ("digest", "lease_id", "kind", "created_at")}
                    for row in state["receipts"].values() if row["lease_id"] in lease_ids]
        receipts.sort(key=lambda row: (row["created_at"], row["digest"]), reverse=True)
        pending_questions = []
        if host_view:
            for run in visible_runs:
                exit_row = run.get("exit") or {}
                if run["state"] != "waiting" or exit_row.get("kind") != "question":
                    continue
                receipt = state["receipts"].get(exit_row.get("digest") or "")
                detail = state["details"].get(exit_row.get("digest") or "")
                if (receipt is None or receipt["lease_id"] != run["lease_id"] or receipt["kind"] != "question"
                        or detail is None or detail["kind"] != "question" or not run["agent_id"]):
                    continue
                body = detail["body"]
                episode = _sha([run["lease_id"], run["agent_id"], run["generation"],
                                receipt["digest"], run["state_changed_at"]])[:32]
                pending_questions.append({
                    "lease_id": run["lease_id"], "agent_id": run["agent_id"],
                    "generation": run["generation"], "question_digest": receipt["digest"],
                    "parking_episode": episode,
                    "question": body["question"],
                    "decision_needed": body["decision_needed"],
                    "blocking_todos": list(body["blocking_todos"])[:32],
                    "created_at": receipt["created_at"]})
            pending_questions.sort(key=lambda row: (row["created_at"], row["lease_id"]))
            pending_questions = pending_questions[:limit]
        archive = []
        for row in reversed(state["archive"]):
            if row["run"]["scope"] != scope:
                continue
            archive.append({"lease_id": row["run"]["lease_id"], "item_id": row["run"]["item_id"],
                            "root_id": row["run"]["root_id"], "state": row["run"]["state"],
                            "exit": copy.deepcopy(row["run"]["exit"]), "summary": copy.deepcopy(row["summary"]),
                            "archived_at": row["archived_at"]})
            if len(archive) == limit:
                break
        return {"version": state["version"], "runs": visible_runs, "receipts": receipts[:limit],
                "pending_questions": pending_questions,
                "diagnostics": copy.deepcopy(state["scheduler"]["diagnostics"][-limit:]),
                "archive": archive, "archive_dropped": state["archive_dropped"],
                "truncated": len(runs) > len(visible_runs) or len(receipts) > limit}


def coordination_store(store):
    return WorkCoordinationStore(Path(store.path).with_name("work-parallel-coordination.json"))
