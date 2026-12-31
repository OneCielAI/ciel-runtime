"""Standalone Work parallel policy. Use the SAME caller-selected state path across
workspaces for a device-wide cap, otherwise place beside work-plan.json. Host
supplies fresh tree approval/focus/dependency projections and measured usage.
No process actions, tree mutations or artifact deletions. Unknown leases never
expire. Every mutation requires snapshot-version CAS and returns (state, result).
"""
from __future__ import annotations
import copy
import hashlib
import hmac
import json
import os
import threading
import time
import uuid
from pathlib import Path
from .channel_message_repository import exclusive_file_lock
from .work_parallel_defaults import DEFAULT_INSTRUCTION
from .work_parallel_total import refusal as total_refusal
from .work_parallel_primitives import (  # noqa: F401 - re-exported
    WorkParallelConflict, WorkParallelError, WorkParallelStateUnavailable,
    integer, number, require, text, unique_object)

MAX_BYTES = 12 * 1024 * 1024
# A write that would pass MAX_BYTES first removes the oldest terminal leases
# down to 75% of MAX_BYTES (Celly 2026-12-01: 1,064 terminal rows filled
# work-parallel.json to 2,096,787 bytes and blocked fork reports and reserves
# with "byte limit"). Same target and protection window as finalization/receipts.
TERMINAL_PROTECT_SECONDS = 24 * 60 * 60
TERMINAL_STATES = frozenset(("done", "unreported", "orphaned"))
# New lease records stop at this backstop; a stored ledger above it (written
# under the old bound) must stay readable — validate uses the storage ceiling
# and the history drains as leases complete. Active execution slots are a
# separate, much smaller limit (policy.priority_limits).
MAX_LEASES = 100
STORAGE_MAX_LEASES = 100_000
DEFAULT_DISCOVERY_TEXT = DEFAULT_INSTRUCTION
STATES = ("reserved", "running", "waiting_input", "submitted", "verifying", "reviewing", "accepted", "cleanup_pending", "done", "unreported", "orphaned")
ACTIVE_STATES = frozenset(("reserved", "running", "waiting_input", "submitted", "verifying", "reviewing", "accepted", "cleanup_pending"))
# The orphan sweep's proofs for a lease whose owner process is positively gone
# (work_parallel_orphan_sweep). A running, bound fork gets its own proof: only a
# lease ended with exactly that proof can be revived by its own conversation's
# next host (restart_revivable). Leases released before 2026-12-09 carry the
# general proof and stay ended (90 such rows on this machine's ledger, 11-15 to
# 12-07, whose items were long since handled otherwise).
SWEEP_DEAD_PROOF = "startup orphan sweep: owner process identity absent"
SWEEP_RESUMABLE_PROOF = ("orphan sweep: owner process gone while no router served its conversation; "
                         "its next host may resume this fork")


def restart_revivable(document, lease):
    """Whether its conversation's next host may resume this orphaned fork.

    A running fork whose session ended keeps no slot once a sweep (any Claude
    session's, every 60 s or at a launch) finds its owner gone while no router
    serves its conversation (kimbob 2026-12-08: f4c050af, n21, released at
    12:27:58 between two of kimbob's processes; the relaunch then started a new
    fork). The native fork and its transcript remain, so the next host of the
    same conversation resumes it instead. Only the sweep's own dead-owner
    release qualifies, only a bound worker without a result, and only while no
    other execution of the item exists or ended after it.
    """
    terminal = lease.get("terminal") or {}
    if not (lease["state"] == "orphaned" and not lease["slot"] and lease["host_id"]
            and lease.get("agent_name") and lease["artifact"] is None and lease["role"] in ("worker", "resume")
            and terminal.get("reason") == "orphaned" and terminal.get("proof") == SWEEP_RESUMABLE_PROOF):
        return False
    for other in document["leases"].values():
        if (other["id"] == lease["id"] or other["scope"] != lease["scope"]
                or other["item_id"] != lease["item_id"] or other["role"] not in ("worker", "resume")):
            continue
        ended = other.get("terminal") or {}
        if other["state"] in ACTIVE_STATES or other["state"] == "done" or ended.get("reason", "").startswith("main_takeover"):
            return False
        if number(ended.get("observed_at"), 1e15) and ended["observed_at"] > terminal.get("observed_at", 0):
            return False
    return True
# Parked leases (user decision 2026-11-17): a worker waiting for an answer
# (waiting_input) or a result waiting for main's review (submitted) has given
# its execution slot back. A parked lease counts toward no priority slot and
# not toward MAX_LEASES; only the storage bound (STORAGE_MAX_LEASES records,
# MAX_BYTES) limits it. It still fences its Work item against a second
# execution (the duplicate checks read ACTIVE_STATES).
PARKED_STATES = frozenset(("waiting_input", "submitted"))


def active_takeover_conflict(document, lease):
    return any(row["id"] != lease["id"] and row["scope"] == lease["scope"]
               and row["item_id"] == lease["item_id"]
               and (row["state"] in ACTIVE_STATES or (row.get("terminal") or {}).get("reason") == "main_takeover")
               for row in document["leases"].values())


def parked(lease):
    """A slot-free lease waiting for an answer or for review."""
    return lease["state"] in PARKED_STATES and not lease.get("slot")


def bounded_open_leases(leases):
    """The open leases MAX_LEASES counts: every active lease except a parked one."""
    return sum(row["state"] in ACTIVE_STATES and not parked(row) for row in leases.values())


def lease_bound_reached(leases):
    """MAX_LEASES over the bounded open leases, or the storage record bound."""
    return bounded_open_leases(leases) >= MAX_LEASES or len(leases) >= STORAGE_MAX_LEASES

def digest(v):
    return type(v) is str and len(v) == 64 and all(c in "0123456789abcdef" for c in v)

def hash_worker_token(value):
    require(text(value, 512), "worker token")
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def worker_token_matches(lease, value):
    expected = lease.get("report_hash")
    return digest(expected) and hmac.compare_digest(expected, hash_worker_token(value))

def fields(v, names):
    return type(v) is dict and set(v) == set(names.split())

PRIORITIES = ("P1", "P2", "P3", "P4", "P5")
FORK_REVIEW_MINIMUM = 0  # 0 = no required reviews
FORK_REVIEW_MAXIMUM = 10
# Concurrent fork sessions per priority (user, 2026-11-09). There is no
# separate device total: the device maximum is the sum of these limits.
DEFAULT_PRIORITY_LIMITS = dict(P1=5, P2=3, P3=1, P4=1, P5=1)
MAX_PRIORITY_LIMIT = 16

def default_policy():
    # Parallel dispatch is on by default. This policy controls only concurrent
    # execution slots and launch rate; it never limits Work-board queue intake.
    # Each priority has its own number of concurrent fork sessions.
    # The thresholds field is retained solely so older ledgers stay readable;
    # it no longer gates anything.
    return dict(enabled=True, paused=False, priority_limits=dict(DEFAULT_PRIORITY_LIMITS),
                thresholds=dict(P2=1.0, P3=1.0, P4=1.0, P5=1.0), launches_per_minute=4,
                max_rework=-1, discovery_text=DEFAULT_DISCOVERY_TEXT, test_override=True)

def migrate_policy(p):
    """A ledger written before per-priority limits keeps its leases; its single
    device cap and P1 reserve are replaced by the default per-priority limits."""
    if type(p) is dict and ("max_active" in p or "p1_reserved" in p or "priority_limits" not in p):
        p.pop("max_active", None)
        p.pop("p1_reserved", None)
        p.setdefault("priority_limits", dict(DEFAULT_PRIORITY_LIMITS))
    return p

LEGACY_LIFECYCLE_TIMES = ("reserved_at", "bound_at", "state_changed_at")

def migrate_leases(leases):
    """Beta builds persisted dashboard timestamps that strict 4eebfdc/5c91ea8
    readers reject. Drop well-formed values on read so the next write is
    readable by those builds; malformed values stay and fail validation."""
    if type(leases) is dict:
        for lease in leases.values():
            if type(lease) is dict:
                for key in LEGACY_LIFECYCLE_TIMES:
                    if key in lease and (lease[key] is None or number(lease[key], 1e15)):
                        del lease[key]
    return leases

def active_by_priority(leases, *, excluded_lease_ids=frozenset(), scope=None):
    """Active slots by legacy priority, excluding sidecar-pinned P0 leases.

    ``scope`` counts one conversation's slots only. Every admission passes the
    scope of the lease it admits: the priority limits apply to each session on
    its own, so another folder's or another session's forks never hold this
    session's slots (user 2026-12-10, kimbob n56 waited on G:\\ciel-walkie's P5
    fork). Without a scope the count covers every session (device view only).
    Exclusion affects only per-priority capacity. Every active lease, including a
    sidecar-pinned P0 lease, still counts toward the MAX_LEASES storage backstop.
    """
    require(type(excluded_lease_ids) in (set, frozenset), "excluded lease ids")
    counts = dict.fromkeys(PRIORITIES, 0)
    for ident, lease in leases.items():
        if lease["slot"] and ident not in excluded_lease_ids and (scope is None or lease["scope"] == scope):
            counts[lease["priority"]] += 1
    return counts


