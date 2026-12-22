"""Leases an earlier conversation of the same Work board still records.

Claude Code can continue a conversation under a new id (a parked background
session). The board follows that continuation; leases are keyed by the exact
conversation id, so the new one read ``leases: {}`` and its forks' worktrees
were invisible (Prody 2026-12-22). This is a read-only view: nothing is moved,
claimed or refused here, and the predecessor's forks are not resumable.
"""
from __future__ import annotations

from typing import Any

from .work_parallel import ACTIVE_STATES, restart_revivable

LIMIT = 16


def lineage_leases(document: dict[str, Any], board_store: Any, identity: str,
                   board: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    scopes_of = getattr(board_store, "lineage_scopes", None)
    if scopes_of is None:
        return []
    others = set(scopes_of()) - {identity}
    if not others:
        return []
    finished = {node.get("id") for node in (board or {}).get("nodes", []) if node.get("status") == "done"}
    finished |= {lease["item_id"] for lease in document["leases"].values()
                 if lease["scope"] == identity and lease["state"] == "done"}
    rows = []
    for ident, lease in sorted(document["leases"].items()):
        if (lease["scope"] not in others or lease["item_id"] in finished
                or lease["role"] not in ("worker", "resume")
                or not (lease["state"] in ACTIVE_STATES or restart_revivable(document, lease))):
            continue
        workspace = lease.get("workspace") if isinstance(lease.get("workspace"), dict) else {}
        rows.append({"lease_id": ident, "item_id": lease["item_id"], "priority": lease["priority"],
                     "state": lease["state"], "conversation": lease["scope"],
                     "workspace": workspace.get("path"), "branch": workspace.get("branch")})
    return rows[:LIMIT]


__all__ = ["lineage_leases"]
