"""When each Work fork was dispatched, when it was due to start and when it started.

User requirement 2026-12-10: once a dispatched fork's priority start delay
(work_fork_start_delay) applies, the Work board records the fork's real start
time so it can be looked up and traced later. Every Work item node keeps the
newest ``MAX_RECORDS`` records in ``fork_starts``, one per lease:

- ``dispatched_at``: the slot was reserved (the router returned the lease)
- ``start_delay_seconds`` and ``scheduled_at``: the priority's delay and the
  time the fork was due to start
- ``started_at``: the native fork was launched and bound to the lease
- ``released_at``: the reservation was given back before any fork started

A record is a host fact, not a plan change: it is written with the board
store's ``host_fact`` transaction, which keeps the board version, so main's
next ``expected_version`` and every approval stay valid. Writing a record never
blocks a dispatch, a launch or a release; a failure is logged and dropped.
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable

FIELD = "fork_starts"
MAX_RECORDS = 8
PRIORITIES = ("P0", "P1", "P2", "P3", "P4", "P5")
ROLES = ("worker", "resume", "reviewer")
_TIMES = ("dispatched_at", "scheduled_at", "started_at", "released_at")


def _time(value: Any) -> float | None:
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        return float(value)
    return None


def normalize(value: Any) -> list[dict[str, Any]]:
    """The stored records that are well formed, newest last; anything else is dropped."""
    if not isinstance(value, list):
        return []
    rows = []
    for row in value[-MAX_RECORDS:]:
        if not isinstance(row, dict):
            continue
        lease_id = row.get("lease_id")
        if not isinstance(lease_id, str) or not 0 < len(lease_id) <= 200:
            continue
        dispatched = _time(row.get("dispatched_at"))
        if dispatched is None:
            continue
        delay = row.get("start_delay_seconds")
        clean = {
            "lease_id": lease_id,
            "priority": row.get("priority") if row.get("priority") in PRIORITIES else "",
            "role": row.get("role") if row.get("role") in ROLES else "worker",
            "start_delay_seconds": delay if type(delay) is int and delay >= 0 else 0,
        }
        for key in _TIMES:
            clean[key] = _time(row.get(key))
        clean["dispatched_at"] = dispatched
        rows.append(clean)
    return rows


def _write(board_store: Any, item_id: str, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]] | None],
           log: Callable[[str, str], Any] | None) -> bool:
    """Apply ``change`` to the item's records in one host-fact transaction.

    ``item_id`` is the lease's own item id, the node's generated id (never an
    alias), so it is matched exactly. An unknown item records nothing.
    """

    def mutate(doc: dict[str, Any]) -> bool:
        node = next((row for row in doc.get("nodes", []) if row.get("id") == item_id), None)
        if node is None:
            return False
        updated = change(normalize(node.get(FIELD)))
        if updated is None:
            return False
        node[FIELD] = normalize(updated)
        return True

    try:
        _, written = board_store.transaction(mutate, host_fact=True)
        return bool(written)
    except Exception as error:  # noqa: BLE001 - a trace never blocks Work
        if log is not None:
            try:
                log("WARN", f"work_fork_start_trace_failed item={item_id} error={type(error).__name__}")
            except Exception:  # noqa: BLE001
                pass
        return False


def record_dispatch(board_store: Any, assignment: dict[str, Any], *, now: float | None = None,
                    log: Callable[[str, str], Any] | None = None) -> bool:
    """The router reserved a slot and returned this assignment (with its start delay)."""
    lease_id, item_id = assignment.get("lease_id"), assignment.get("item_id")
    if not isinstance(lease_id, str) or not lease_id or not isinstance(item_id, str) or not item_id:
        return False
    stamp = time.time() if now is None else float(now)
    delay = assignment.get("start_delay_seconds")
    delay = delay if type(delay) is int and delay >= 0 else 0
    priority = "P0" if assignment.get("effective_priority") == "P0" else assignment.get("priority")

    def change(rows: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        if any(row["lease_id"] == lease_id and row["started_at"] is None and row["released_at"] is None
               for row in rows):
            # A replayed reservation of a lease that has not started keeps its first record.
            return None
        return [*rows, {"lease_id": lease_id, "priority": priority, "role": assignment.get("role"),
                        "start_delay_seconds": delay, "dispatched_at": stamp,
                        "scheduled_at": stamp + delay, "started_at": None, "released_at": None}]

    return _write(board_store, item_id, change, log)


def _mark(board_store: Any, item_id: str, lease_id: str, key: str, now: float | None,
          log: Callable[[str, str], Any] | None) -> bool:
    stamp = time.time() if now is None else float(now)

    def change(rows: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        open_rows = [row for row in rows if row["lease_id"] == lease_id
                     and row["started_at"] is None and row["released_at"] is None]
        if not open_rows:
            return None
        open_rows[-1][key] = stamp
        return rows

    return _write(board_store, item_id, change, log)


def record_start(board_store: Any, item_id: str, lease_id: str, *, now: float | None = None,
                 log: Callable[[str, str], Any] | None = None) -> bool:
    """The native fork was launched and bound to the lease: its real start time."""
    return _mark(board_store, item_id, lease_id, "started_at", now, log)


def record_release(board_store: Any, item_id: str, lease_id: str, *, now: float | None = None,
                   log: Callable[[str, str], Any] | None = None) -> bool:
    """The reservation went back before any fork started."""
    return _mark(board_store, item_id, lease_id, "released_at", now, log)


def _clock(value: float | None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(value)) if value else ""


def describe(row: dict[str, Any]) -> str:
    """One line for text views: lease, priority, dispatch, scheduled and real start."""
    parts = [f"lease {row['lease_id'][:12]}", row.get("priority") or "unranked",
             f"dispatched {_clock(row['dispatched_at'])}",
             f"delay {row['start_delay_seconds']} s → due {_clock(row['scheduled_at'])}"]
    if row.get("started_at"):
        late = int(round(row["started_at"] - row["dispatched_at"]))
        parts.append(f"started {_clock(row['started_at'])} ({late} s after dispatch)")
    elif row.get("released_at"):
        parts.append(f"released {_clock(row['released_at'])} without starting")
    else:
        parts.append("not started yet")
    return " · ".join(parts)