def _p0_authorization(ledger_path, candidate, *, scope, item_id, continuation,
                      predecessor_lease_id=None):
    """Re-read an exact launch intent while the caller holds the ledger lock."""
    from .work_parallel_p0 import WorkParallelP0Store
    require(type(candidate) is dict, "P0 bypass requires an exact launch intent")
    row = WorkParallelP0Store.beside(ledger_path).exact_intent(candidate, states={"intent"})
    require(row["lease_id"] is None and row["scope"] == scope
            and row["item_id"] == item_id and row["continuation"] == continuation
            and row["predecessor_lease_id"] == predecessor_lease_id,
            "P0 bypass requires an exact launch intent")
    if continuation != "reacquire":
        require(row["dispatch_name"] == "work-p0-" + row["intent_id"],
                "P0 bypass requires an exact launch intent")
    return row


def _p0_active_lease_ids(ledger_path):
    """Conservative capacity exclusion; an unavailable sidecar excludes nothing."""
    from .work_parallel_p0 import WorkParallelP0Store
    try:
        return WorkParallelP0Store.beside(ledger_path).active_lease_ids()
    except WorkParallelStateUnavailable:
        return set()

def _preemption_victim(d, offered, priority, scope, excluded, owner):
    """Only the host's still-delayed first-run reservations can yield a slot."""
    rows = [row for ident in offered if (row := d["leases"].get(ident)) is not None
            and owner is not None and row.get("owner") == owner
            and ident not in excluded and row["scope"] == scope
            and row["state"] == "reserved" and row["host_id"] is None and row["slot"] is True
            and row["role"] == "worker" and row["priority"] > priority]
    return max(rows, key=lambda row: (row["priority"], row["created_at"], row["id"]), default=None)


def validate_policy(p):
    require(type(p) is dict and set(p) == set(default_policy()), "policy fields")
    require(all(type(p[k]) is bool for k in ("enabled", "paused", "test_override")), "policy flags")
    limits = p["priority_limits"]
    require(type(limits) is dict and set(limits) == set(PRIORITIES)
            and all(integer(limits[k], 1, MAX_PRIORITY_LIMIT) for k in PRIORITIES), "priority limits")
    # max_rework is a legacy compatibility field only. Rework is unlimited;
    # stored values are preserved for older routers but never validated or used
    # as a current policy. An obsolete value cannot invalidate the ledger.
    require(integer(p["launches_per_minute"], 1, 60), "policy launch rate")
    require(text(p["discovery_text"]), "discovery text")
    t = p["thresholds"]
    require(fields(t, "P2 P3 P4 P5") and all(number(v) for v in t.values()), "threshold values")
    require([t[k] for k in ("P2", "P3", "P4", "P5")] == sorted(t.values(), reverse=True), "threshold order")

def validate(d):
    # Optional scheduler memory is persisted without expiring uncertain leases.
    require(type(d) is dict and not set(d) - {"schema", "version", "policy", "leases", "launches", "admission"}
            and {"schema", "version", "policy", "leases", "launches"} <= set(d), "state fields")
    memory = d.get("admission", {})
    require(type(memory) is dict and len(memory) <= 4, "admission memory")
    for key, value in memory.items():
        require(key in ("P2", "P3", "P4", "P5") and fields(value, "blocked below_since")
                and type(value["blocked"]) is bool and (value["below_since"] is None or number(value["below_since"], 1e15)), "admission state")
    require(type(d["schema"]) is int and d["schema"] == 1 and integer(d["version"]), "schema/version")
    validate_policy(d["policy"])
    require(type(d["leases"]) is dict and len(d["leases"]) <= STORAGE_MAX_LEASES, "lease storage bound")
    for ident, r in d["leases"].items():
        # Optional fields keep ledgers written before the corresponding lifecycle
        # evidence readable. Plain worker capabilities are never persisted.
        base = "id scope item_id priority created_at role mode plan_version state host_id slot usage artifact rework evidence idle_proof cleanup_proof"
        optional = "agent_name workspace dispatch_name owner report_hash terminal review_min"
        require(type(r) is dict and set(base.split()) <= set(r) and not set(r) - set((base + " " + optional).split()), "lease fields")
        require(r.get("agent_name") is None or text(r["agent_name"], 200), "agent name")
        require(r.get("dispatch_name") is None or text(r["dispatch_name"], 200), "dispatch name")
        owner = r.get("owner")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        require(r.get("report_hash") is None or digest(r["report_hash"]), "report hash")
        if "review_min" in r:
            require(integer(r["review_min"], FORK_REVIEW_MINIMUM, FORK_REVIEW_MAXIMUM), "review_min")
        terminal = r.get("terminal")
        require(terminal is None or (fields(terminal, "reason observed_at proof") and text(terminal["reason"], 100)
                and number(terminal["observed_at"], 1e15) and text(terminal["proof"])), "terminal proof")
        require(text(ident, 200) and r["id"] == ident and text(r["scope"], 200) and text(r["item_id"], 200), "lease identity")
        require(r["priority"] in ("P1", "P2", "P3", "P4", "P5") and number(r["created_at"], 1e15), "priority/time")
        require(r["role"] in ("worker", "reviewer", "resume") and r["mode"] in ("fork", "fresh"), "role/mode")
        require(r["priority"] != "P1" or r["mode"] == "fork", "P1 must fork")
        require(integer(r["plan_version"]) and r["state"] in STATES and integer(r["rework"]), "lifecycle")
        require(r["host_id"] is None or text(r["host_id"], 200), "host")
        require(type(r["slot"]) is bool and number(r["usage"]), "slot/usage")
        require(r["artifact"] is None or digest(r["artifact"]), "artifact")
        require(all(r[k] is None or text(r[k]) for k in ("evidence", "idle_proof", "cleanup_proof")), "proof")
        require(r["slot"] or (r["idle_proof"] is not None and r["usage"] == 0), "idle proof missing")
        unbound_takeover = (r["role"] in ("worker", "resume") and r["state"] == "unreported"
                            and r["host_id"] is None and r["slot"] is False and r["artifact"] is None
                            and (terminal or {}).get("reason") in (
                                "main_takeover", "main_takeover_done", "main_takeover_released"))
        if r["state"] != "reserved" and not unbound_takeover:
            require(r["host_id"] is not None, "unbound worker")
        if r["state"] in ("submitted", "verifying", "reviewing", "accepted", "cleanup_pending", "done"):
            require(r["artifact"] is not None, "missing artifact")
        if r["state"] in ("reserved", "running", "waiting_input", "unreported", "orphaned"):
            require(r["artifact"] is None, "unexpected artifact")
        if r["state"] == "reserved":
            require(r["host_id"] is None, "reserved host already bound")
        if r["state"] == "done":
            require(not r["slot"] and r["cleanup_proof"] is not None, "cleanup missing")
        if r["state"] in ("unreported", "orphaned"):
            require(not r["slot"] and r["idle_proof"] is not None and r.get("terminal") is not None, "terminal release missing")
            require(r.get("report_hash") is None, "terminal worker capability remains active")
    # Cap reductions drain existing leases; reserve enforces the new cap.
    require(type(d["launches"]) is list and len(d["launches"]) <= 60 and all(number(t, 1e15) for t in d["launches"]), "launch history")

REWORK_HARD_REFUSALS = ("unknown", "not_reworkable")


def rework_admission(d, ident, *, now, excluded_lease_ids=frozenset(),
                     allow_retired_rereserve=False, replacement_ident=None, total_limit=None):
    """(code, message) for a submitted result's next resume generation.

    ``code`` is "" when admissible. unknown/not_reworkable can never
    clear by waiting; paused/capacity/launch_rate/lease_bound clear as Work drains.
    ``total_limit`` caps the session's P1–P5 forks together (work_parallel_total).
    """
    old = d["leases"].get(ident)
    if old is None:
        return "unknown", "unknown lease"
    retired_ok = (
        allow_retired_rereserve
        and isinstance(replacement_ident, str) and bool(replacement_ident)
        and old["role"] in ("worker", "resume")
        and old["state"] == "done" and not old["slot"]
        and isinstance(old.get("cleanup_proof"), str)
        and old["cleanup_proof"].endswith(" to resume lease " + replacement_ident)
    )
    if not retired_ok and (old["role"] not in ("worker", "resume") or old["state"] != "submitted" or old["slot"]):
        return "not_reworkable", "result is not reworkable"
    if retired_ok and any(
        a["scope"] == old["scope"] and a["item_id"] == old["item_id"]
        and a["role"] in ("worker", "resume") and a["state"] in ACTIVE_STATES
        for a in d["leases"].values()
    ):
        return "not_reworkable", "item already has an active execution lease"
    p = d["policy"]
    if not p["enabled"] or p["paused"]:
        return "paused", "disabled/paused; rework waits for admission"
    counts = active_by_priority(d["leases"], excluded_lease_ids=excluded_lease_ids, scope=old["scope"])
    if counts[old["priority"]] >= p["priority_limits"][old["priority"]]:
        return "capacity", (f"active slot capacity reached for {old['priority']} "
                            f"({counts[old['priority']]}/{p['priority_limits'][old['priority']]}); "
                            "rework waits for admission")
    total = total_refusal(counts, total_limit)
    if total:
        return "capacity", total + "; rework waits for admission"
    if len([value for value in d["launches"] if now - value < 60]) >= p["launches_per_minute"]:
        return "launch_rate", "launch rate reached; rework waits for admission"
    if lease_bound_reached(d["leases"]):
        return "lease_bound", "lease bound reached; rework waits for admission"
    return "", ""


