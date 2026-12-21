"""Evidence-based recovery of an exact Work execution lease."""
from .work_parallel import WorkParallelConflict, require, text


def prepare_parked_workspace(store, coord, identity, lease_id, expected_version):
    """Prepare a workspace without pretending to relocate a native fork."""
    from .work_parallel_workspace import assignment_repo, prepare

    document = store.read()
    if type(expected_version) is not int or document["version"] != expected_version:
        raise WorkParallelConflict("Work ledger changed; run fork_diagnose again")
    lease = document["leases"].get(lease_id)
    require(lease is not None and lease["scope"] == identity and lease["state"] == "waiting_input"
            and not lease["slot"] and lease.get("workspace") is None,
            "Expected an owned unassigned parked fork; run fork_diagnose again")
    run = coord.read()["runs"].get(lease_id, {})
    require(run.get("agent_id") == lease["host_id"] and run.get("native_status") == "idle"
            and (run.get("exit") or {}).get("kind") == "question",
            "Exact idle fork and question receipt required; run fork_diagnose again")
    repo = assignment_repo(document["leases"], lease, None)
    require(repo, "No unique recorded repository for this item; confirm its repository before dispatch")
    from .work_ledger_location import device_dir
    workspace = prepare(repo, lease_id, config_dir=device_dir(store.path))
    return {"state": "workspace_prepared", "lease_id": lease_id, "path": workspace["path"],
            "bound": False, "cwd_changed": False,
            "next": _workspace_takeover(lease_id)}


def _workspace_takeover(lease_id):
    return {"event": "main_takeover", "lease_id": lease_id,
            "reason": "Parked fork has no assigned workspace; take over the unfinished item."}


def parked_workspace_recovery(document, lease, run):
    """Explain the distinction between a Work binding and native process cwd."""
    if lease.get("workspace") is not None:
        return None
    from .work_parallel_workspace import assignment_repo
    repo = assignment_repo(document["leases"], lease, None)
    return {
        "state": "unassigned", "repository_candidate": repo,
        "same_fork_binding_supported": False,
        **({"prepare": {"event": "prepare_parked_workspace", "lease_id": lease["id"],
                        "expected_version": document["version"]}}
           if repo and not lease["slot"] and run.get("native_status") == "idle" else {}),
        "instruction": ("Do not clear a workspace-dependent wait until a usable path is verified. "
                        "An unassigned lease cannot change its original native cwd through SendMessage."),
        "fallback": _workspace_takeover(lease["id"]),
    }


def release_to_dispatch(store, lease, reason, version):
    document, _ = store.main_takeover_release(lease["id"], proof=reason[:500], expected_version=version)
    return {"lease_id": lease["id"], "item_id": lease["item_id"], "state": "released",
            "version": document["version"], "completed": False, "next": "work_parallel_run"}


def recovery_action(document, lease, run):
    exit_kind = (run.get("exit") or {}).get("kind")
    if (lease.get("terminal") or {}).get("reason") == "main_takeover":
        return {"state": "already_taken_over", "release_to_dispatch": {
            "event": "main_takeover_release", "lease_id": lease["id"],
            "expected_version": document["version"],
            "reason": "Return unfinished main takeover to fork dispatch"}}
    if lease["state"] == "submitted" and lease.get("artifact") and exit_kind == "completion":
        return {"state": "available", "event": "recover_submitted_review"}
    if (lease["state"] in ("unreported", "orphaned") and not lease.get("slot")
            and lease.get("artifact") is None and exit_kind != "completion"
            and run.get("native_status") in ("idle", "completed", "failed", "killed")):
        from .work_parallel import active_takeover_conflict
        if not active_takeover_conflict(document, lease):
            return {"state": "available", "event": "recover_ended_fork", "expected_version": document["version"]}
    if (lease["state"] == "running" and lease.get("artifact") is None
            and run.get("native_status") in ("failed", "killed", "completed", "idle")):
        # Native termination need not have been followed by ledger settlement.
        # The explicit main takeover already supports running leases; advertise
        # that actionable path rather than making main repeat diagnosis forever.
        return {"state": "available", "event": "main_takeover", "expected_version": document["version"],
                "reason": "Native fork ended; ledger settlement is incomplete. Preserve its workspace and continue in main.",
                "resume": {"tool": "SendMessage", "to": lease.get("host_id"),
                           "message": "Resume only your original Work assignment and report its result."}}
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
                    "takeover": "active", "version": d["version"], "replayed": True,
                    "host_id": lease.get("host_id")}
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
                         "diff_stat": (observed["diff_stat"] or "no tracked diff")[:2000]}
        except WorkspaceError:
            workspace = None
    elif lease.get("workspace") is not None:
        binding = lease["workspace"]
        workspace = {"path": binding["path"], "branch": binding["branch"],
                     "head": binding["head"], "dirty": False, "changed_files": [],
                     "diff_stat": "workspace as recorded; main takes it over"}
    # The lease id keeps the body (and so its receipt digest) distinct when two
    # leases of one item without a workspace are taken over for the same reason
    # (Test1 2026-12-19 n427: receipts are keyed by the body digest).
    detail = {"done": [], "remaining": list((run_row.get("assigned_todos") or [lease["item_id"]])[:32]),
              "blockers": [reason], "workspace": workspace,
              "next_step": "Main executes this item directly in the recorded workspace; "
                           "fork delegation is suspended for the item until main records it finished. "
                           "Taken over from lease " + lease_id + "."}
    # Pinned recovery records the proof in the same transaction as the lease.
    # Do not replace the original exit receipt before a CAS that can lose.
    receipt = None
    if not pinned:
        _, receipt = coord.persist_receipt(lease_id, "main_takeover", detail,
                                           expected_version=cstate["version"])
    d, _ = store.main_takeover(lease_id, proof=f"main takeover: {reason}"[:500],
                               expected_version=d["version"], recovery_scope=identity if pinned else None)
    # host_id names the bound native fork so the main host stops it: taking an
    # item over ends its fork (user 2026-12-18, Test1 n294).
    return {"lease_id": lease_id, "item_id": lease["item_id"],
            **({"receipt_digest": receipt} if receipt is not None else {}),
            "takeover": "active", "state": "main_takeover", "version": d["version"], "workspace": workspace,
            "host_id": lease.get("host_id")}
