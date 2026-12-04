"""Evidence-based recovery of an exact Work execution lease."""
from .work_parallel import WorkParallelConflict, require, text


def recovery_action(document, lease, run):
    exit_kind = (run.get("exit") or {}).get("kind")
    if (lease.get("terminal") or {}).get("reason") == "main_takeover":
        return {"state": "already_taken_over"}
    if lease["state"] == "submitted" and lease.get("artifact") and exit_kind == "completion":
        return {"state": "available", "event": "recover_submitted_review"}
    if (lease["state"] in ("unreported", "orphaned") and not lease.get("slot")
            and lease.get("artifact") is None and exit_kind != "completion"
            and run.get("native_status") in ("idle", "completed", "failed", "killed")):
        from .work_parallel import active_takeover_conflict
        if not active_takeover_conflict(document, lease):
            return {"state": "available", "event": "recover_ended_fork", "expected_version": document["version"]}
    return {"state": "unavailable", "reason": "not a recoverable ended lease; inspect current evidence"}


def take_over(store, coord, identity, lease_id, reason, *, expected_version=None, recovery=False):
    require(text(reason, 2000) and reason.strip(), "takeover reason required")
    require(text(lease_id, 200), "exact lease_id required")
    d = store.read()
    lease = d["leases"].get(lease_id)
    require(lease is not None and lease["scope"] == identity, "takeover lease is not this conversation's")
    pinned = recovery
    cstate = coord.read()
    run_row = cstate["runs"].get(lease_id) or {}
    if pinned:
        require(type(expected_version) is int and expected_version >= 0, "expected ledger version required")
        action = recovery_action(d, lease, run_row)
        if action["state"] == "already_taken_over":
            return {"lease_id": lease_id, "item_id": lease["item_id"], "state": "main_takeover",
                    "takeover": "active", "version": d["version"], "replayed": True}
        if d["version"] != expected_version:
            raise WorkParallelConflict("Work ledger changed; diagnose again")
        require(action.get("event") == "recover_ended_fork", "lease cannot be recovered by takeover; diagnose again")
    workspace = None
    if lease.get("workspace") is not None and run_row.get("generation") is not None:
        from .work_parallel_workspace import WorkspaceError, salvage_observe
        try:
            observed = salvage_observe(lease["workspace"]["repo"], lease["id"],
                                       generation=str(run_row["generation"]), terminal=True,
                                       slot=False, config_dir=None)
            workspace = {"path": observed["path"], "branch": observed["branch"],
                         "head": observed["head"], "dirty": observed["dirty"],
                         "changed_files": observed["changed_files"],
                         "diff_stat": observed["diff_stat"] or "no tracked diff"}
        except WorkspaceError:
            workspace = None
    elif lease.get("workspace") is not None:
        binding = lease["workspace"]
        workspace = {"path": binding["path"], "branch": binding["branch"],
                     "head": binding["head"], "dirty": False, "changed_files": [],
                     "diff_stat": "workspace as recorded; main takes it over"}
    detail = {"done": [], "remaining": list((run_row.get("assigned_todos") or [lease["item_id"]])[:32]),
              "blockers": [reason], "workspace": workspace,
              "next_step": "Main executes this item directly in the recorded workspace; "
                           "fork delegation is suspended for the item until main records it finished."}
    # Pinned recovery records the proof in the same transaction as the lease.
    # Do not replace the original exit receipt before a CAS that can lose.
    receipt = None
    if not pinned:
        _, receipt = coord.persist_receipt(lease_id, "main_takeover", detail,
                                           expected_version=cstate["version"])
    d, _ = store.main_takeover(lease_id, proof=f"main takeover: {reason}"[:500],
                               expected_version=d["version"], recovery_scope=identity if pinned else None)
    return {"lease_id": lease_id, "item_id": lease["item_id"],
            **({"receipt_digest": receipt} if receipt is not None else {}),
            "takeover": "active", "state": "main_takeover", "version": d["version"], "workspace": workspace}