def rework_refusal(d, ident, *, now, excluded_lease_ids=frozenset(), total_limit=None):
    """Why a submitted result cannot get a fresh resume generation now, or ''."""
    return rework_admission(d, ident, now=now,
                            excluded_lease_ids=excluded_lease_ids, total_limit=total_limit)[1]


MISSING_FILE = object()


def read_raw_json(path: Path):
    """A sibling store's JSON read without its lock: the document, ``MISSING_FILE``
    when the file does not exist, or None when it cannot be read or parsed
    (undecodable bytes and over-deep nesting included)."""
    migrated_keyed = {'work-parallel-finalization.json': ('finalization', 'reviews'),
                      'work-parallel-stranded-v1.json': ('stranded', 'rows'),
                      'work-parallel-coordination.json': ('coordination', 'runs')}
    migrated_docs = {'work-parallel-p0.json': 'p0',
                     'work-parallel-recovery-v1.json': 'recovery',
                     'work-parallel-wait-boost-v1.json': 'wait_boost'}
    if path.name in migrated_keyed or path.name in migrated_docs:
        from .work_sqlite_store import is_sqlite_authoritative, load_keyed_store, read_document
        db_path = path.with_name('work-parallel.db')
        try:
            if path.name in migrated_keyed:
                store_name, field = migrated_keyed[path.name]
                if is_sqlite_authoritative(db_path, store_name):
                    return load_keyed_store(db_path, store_name, '', field) or {field: {}}
            else:
                store_name = migrated_docs[path.name]
                if is_sqlite_authoritative(db_path, store_name):
                    doc = read_document(db_path, store_name, '')
                    return MISSING_FILE if doc is None else doc
        except (OSError, ValueError):
            return None
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return MISSING_FILE
    except OSError:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def sidecar_lease_refs(parent: Path, sources):
    """Lease IDs named by rows of sibling sidecar files, or None when one is unreadable.

    ``sources`` is ``(filename, container_key, extract)`` where ``extract(key,
    row)`` yields the lease ids a row still needs. Files are read raw, without
    their locks, so a caller holding another store's lock never nests locks; an
    atomic replace means a read sees either the old or the new file. Fail
    closed: a sidecar that exists but cannot be read or parsed returns None.
    """
    protected = set()
    for filename, container_key, extract in sources:
        doc = read_raw_json(parent / filename)
        if doc is MISSING_FILE:
            continue
        if type(doc) is not dict:
            return None
        container = doc.get(container_key)
        if container is None:
            continue
        if type(container) is not dict:
            return None
        for key, row in container.items():
            if type(row) is not dict:
                return None
            for ident in extract(key, row):
                if isinstance(ident, str) and ident:
                    protected.add(ident)
    return protected


# Unfinished rows of these sidecars still need their lease (and its coordination run).
UNFINISHED_LEASE_REFERENCES = (
    ("work-parallel-finalization.json", "reviews",
     lambda key, row: (row.get("lease_id"), row.get("replacement_lease_id"))
     if row.get("state") != "finalized" else ()),
    ("work-parallel-stranded-v1.json", "rows",
     lambda key, row: (row.get("lease_id"), row.get("replacement_lease_id"))
     if row.get("state") not in ("done", "superseded") else ()),
    ("work-parallel-p0.json", "intents",
     lambda key, row: (row.get("lease_id"), row.get("predecessor_lease_id"))
     if row.get("state") != "terminal" else ()),
    ("work-parallel-p0.json", "sends",
     lambda key, row: (row.get("lease_id"),)
     if row.get("state") not in ("delivered", "rolled_back") else ()),
    ("work-parallel-recovery-v1.json", "attempts",
     lambda key, row: (row.get("lease_id"),)
     if row.get("state") not in ("delivered", "rolled_back") else ()),
    # Wait-boost rows name several leases (lease_id, parked_lease_id,
    # launch_lease_id, completed_lease_id); every *lease_id field counts.
    ("work-parallel-wait-boost-v1.json", "rows",
     lambda key, row: _lease_id_fields(row) if row.get("state") not in ("consumed", "cancelled") else ()),
    ("work-parallel-wait-boost-v1.json", "bind_sagas", lambda key, row: _lease_id_fields(row)),
    ("work-parallel-wait-boost-v1.json", "workspaces", lambda key, row: _lease_id_fields(row)),
    ("work-parallel-wait-boost-v1.json", "cleanups", lambda key, row: _lease_id_fields(row)),
)


def _lease_id_fields(row):
    return tuple(value for name, value in row.items() if isinstance(name, str) and name.endswith("lease_id"))


def item_key(scope, item_id):
    return str(scope) + "\0" + str(item_id)


# Items with an unfinished main review. Closing a decided rework can still need
# the successor run of the same item as its last lineage evidence once the old
# archive row and receipt are gone (work_parallel_mcp._closed_rework_already_archived).
UNFINISHED_REVIEW_ITEMS = (
    ("work-parallel-finalization.json", "reviews",
     lambda key, row: (item_key(row.get("scope"), row.get("item_id")),)
     if row.get("state") != "finalized" else ()),
)


def _protected_terminal_leases(ledger_path: Path):
    """Lease IDs still referenced by sibling sidecars, or None when any sidecar is unreadable.

    Fail closed: if an existing sidecar cannot be parsed, return None so no
    terminal lease is trimmed blindly.
    """
    return sidecar_lease_refs(ledger_path.parent, UNFINISHED_LEASE_REFERENCES + (
        ("work-parallel-coordination.json", "runs",
         lambda key, row: (key, row.get("lease_id"))),
    ))


def _terminal_candidates(leases, *, cutoff, protected):
    queue = []
    for key, row in leases.items():
        if row["state"] not in TERMINAL_STATES or row.get("slot") or key in protected:
            continue
        terminal = row.get("terminal") or {}
        if terminal.get("reason") == "main_takeover":
            continue
        stamp = terminal.get("observed_at") or row.get("created_at") or 0
        if stamp < cutoff:
            queue.append((stamp, key))
    return sorted(queue)


def _trim_terminal_leases(d, size, *, now, protected):
    """Remove oldest unprotected terminal leases until size reaches 75% of MAX_BYTES."""
    target = MAX_BYTES * 3 // 4
    leases = d["leases"]
    for _, key in _terminal_candidates(leases, cutoff=now - TERMINAL_PROTECT_SECONDS, protected=protected):
        if size <= target:
            break
        removed = leases.pop(key)
        entry_bytes = len(json.dumps(key, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        entry_bytes += len(json.dumps(removed, ensure_ascii=False, allow_nan=False).encode("utf-8")) + 4
        size -= entry_bytes


class WorkParallelStore:
    """Corruption stays in place and blocks writes. No-op observations preserve
    version. Terminal history is retained; admission fails closed at the bound.
    """
    def __init__(self, path: Path, *, total_limit: int | None = None):
        path = Path(path)
        self.path = path.parent.resolve() / path.name
        self._lock = threading.RLock()
        # The session's P1–P5 forks together (work_parallel_total); the router
        # passes its Work setting. None applies no total (ledger tools, tests).
        self.total_limit = total_limit

    def _read(self):
        try:
            with self.path.open("rb") as f:
                raw = f.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return dict(schema=1, version=0, policy=default_policy(), leases={}, launches=[])
        if len(raw) > MAX_BYTES:
            raise WorkParallelStateUnavailable("byte limit")
        try:
            d = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            if type(d) is dict:
                migrate_policy(d.get("policy"))
                migrate_leases(d.get("leases"))
            validate(d)
            return d
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as e:
            raise WorkParallelStateUnavailable("corrupt parallel state; writes blocked") from e

    def _backend(self):
        backend = getattr(self, "_sqlite", None)
        if backend is None:
            from .work_parallel_sqlite import SqliteStateBackend
            backend = self._sqlite = SqliteStateBackend(
                self.path, validate=validate, terminal_states=TERMINAL_STATES)
        return backend

    def read(self):
        from .work_parallel_sqlite import sqlite_path_for
        if sqlite_path_for(self.path).exists():
            backend = self._backend()
            if not backend.initialized():
                backend.migrate_from_json(self._read)
            return backend.read()
        from .work_parallel_primitives import PARALLEL_JSON_CACHE
        cached, stat_key = PARALLEL_JSON_CACHE.get(self.path)
        if cached is not None:
            return cached
        if stat_key is None:
            return dict(schema=1, version=0, policy=default_policy(), leases={}, launches=[])
        with self._lock, exclusive_file_lock(self.path):
            state = self._read()
            PARALLEL_JSON_CACHE.put(self.path, state)
            return state

    def _change(self, fn, version):
        # Only a ledger already moved to SQLite writes through it. A legacy
        # JSON ledger keeps its format until the launch-time migration runs
        # (migrate_storage), so a half-upgraded fleet never mixes backends.
        from .work_parallel_sqlite import sqlite_path_for
        if sqlite_path_for(self.path).exists():
            # The workspace was migrated (install or first launch): SQLite is
            # authoritative from now on. An empty file from a rolled-back first
            # import is completed from the retained JSON before the write.
            backend = self._backend()
            if not backend.initialized():
                backend.migrate_from_json(self._read)
            return backend.change(fn, version)
        return self._change_json(fn, version)

    def _change_json(self, fn, version):
        require(integer(version), "expected_version required")
        from .work_parallel_sqlite import sqlite_path_for

        with self._lock, exclusive_file_lock(self.path):
            # Migration takes this same lock. Recheck after acquiring it so a
            # writer queued behind the import cannot update the frozen source.
            if sqlite_path_for(self.path).exists():
                raise WorkParallelConflict("Work ledger migrated; reread and retry")
            before = self._read()
            if before["version"] != version:
                raise WorkParallelConflict("state changed; reread")
            d = copy.deepcopy(before)
            result = fn(d)
            if d != before:
                d["version"] += 1
                validate(d)
                raw = json.dumps(d, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if len(raw) > MAX_BYTES:
                    protected = _protected_terminal_leases(self.path)
                    if protected is not None:
                        _trim_terminal_leases(d, len(raw), now=time.time(), protected=protected)
                        validate(d)
                        raw = json.dumps(d, ensure_ascii=False, allow_nan=False).encode("utf-8")
                require(len(raw) <= MAX_BYTES, "byte limit")
                tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
                try:
                    with tmp.open("xb") as f:
                        f.write(raw)
                        f.flush()
                        os.fsync(f.fileno())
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
                from .work_parallel_primitives import PARALLEL_JSON_CACHE as _cache
                _cache.put(self.path, d, committed=True)
            return copy.deepcopy(d), copy.deepcopy(result)

    def migrate_storage(self) -> str:
        """Move this workspace's ledger to SQLite now (idempotent)."""
        return self._backend().migrate_from_json(self._read)

    def archived_leases(self, *, scope, item_id=None, lease_id=None, limit=100):
        from .work_parallel_sqlite import sqlite_path_for

        if not sqlite_path_for(self.path).is_file():
            return []
        return self._backend().archived_leases(scope=scope, item_id=item_id, lease_id=lease_id, limit=limit)

    def archived_leases_in_state(self, state, *, limit=500):
        """Archived leases of every conversation in one state, for device maintenance only."""
        from .work_parallel_sqlite import sqlite_path_for

        if not sqlite_path_for(self.path).is_file():
            return []
        return self._backend().archived_leases_in_state(state, limit=limit)

    def archive_terminal_lease(self, scope, lease_id, *, expected_version, preview=False):
        from .work_parallel_sqlite import sqlite_path_for

        require(sqlite_path_for(self.path).is_file(), 'SQLite ledger required for archival')

        def check(doc):
            row = self._lease(doc, lease_id)
            require(row['scope'] == scope, 'lease does not belong to this conversation')
            protected = _protected_terminal_leases(self.path)
            items = sidecar_lease_refs(self.path.parent, UNFINISHED_REVIEW_ITEMS)
            require(protected is not None and items is not None, 'history dependencies unavailable')
            require(row['state'] in TERMINAL_STATES and not row['slot'] and lease_id not in protected
                    and (row.get('terminal') or {}).get('reason') != 'main_takeover'
                    and item_key(scope, row['item_id']) not in items, 'lease is still active or needed for recovery')
            return {'lease_id': lease_id, 'item_id': row['item_id'], 'state': row['state']}

        if preview:
            doc = self._backend().read()
            return {**check(doc), 'version': doc['version']}

        def apply(doc):
            result = check(doc)
            del doc['leases'][lease_id]
            return result

        doc, result = self._backend().change(apply, expected_version)
        return {**result, 'version': doc['version'], 'archived': True}

    def expire_terminal_history(self, *, now, expected_version):
        """Archive old, unreferenced terminal rows outside the live ledger."""
        from .work_parallel_sqlite import sqlite_path_for

        if not sqlite_path_for(self.path).exists():
            return 0

        def apply(doc):
            protected = _protected_terminal_leases(self.path)
            items = sidecar_lease_refs(self.path.parent, UNFINISHED_REVIEW_ITEMS)
            if protected is None or items is None:
                return 0
            leases = doc['leases']
            candidates = _terminal_candidates(leases, cutoff=now - 30 * TERMINAL_PROTECT_SECONDS,
                                              protected=protected)
            removed = 0
            for _, key in candidates:
                row = leases[key]
                # Legacy done rows have no recorded completion time; item
                # creation time alone cannot prove that the result is old.
                if not (row.get('terminal') or {}).get('observed_at'):
                    continue
                if item_key(row['scope'], row['item_id']) not in items:
                    del leases[key]
                    removed += 1
                    if removed == 256:
                        break
            return removed

        return self._change(apply, expected_version)[1]

    def configure(self, changes, *, capability_ready, expected_version):
        """Enable only after explicit host capability gating. Pause retains leases."""
        require(type(changes) is dict and not set(changes) - (set(default_policy()) - {"max_rework"}), "policy changes")
        require(type(capability_ready) is bool, "capability flag")
        def apply(d):
            patch = copy.deepcopy(changes)
            for nested in ("thresholds", "priority_limits"):
                if isinstance(patch.get(nested), dict):
                    patch[nested] = {**d["policy"][nested], **patch[nested]}
            d["policy"].update(patch)
            validate_policy(d["policy"])
            require(not d["policy"]["enabled"] or capability_ready, "capability not ready")
        return self._change(apply, expected_version)

    def reserve(self, candidates, *, scope, expected_version, now=None, dispatch_name=None,
                report_hash=None, owner=None, admission_bypass=None, p0_intent=None,
                preemptible=None, preempted=None, review_min=None):
        """Candidates require exact fields validated below. Caller order is the
        authoritative tree projection (including focus ordering); ineligible rows
        and rows whose priority is full are skipped without re-sorting. Admission
        is limited by open leases, concurrent per-priority slots, and launch rate.
        Registering/queueing Work items is never an admission decision.
        Discovery/test_override configuration NEVER bypasses admission gates.

        ``preemptible`` (user 2026-12-11): lease ids the calling host offers
        because their forks still wait out their start delay and the host has
        not begun starting them. When the P1-P5 total is full, the first
        admissible candidate takes the slot of the lowest-priority offered
        reservation of a strictly lower priority in this scope; that reservation
        is removed in the same transaction and its item stays queued. Each
        removed lease is appended to ``preempted`` (a caller list).
        """
        require(preemptible is None or (type(preemptible) is list and len(preemptible) <= MAX_LEASES
                                        and all(text(value, 200) for value in preemptible)), "preemptible leases")
        require(preempted is None or type(preempted) is list, "preempted output")
        require(text(scope, 200) and type(candidates) is list and 0 < len(candidates) <= MAX_LEASES, "candidates/scope")
        require(dispatch_name is None or text(dispatch_name, 200), "dispatch name")
        require(report_hash is None or digest(report_hash), "report hash")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        for r in candidates:
            require(fields(r, "item_id priority created_at approved focused dependencies_done plan_version usage role mode"), "candidate fields")
            require(text(r["item_id"], 200) and r["priority"] in ("P1", "P2", "P3", "P4", "P5"), "candidate identity")
            require(number(r["created_at"], 1e15) and integer(r["plan_version"]) and number(r["usage"]), "candidate values")
            require(all(type(r[k]) is bool for k in ("approved", "focused", "dependencies_done")), "candidate gates")
            require(r["role"] in ("worker", "reviewer", "resume") and r["mode"] in ("fork", "fresh"), "candidate mode")
        require(len({r["item_id"] for r in candidates}) == len(candidates), "duplicate candidates")
        # Main reviews completed results itself. Reviewer rows minted by older
        # builds stay valid and readable; no new reviewer execution is admitted.
        require(all(r["role"] != "reviewer" for r in candidates),
                "new reviewer reservations are retired; main reviews completed results")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        require(admission_bypass in (None, "p0"), "admission bypass")
        require((admission_bypass == "p0") == (p0_intent is not None),
                "P0 bypass requires an exact launch intent")
        def apply(d):
            p = d["policy"]
            bypass = None
            if admission_bypass == "p0":
                require(len(candidates) == 1, "P0 bypass requires one exact candidate")
                bypass = _p0_authorization(
                    self.path, p0_intent, scope=scope, item_id=candidates[0]["item_id"],
                    continuation="initial", predecessor_lease_id=None)
                require(dispatch_name == bypass["dispatch_name"],
                        "P0 bypass dispatch name changed")
            excluded = _p0_active_lease_ids(self.path)
            counts, limits = active_by_priority(d["leases"], excluded_lease_ids=excluded, scope=scope), p["priority_limits"]
            history = [t for t in d["launches"] if stamp - t < 60]

            def admissible(r):
                # Focus only orders Work; it never blocks another approved item.
                if not r["dependencies_done"] or (not r["approved"] and bypass is None):
                    return False
                if any(a["scope"] == scope and a["item_id"] == r["item_id"]
                       and ((a["role"] in ("worker", "resume") and r["role"] in ("worker", "resume"))
                            or a["role"] == r["role"])
                       and (a["state"] in ACTIVE_STATES
                            or (a.get("terminal") or {}).get("reason") == "main_takeover"
                            or restart_revivable(d, a))
                       for a in d["leases"].values()):
                    # Worker and resume are one execution family. The submitted
                    # predecessor stays the duplicate fence until rework commits.
                    # A fork its conversation's host can still revive is one too:
                    # the host resumes it (revive_orphaned) or ends that revival.
                    return False
                if r["priority"] == "P1" and r["mode"] != "fork":
                    return False
                # Each priority runs to its own cap; exact P0 intent bypasses it.
                return bypass is not None or counts[r["priority"]] < limits[r["priority"]]

            chosen = None
            if bypass is None:
                require(p["enabled"] and not p["paused"], "disabled/paused")
                full = sorted({r["priority"] for r in candidates
                               if counts[r["priority"]] >= limits[r["priority"]]})
                require(len(full) < len({r["priority"] for r in candidates}),
                        "active slot capacity reached for " + ", ".join(
                            f"{k} ({counts[k]}/{limits[k]})" for k in full))
                total = total_refusal(counts, self.total_limit)
                if total:
                    # The P1-P5 total is full. A higher-priority candidate takes
                    # the slot of a lower-priority reservation whose fork still
                    # waits out its start delay (user 2026-12-11), never a fork
                    # that started or is starting.
                    chosen = next((r for r in candidates if admissible(r)), None)
                    victim = None if chosen is None else _preemption_victim(
                        d, preemptible or [], chosen["priority"], scope, excluded, owner)
                    require(victim is not None, total)
                    require(len(history) < p["launches_per_minute"], "launch rate reached")
                    del d["leases"][victim["id"]]
                    counts = active_by_priority(d["leases"], excluded_lease_ids=excluded, scope=scope)
                    require(not total_refusal(counts, self.total_limit), total)
                    if preempted is not None:
                        preempted.append({key: victim[key] for key in ("id", "item_id", "priority", "scope")})
                require(len(history) < p["launches_per_minute"], "launch rate reached")
            require(not lease_bound_reached(d["leases"]),
                    "lease bound reached (100); P0 waits for a slot" if bypass is not None else "lease bound")
            for r in ([chosen] if chosen is not None else candidates):
                if not admissible(r):
                    continue
                ident = uuid.uuid4().hex
                d["leases"][ident] = dict(id=ident, scope=scope, item_id=r["item_id"], priority=r["priority"],
                    created_at=r["created_at"], role=r["role"], mode=r["mode"], plan_version=r["plan_version"],
                    state="reserved", host_id=None, slot=True, usage=r["usage"], artifact=None,
                    rework=0, evidence=None, idle_proof=None, cleanup_proof=None,
                    dispatch_name=dispatch_name, owner=copy.deepcopy(owner), report_hash=report_hash, terminal=None)
                if review_min is not None:
                    d["leases"][ident]["review_min"] = review_min
                if bypass is None:
                    d["launches"] = history + [stamp]
                return ident
            from .work_dispatch_recovery import dispatch_recovery_error
            raise WorkParallelError(dispatch_recovery_error(d, candidates, scope))
        return self._change(apply, expected_version)

    @staticmethod
    def _lease(d, ident):
        require(text(ident, 200) and ident in d["leases"], "unknown lease")
        return d["leases"][ident]

    def bind(self, ident, host_id, *, expected_version, agent_name=None):
        """Bind once after launch. A failed launch still needs idle reconciliation."""
        require(text(host_id, 200), "host id")
        require(agent_name is None or text(agent_name, 200), "agent name")
        def apply(d):
            r = self._lease(d, ident)
            require(r["state"] == "reserved" and r["slot"] and r["host_id"] is None, "not bindable")
            require(not any(a["state"] in ACTIVE_STATES and a["host_id"] == host_id
                            for a in d["leases"].values()),
                    "host already bound")
            r.update(host_id=host_id, state="running")
            if agent_name is not None:
                r["agent_name"] = agent_name
        return self._change(apply, expected_version)

    def release_unbound(self, ident, *, proof, expected_version):
        """A provisional reservation never became a worker. Release only that
        execution lease; the Work item itself stays queued for a later dispatch.
        A host-bound lease is a real run and must keep its slot/lifecycle.
        """
        require(text(proof), "release proof required")
        def apply(d):
            r = self._lease(d, ident)
            require(r["state"] == "reserved" and r["host_id"] is None and r["slot"], "not an unbound reservation")
            del d["leases"][ident]
        return self._change(apply, expected_version)

    def attach_workspace(self, ident, workspace, *, expected_version):
        require(type(workspace) is dict and text(workspace.get("path")) and text(workspace.get("repo")), "workspace binding")
        def apply(d):
            r = self._lease(d, ident)
            require(r["state"] == "reserved" and r["host_id"] is None, "workspace must precede launch")
            r["workspace"] = copy.deepcopy(workspace)
        return self._change(apply, expected_version)

    def reconcile(self, ident, *, host_state, proof=None, expected_version):
        """Unknown/running retain slot forever; positive idle proof releases it.
        Released runs cannot execute again: reserve a new resume-role lease.
        """
        require(host_state in ("unknown", "running", "idle"), "host observation")
        require(host_state != "idle" or text(proof), "idle proof required")
        def apply(d):
            r = self._lease(d, ident)
            if host_state == "idle":
                r.update(slot=False, usage=0, idle_proof=proof)
        return self._change(apply, expected_version)

    def terminate_unreported(self, ident, *, proof, expected_version, now=None):
        """Record a positive terminal host observation without a worker report.

        The Work item remains unfinished and can receive a replacement lease.
        """
        require(text(proof, 500), "terminal proof required")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        def apply(d):
            r = self._lease(d, ident)
            if r["state"] == "unreported":
                return
            require(r["state"] == "running" and r["host_id"] is not None, "worker is not running")
            r.update(state="unreported", slot=False, usage=0, report_hash=None,
                     idle_proof=proof, evidence=proof,
                     terminal={"reason": "unreported", "observed_at": stamp, "proof": proof})
        return self._change(apply, expected_version)

    def orphan_release(self, ident, *, proof, observation, expected_version, now=None):
        """Release a positively proven dead owner while retaining an audit row."""
        require(text(proof, 500) and type(observation) is dict, "orphan proof required")
        state = observation.get("owner_state")
        if state == "dead":
            require(observation.get("observed_identity") == "", "dead process identity proof required")
        elif state == "legacy_no_owner":
            require(all(observation.get(k) is True for k in
                        ("host_dead", "scope_board_missing", "pid_absent")),
                    "legacy orphan requires explicit operator observations")
        else:
            raise WorkParallelError("live or unknown owner is retained")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        def apply(d):
            r = self._lease(d, ident)
            if r["state"] == "orphaned":
                return
            require((r["slot"] and r["state"] in ACTIVE_STATES)
                    or (state == "dead" and r["state"] == "waiting_input" and not r["slot"]
                        and r["artifact"] is None), "lease does not hold an active slot or a dead parked worker")
            if state == "dead":
                require(r.get("owner") is not None, "owner identity unavailable")
            else:
                require(r.get("owner") is None, "legacy observation does not match lease")
            # A reservation that never bound a host is only provisional. It
            # cannot form a valid orphaned audit row (terminal states require
            # host_id), so release it exactly like an observed failed launch.
            # Walkie 2026-11-16: a dead owner's unbound rework reservation was
            # refused here ("unbound worker") and held a P1 slot for 19 hours.
            if r["state"] == "reserved" and r["host_id"] is None:
                del d["leases"][ident]
                return
            # A submitted result keeps its artifact and stays reviewable; only the
            # execution slot it should no longer hold is released (an orphaned
            # row may not carry an artifact: "unexpected artifact", held a P1
            # slot since 2026-11-11).
            if r["artifact"] is not None:
                r.update(slot=False, usage=0, idle_proof=proof)
                return
            r.update(state="orphaned", slot=False, usage=0, report_hash=None,
                     idle_proof=proof, evidence=proof,
                     terminal={"reason": "orphaned", "observed_at": stamp, "proof": proof})
        return self._change(apply, expected_version)

    def retire_parked(self, ident, *, proof, expected_version, now=None):
        """A parked worker's own zero-write handoff: retire the lease, keep its evidence.

        The fork that asked a question can be told to hand off instead (an exit
        contract, or a workspace it cannot use). Its question already released
        the slot; the handoff then ends the lease as a report-less retirement.
        Only the exact parked state is accepted; a running, submitted or
        artifact-bearing lease keeps its normal paths.
        """
        require(text(proof, 500), "parked handoff proof required")
        stamp = time.time() if now is None else now
        def apply(d):
            r = self._lease(d, ident)
            if r["state"] == "unreported":
                return
            require(r["state"] == "waiting_input" and not r["slot"] and r.get("artifact") is None,
                    "lease is not a parked worker")
            r.update(state="unreported", slot=False, usage=0, report_hash=None,
                     evidence=proof, terminal={"reason": "handoff", "observed_at": stamp, "proof": proof})
        return self._change(apply, expected_version)

    def main_takeover(self, ident, *, proof, expected_version, now=None, recovery_scope=None):
        """Main takes this item's execution: retire the fork lease, keep its workspace.

        The user asked for this path so a blocked or unusable fork does not stop
        the work: main edits directly and the delegation gate stays suspended for
        the item until main records it finished. Only a lease that has not
        produced an artifact can be taken over; a submitted result stays
        reviewable through the normal review path.
        """
        require(text(proof, 500), "main takeover proof required")
        stamp = time.time() if now is None else now
        def apply(d):
            r = self._lease(d, ident)
            if r["state"] == "unreported" and (r.get("terminal") or {}).get("reason") == "main_takeover":
                return
            if recovery_scope is not None:
                require(r["scope"] == recovery_scope and r["state"] in ("unreported", "orphaned")
                        and not r["slot"] and not active_takeover_conflict(d, r),
                        "recovery target changed; diagnose again")
            # A lease that already ended without a result (handoff/orphan) may be
            # taken over too: the fork is gone but the item is unfinished, and
            # main must be able to continue it (Prody 2026-12-02 n169422).
            require(r["state"] in ("reserved", "running", "waiting_input", "unreported", "orphaned")
                    and r.get("artifact") is None, "lease cannot be taken over")
            r.update(state="unreported", slot=False, usage=0, report_hash=None,
                     idle_proof=proof, evidence=r.get("evidence") or proof,
                     terminal={"reason": "main_takeover", "observed_at": stamp, "proof": proof})
        return self._change(apply, expected_version)

    def main_takeover_finish(self, ident, *, proof, expected_version):
        require(text(proof, 500), "main takeover finish proof required")
        def apply(d):
            r = self._lease(d, ident)
            require(r.get("terminal") is not None and r["terminal"]["reason"] == "main_takeover",
                    "lease is not a main takeover")
            r["terminal"] = dict(r["terminal"], reason="main_takeover_done", proof=proof,
                                 observed_at=time.time())
        return self._change(apply, expected_version)

    def main_takeover_release(self, ident, *, proof, expected_version):
        """Return unfinished work to dispatch without claiming completion."""
        require(text(proof, 500), "main takeover release proof required")
        def apply(d):
            r = self._lease(d, ident)
            terminal = r.get("terminal") or {}
            if terminal.get("reason") == "main_takeover_released":
                return
            require(r["state"] == "unreported" and not r["slot"]
                    and r.get("artifact") is None and terminal.get("reason") == "main_takeover",
                    "lease is not an active main takeover; run fork_diagnose")
            r["terminal"] = dict(terminal, reason="main_takeover_released", proof=proof,
                                 observed_at=time.time())
        return self._change(apply, expected_version)

    def wait(self, ident, *, proof, expected_version):
        """Release only the execution slot when a bound worker is waiting.

        A question/blocked wait is not completion: the durable lease, host
        binding and Work item remain recorded so the same worker can later be
        resumed.  The slot can immediately admit another queued candidate.
        """
        require(text(proof, 500), "wait proof required")
        def apply(d):
            r = self._lease(d, ident)
            require(r["state"] == "waiting_input" and r["host_id"] is not None and r["slot"], "not a waiting worker")
            r.update(slot=False, usage=0, idle_proof=proof)
        return self._change(apply, expected_version)

    def report_question(self, ident, *, plan_version, evidence, expected_version):
        """Record a bound worker's question, without admitting new execution."""
        require(integer(plan_version), "plan version")
        require(text(evidence), "question evidence required")
        def apply(d):
            r = self._lease(d, ident)
            if r["plan_version"] != plan_version:
                raise WorkParallelConflict("stale plan version")
            require(r["host_id"] is not None and ((r["state"] == "running" and r["slot"])
                    or (r["state"] == "waiting_input" and not r["slot"])), "worker lease is not active")
            r.update(state="waiting_input", slot=False, usage=0,
                     evidence=evidence, idle_proof=evidence)
        return self._change(apply, expected_version)

    def report_completion(self, ident, *, plan_version, artifact, evidence, expected_version):
        """Atomically submit evidenced output, release the slot, and revoke reporting."""
        require(integer(plan_version), "plan version")
        require(digest(artifact), "artifact SHA256 required")
        require(text(evidence), "completion evidence required")
        def apply(d):
            r = self._lease(d, ident)
            if r["plan_version"] != plan_version:
                raise WorkParallelConflict("stale plan version")
            require(r["host_id"] is not None and ((r["state"] == "running" and r["slot"])
                    or (r["state"] == "waiting_input" and not r["slot"])), "worker lease is not active")
            r.update(state="submitted", slot=False, usage=0, artifact=artifact,
                     evidence=evidence, idle_proof=evidence, report_hash=None)
        return self._change(apply, expected_version)

    def report_handoff(self, ident, *, plan_version, receipt_digest, proof,
                       expected_version, now=None):
        """Atomically terminate a handed-off worker after durable receipt proof."""
        require(integer(plan_version), "plan version")
        require(digest(receipt_digest), "handoff receipt digest required")
        require(text(proof, 500), "handoff proof required")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        evidence = "handoff receipt " + receipt_digest + ": " + proof
        def apply(d):
            r = self._lease(d, ident)
            if r["plan_version"] != plan_version:
                raise WorkParallelConflict("stale plan version")
            require(r["state"] == "running" and r["host_id"] is not None and r["slot"],
                    "worker lease is not active")
            r.update(state="unreported", slot=False, usage=0, artifact=None,
                     evidence=evidence, idle_proof=evidence, report_hash=None,
                     terminal={"reason": "handoff", "observed_at": stamp, "proof": evidence})
        return self._change(apply, expected_version)

    def close_submitted_unreviewed(self, ident, *, scope, plan_version, artifact, evidence,
                                   cleanup_proof, expected_version):
        """Atomically retire an idle result without accepting or publishing its work."""
        require(integer(plan_version) and digest(artifact), "close identity required")
        require(text(evidence) and text(cleanup_proof), "close/retention proof required")
        def apply(d):
            row = self._lease(d, ident)
            require(row["scope"] == scope and row["plan_version"] == plan_version
                    and row["artifact"] == artifact, "stale unreviewed result")
            require(row["role"] in ("worker", "resume") and row["state"] == "submitted"
                    and not row["slot"] and row["idle_proof"] is not None,
                    "unreviewed result is not idle submitted work")
            row.update(state="done", evidence=evidence, cleanup_proof=cleanup_proof, report_hash=None)
            return row
        return self._change(apply, expected_version)

    def main_accept(self, ident, *, plan_version, artifact, evidence, expected_version):
        """Main-session acceptance without minting a reviewer execution lease.

        The submitted artifact and approval version are immutable inputs.  Replays
        after the acceptance commit are idempotent only for the same artifact.
        """
        require(integer(plan_version), "plan version")
        require(digest(artifact), "artifact SHA256 required")
        require(text(evidence), "acceptance evidence required")
        def apply(d):
            worker = self._lease(d, ident)
            if worker["plan_version"] != plan_version:
                raise WorkParallelConflict("stale plan version")
            if worker["state"] in ("accepted", "cleanup_pending", "done"):
                require(worker["artifact"] == artifact, "stale artifact")
                return worker
            require(worker["role"] in ("worker", "resume") and worker["state"] == "submitted"
                    and not worker["slot"] and worker["artifact"] == artifact,
                    "worker result is not pending main acceptance")
            worker.update(state="accepted", evidence=evidence)
            return worker
        return self._change(apply, expected_version)

    def reserve_stranded_recovery(self, ident, replacement_ident, *, owner,
                                  expected_version, now=None, admission_bypass=None,
                                  p0_intent=None, allow_retired_rereserve=False):
        """Fresh workspace recovery for an unavailable result; not a rework attempt.

        It deliberately keeps the predecessor's rework counter, so recovery is
        available after any number of reworks. Frozen lease fields/states are unchanged.
        """
        require(text(replacement_ident, 200), "recovery identity")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        require(admission_bypass in (None, "p0") and
                ((admission_bypass == "p0") == (p0_intent is not None)),
                "P0 bypass requires an exact launch intent")
        def apply(d):
            old = self._lease(d, ident)
            bypass = (_p0_authorization(
                self.path, p0_intent, scope=old["scope"], item_id=old["item_id"],
                continuation="stranded_recovery", predecessor_lease_id=ident)
                if admission_bypass == "p0" else None)
            prior = d["leases"].get(replacement_ident)
            if prior is not None:
                require(prior["role"] == "resume" and prior["scope"] == old["scope"]
                        and prior["item_id"] == old["item_id"] and prior["rework"] == old["rework"],
                        "recovery id collision")
                return replacement_ident
            retired_ok = (
                allow_retired_rereserve
                and old["role"] in ("worker", "resume")
                and old["state"] == "done" and not old["slot"]
                and old.get("cleanup_proof") == "stranded result recovered in a fresh workspace by lease " + replacement_ident
            )
            require(retired_ok or (old["role"] in ("worker", "resume")
                    and old["state"] in ("submitted", "unreported") and not old["slot"]),
                    "stranded result is not recoverable")
            if retired_ok:
                require(not any(
                    a["scope"] == old["scope"] and a["item_id"] == old["item_id"]
                    and a["role"] in ("worker", "resume") and a["state"] in ACTIVE_STATES
                    for a in d["leases"].values()
                ), "item already has an active execution lease")
            p = d["policy"]
            excluded = _p0_active_lease_ids(self.path)
            counts = active_by_priority(d["leases"], excluded_lease_ids=excluded, scope=old["scope"])
            if bypass is None:
                require(p["enabled"] and not p["paused"],
                        "disabled/paused; recovery waits for admission")
                require(counts[old["priority"]] < p["priority_limits"][old["priority"]],
                        "active slot capacity reached; recovery waits for admission")
                total = total_refusal(counts, self.total_limit)
                require(not total, total + "; recovery waits for admission")
            require(not lease_bound_reached(d["leases"]),
                    "lease bound reached (100); P0 waits for a slot" if bypass is not None
                    else "lease bound reached; recovery waits for admission")
            d["leases"][replacement_ident] = dict(
                id=replacement_ident, scope=old["scope"], item_id=old["item_id"],
                priority=old["priority"], created_at=stamp, role="resume", mode="fork",
                plan_version=old["plan_version"], state="reserved", host_id=None, slot=True,
                usage=.05, artifact=None, rework=old["rework"], evidence=None,
                idle_proof=None, cleanup_proof=None,
                dispatch_name=bypass["dispatch_name"] if bypass is not None else None,
                owner=copy.deepcopy(owner), report_hash=None, terminal=None)
            if "review_min" in old:
                d["leases"][replacement_ident]["review_min"] = old["review_min"]
            if bypass is None:
                d["launches"] = [value for value in d["launches"] if stamp - value < 60] + [stamp]
            return replacement_ident
        return self._change(apply, expected_version)

    def retire_stranded(self, ident, replacement_ident, *, proof, expected_version):
        """Retire submitted stranded rows; terminal unreported rows stay audit rows."""
        require(text(proof), "stranded retirement proof")
        def apply(d):
            old = self._lease(d, ident)
            replacement = self._lease(d, replacement_ident)
            require(replacement["scope"] == old["scope"] and replacement["item_id"] == old["item_id"],
                    "invalid stranded replacement")
            if old["state"] == "unreported":
                return old
            if old["state"] == "done":
                return old
            require(old["state"] == "submitted" and old["artifact"] is not None and not old["slot"],
                    "stranded predecessor state")
            old.update(state="done", cleanup_proof=proof, evidence=proof, report_hash=None)
            return old
        return self._change(apply, expected_version)

    def reserve_rework(self, ident, replacement_ident, *, owner,
                       expected_version, now=None, admission_bypass=None,
                       p0_intent=None, allow_retired_rereserve=False):
        """Idempotently reserve a fresh resume generation for a submitted result.

        The old submitted row is the duplicate fence until coordination supersedes
        it.  A deterministic replacement id lets a lost response resume without
        minting a second execution capability.
        """
        require(text(replacement_ident, 200), "rework identity")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        require(admission_bypass in (None, "p0") and
                ((admission_bypass == "p0") == (p0_intent is not None)),
                "P0 bypass requires an exact launch intent")
        def apply(d):
            old = self._lease(d, ident)
            bypass = (_p0_authorization(
                self.path, p0_intent, scope=old["scope"], item_id=old["item_id"],
                continuation="rework", predecessor_lease_id=ident)
                if admission_bypass == "p0" else None)
            prior = d["leases"].get(replacement_ident)
            if prior is not None:
                require(prior["role"] == "resume" and prior["scope"] == old["scope"]
                        and prior["item_id"] == old["item_id"] and prior["rework"] == old["rework"] + 1,
                        "replacement id collision")
                return replacement_ident
            code, refusal = rework_admission(
                d, ident, now=stamp, excluded_lease_ids=_p0_active_lease_ids(self.path),
                allow_retired_rereserve=allow_retired_rereserve,
                replacement_ident=replacement_ident, total_limit=self.total_limit)
            if bypass is not None and code in ("paused", "capacity", "launch_rate"):
                code, refusal = "", ""
            require(not refusal, refusal)
            require(not lease_bound_reached(d["leases"]),
                    "lease bound reached (100); P0 waits for a slot" if bypass is not None else "lease bound")
            history = [value for value in d["launches"] if stamp - value < 60]
            d["leases"][replacement_ident] = dict(
                id=replacement_ident, scope=old["scope"], item_id=old["item_id"],
                priority=old["priority"], created_at=stamp, role="resume", mode="fork",
                plan_version=old["plan_version"], state="reserved", host_id=None, slot=True,
                usage=.05, artifact=None, rework=old["rework"] + 1, evidence=None,
                idle_proof=None, cleanup_proof=None,
                dispatch_name=bypass["dispatch_name"] if bypass is not None else None,
                owner=copy.deepcopy(owner), report_hash=None, terminal=None)
            if "review_min" in old:
                d["leases"][replacement_ident]["review_min"] = old["review_min"]
            if bypass is None:
                d["launches"] = history + [stamp]
            return replacement_ident
        return self._change(apply, expected_version)

    def retire_reworked(self, ident, replacement_ident, *, proof, expected_version):
        """Close the prior execution row after its owned workspace was rebound."""
        require(text(replacement_ident, 200) and text(proof), "rework retirement proof")
        def apply(d):
            old = self._lease(d, ident)
            replacement = self._lease(d, replacement_ident)
            require(replacement["role"] == "resume" and replacement["scope"] == old["scope"]
                    and replacement["item_id"] == old["item_id"], "invalid rework replacement")
            if old["state"] == "done":
                require(old["cleanup_proof"] == proof, "rework proof changed")
                return old
            require(old["state"] == "submitted" and not old["slot"], "old result is not submitted")
            old.update(state="done", cleanup_proof=proof, evidence=proof, report_hash=None)
            return old
        return self._change(apply, expected_version)

    def name_reserved_resume(self, ident, dispatch_name, *, expected_version):
        """Persist the exact native launch name before spawn (existing optional field).

        The finalization launch-intent ledger is the fence; this copy lets any
        process reconcile an unknown spawn by exact durable name.
        """
        require(text(dispatch_name, 200), "dispatch name")
        def apply(d):
            row = self._lease(d, ident)
            require(row["role"] == "resume" and row["state"] == "reserved"
                    and row["host_id"] is None and row["slot"], "replacement is no longer dispatchable")
            row["dispatch_name"] = dispatch_name
            return row
        return self._change(apply, expected_version)

    def rotate_reserved_capability(self, ident, report_hash, *, expected_version):
        """Host-only pre-spawn capability issuance for a reserved replacement."""
        require(digest(report_hash), "worker capability hash")
        def apply(d):
            row = self._lease(d, ident)
            require(row["role"] == "resume" and row["state"] == "reserved"
                    and row["host_id"] is None and row["slot"],
                    "replacement is no longer dispatchable")
            row["report_hash"] = report_hash
            return row
        return self._change(apply, expected_version)

    def set_p0_reserved_capability(self, ident, report_hash, dispatch_name, *,
                                   p0_intent, expected_version):
        """Pin one deterministic capability under an exact sidecar intent fence."""
        require(digest(report_hash) and type(dispatch_name) is str
                and dispatch_name.startswith("work-p0-") and len(dispatch_name) == 40,
                "P0 capability identity")
        def apply(d):
            row = self._lease(d, ident)
            intent = WorkParallelP0Store.beside(self.path).exact_intent(
                p0_intent, states={"reserved"})
            require(intent["lease_id"] == ident and intent["scope"] == row["scope"]
                    and intent["item_id"] == row["item_id"]
                    and intent["dispatch_name"] == dispatch_name,
                    "P0 capability intent mismatch")
            require(row["state"] == "reserved" and row["host_id"] is None and row["slot"]
                    and row.get("dispatch_name") == dispatch_name,
                    "P0 reservation is no longer dispatchable")
            require(row.get("report_hash") in (None, report_hash),
                    "P0 capability is already pinned differently")
            row["report_hash"] = report_hash
            return row
        from .work_parallel_p0 import WorkParallelP0Store
        return self._change(apply, expected_version)

    def finalize_accepted(self, ident, *, plan_version, artifact, evidence,
                          cleanup_proof, expected_version):
        """Retire a main-accepted slot-free row with explicit retention proof."""
        require(integer(plan_version) and digest(artifact), "finalization identity")
        require(text(evidence) and text(cleanup_proof), "finalization proof")
        def apply(d):
            row = self._lease(d, ident)
            if row["state"] == "done":
                require(row["artifact"] == artifact, "stale artifact")
                return row
            require(row["plan_version"] == plan_version and row["artifact"] == artifact,
                    "stale accepted result")
            require(row["state"] in ("accepted", "cleanup_pending") and not row["slot"]
                    and row["idle_proof"] is not None, "accepted result is not idle")
            row.update(state="done", evidence=evidence, cleanup_proof=cleanup_proof,
                       report_hash=None)
            return row
        return self._change(apply, expected_version)

    def accept_with_reviewer(self, ident, reviewer_ident, *, plan_version, artifact,
                             evidence, expected_version):
        """Accept one worker result and atomically retire its consumed reviewer.

        Reviewer forks are read-only.  Their structured review receipt is the
        deliverable; after consumption the reviewer lease is terminal with an
        explicit retained-workspace proof, so it cannot block item completion or
        replacement review forever.
        """
        require(integer(plan_version), "plan version")
        require(digest(artifact), "artifact SHA256 required")
        require(text(evidence), "acceptance evidence required")
        def apply(d):
            worker = self._lease(d, ident)
            reviewer = self._lease(d, reviewer_ident)
            require(worker["plan_version"] == plan_version and reviewer["plan_version"] == plan_version,
                    "stale plan version")
            require(worker["state"] == "reviewing" and worker["artifact"] == artifact,
                    "worker is not reviewable")
            require(reviewer["role"] == "reviewer" and reviewer["scope"] == worker["scope"]
                    and reviewer["item_id"] == worker["item_id"]
                    and reviewer["host_id"] != worker["host_id"] and reviewer["state"] == "submitted",
                    "independent reviewer result required before acceptance")
            worker.update(state="accepted", evidence=evidence)
            proof = "review receipt consumed: " + evidence
            reviewer.update(state="done", slot=False, usage=0, report_hash=None,
                            evidence=proof, idle_proof=proof,
                            cleanup_proof="reviewer workspace retained after read-only review")
        return self._change(apply, expected_version)

    def reacquire(self, ident, *, expected_version, admission_bypass=None,
                  p0_send=None, owner=None, recovery_attempt_id=None):
        """Reclaim a slot for the same waiting lease before resuming it."""
        require(admission_bypass in (None, "p0") and
                ((admission_bypass == "p0") == (p0_send is not None)),
                "P0 bypass requires an exact reacquire send")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        def apply(d):
            p = d["policy"]
            r = self._lease(d, ident)
            require(r["state"] == "waiting_input" and r["host_id"] is not None and not r["slot"],
                    "not a slot-released wait")
            if admission_bypass == "p0":
                from .work_parallel_p0 import WorkParallelP0Store
                bypass = WorkParallelP0Store.beside(self.path).exact_send(
                    p0_send, states={"prepared"})
                require(bypass["lease_id"] == ident and bypass["scope"] == r["scope"]
                        and bypass["item_id"] == r["item_id"]
                        and bypass["host_id"] == r["host_id"]
                        and bypass["native_name"] == (r.get("agent_name") or r.get("dispatch_name"))
                        and bypass["slot_before_version"] == expected_version,
                        "P0 reacquire send identity changed")
            else:
                bypass = None
            counts = active_by_priority(
                d["leases"], excluded_lease_ids=_p0_active_lease_ids(self.path), scope=r["scope"])
            if bypass is None:
                require(p["enabled"] and not p["paused"], "disabled/paused")
                require(counts[r["priority"]] < p["priority_limits"][r["priority"]],
                        f"active slot capacity reached for {r['priority']}; item remains waiting")
                total = total_refusal(counts, self.total_limit)
                require(not total, total + "; item remains waiting")
            require(not lease_bound_reached(d["leases"]),
                    "lease bound reached (100); P0 waits for a slot" if bypass is not None else "lease bound")
            require(recovery_attempt_id is None or (bypass is None and digest(recovery_attempt_id)),
                    "invalid recovery slot identity")
            r.update(slot=True, idle_proof=(f"recovery-slot:{recovery_attempt_id}:{expected_version + 1}"
                                           if recovery_attempt_id is not None else None))
            if owner is not None:
                r["owner"] = copy.deepcopy(owner)
        return self._change(apply, expected_version)

    def revive_orphaned(self, ident, *, owner, report_hash, expected_version):
        """Resume a restart-orphaned fork on its own lease: same host id, name and workspace.

        Admission is the same as a parked worker's reacquire: the policy must be
        on and the priority below its cap. The fork's earlier capability was
        revoked by the orphan release, so a new one (``report_hash``) is bound.
        """
        require(digest(report_hash), "report hash")
        require(owner is None or (fields(owner, "session_pid identity") and integer(owner["session_pid"], 1)
                and (owner["identity"] is None or type(owner["identity"]) is str)), "owner identity")
        def apply(d):
            p = d["policy"]
            r = self._lease(d, ident)
            require(restart_revivable(d, r), "lease is not a restart-orphaned fork its conversation can resume")
            counts = active_by_priority(d["leases"], excluded_lease_ids=_p0_active_lease_ids(self.path),
                                        scope=r["scope"])
            require(p["enabled"] and not p["paused"], "disabled/paused")
            require(counts[r["priority"]] < p["priority_limits"][r["priority"]],
                    f"active slot capacity reached for {r['priority']}; the fork resumes when a slot frees")
            total = total_refusal(counts, self.total_limit)
            require(not total, total + "; the fork resumes when a slot frees")
            require(not lease_bound_reached(d["leases"]), "lease bound")
            r.update(state="running", slot=True, usage=0, idle_proof=None, evidence=None, terminal=None,
                     report_hash=report_hash, owner=copy.deepcopy(owner))
        return self._change(apply, expected_version)

    def end_revival(self, ident, *, proof, expected_version, now=None):
        """The host could not resume a restart-orphaned fork: end it for good.

        An orphan still awaiting revival is ended with another proof, so the item
        is dispatched afresh. A revived lease the host could not reach releases
        its slot again the same way.
        """
        require(text(proof, 500) and proof != SWEEP_RESUMABLE_PROOF, "revival end proof required")
        stamp = time.time() if now is None else now
        require(number(stamp, 1e15), "clock")
        def apply(d):
            r = self._lease(d, ident)
            terminal = r.get("terminal") or {}
            if r["state"] == "orphaned" and terminal.get("proof") == proof:
                return
            require((r["state"] == "orphaned" and restart_revivable(d, r))
                    or (r["state"] == "running" and r["slot"] and r["host_id"] and r["artifact"] is None),
                    "lease is neither awaiting revival nor a revived fork")
            r.update(state="orphaned", slot=False, usage=0, report_hash=None, idle_proof=proof, evidence=proof,
                     terminal={"reason": "orphaned", "observed_at": stamp, "proof": proof})
        return self._change(apply, expected_version)

    def rollback_p0_reacquire(self, ident, *, p0_send, expected_version):
        """Undo only the exact P0 slot acquisition represented by one send child."""
        require(type(p0_send) is dict, "P0 rollback requires exact send")
        def apply(d):
            from .work_parallel_p0 import WorkParallelP0Store
            send = WorkParallelP0Store.beside(self.path).exact_send(
                p0_send, states={"slot_acquired", "uncertain"})
            row = self._lease(d, ident)
            require(send["lease_id"] == ident and send["slot_after_version"] == expected_version
                    and row["state"] == "waiting_input" and row["slot"] is True
                    and row["host_id"] == send["host_id"]
                    and (row.get("agent_name") or row.get("dispatch_name")) == send["native_name"],
                    "P0 reacquire rollback identity changed")
            row.update(slot=False, idle_proof="waiting")
            return row
        return self._change(apply, expected_version)

    def transition(self, ident, target, *, plan_version, expected_version, artifact=None, evidence=None, cleanup_proof=None, cleanup_action=None):
        """submitted->verifying->reviewing->accepted->cleanup_pending->done.
        verifying/reviewing->running requests bounded rework. Each transition
        requires evidence, matching plan version, and exact submitted artifact.
        done requires separate idle reconciliation plus cleanup proof. No deletion.
        """
        require(integer(plan_version), "plan version")
        def apply(d):
            r = self._lease(d, ident)
            if r["plan_version"] != plan_version:
                raise WorkParallelConflict("stale plan version")
            edges = dict(running={"submitted", "waiting_input"}, waiting_input={"running"},
                submitted={"verifying"}, verifying={"reviewing", "running"}, reviewing={"accepted", "running"},
                accepted={"cleanup_pending"}, cleanup_pending={"done"})
            require(type(target) is str and target in edges.get(r["state"], set()), "transition")
            if target in ("submitted", "running"):
                # Entering running includes the waiting_input -> running resume;
                # a slot-released wait must first pass through reacquire().
                require(r["slot"] and r["host_id"] is not None, "no active slot")
            elif target == "waiting_input":
                # A running worker may report a question before its slot is
                # released by the authenticated wait observation.
                require(r["host_id"] is not None, "no bound worker")
            require(text(evidence), "transition evidence")
            if target == "submitted":
                require(digest(artifact), "artifact SHA256 required")
                r["artifact"] = artifact
                r["report_hash"] = None
            elif r["artifact"] is not None and artifact != r["artifact"]:
                raise WorkParallelConflict("stale artifact")
            if target == "running" and r["state"] in ("verifying", "reviewing"):
                r.update(rework=r["rework"] + 1, artifact=None)
            if target == "done":
                require(not r["slot"] and r["idle_proof"] is not None and text(cleanup_proof), "cleanup/idle proofs required")
                r["cleanup_proof"] = cleanup_proof
            r.update(state=target, evidence=evidence)
            # Validate the proposed transition under the CAS lock before filesystem effects.
            validate(d)
            if cleanup_action is not None:
                require(target == "cleanup_pending" and not r["slot"], "cleanup requires idle lease")
                r["evidence"] = json.dumps(cleanup_action())
        return self._change(apply, expected_version)
