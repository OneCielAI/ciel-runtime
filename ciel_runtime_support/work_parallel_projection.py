"""Public and host views of the Work execution ledger."""
from __future__ import annotations

import copy
import time
from pathlib import Path

from .work_parallel import WorkParallelConflict, WorkParallelError, active_by_priority

def _item_details(board):
    """Item display metadata from the board: id -> title/ref/goal/path.

    Titles are display data only; they never influence admission or identity.
    A stale or unreadable board yields no details rather than failing status.
    """

    details = {}
    try:
        nodes = {n["id"]: n for n in board["nodes"]}
    except (TypeError, KeyError):
        return details
    for node_id, node in nodes.items():
        chain = []
        current = node
        seen = set()
        while isinstance(current, dict) and current.get("id") not in seen:
            seen.add(current.get("id"))
            chain.append(current)
            parent = current.get("parent_id")
            current = nodes.get(parent) if parent is not None else None
        chain.reverse()
        titles = [str(n.get("title") or "") for n in chain]
        details[node_id] = {
            "item_title": titles[-1] if titles else "",
            "item_ref": str(node.get("ref") or ""),
            "goal_id": str(chain[0].get("id") or "") if chain else "",
            "goal_title": titles[0] if titles else "",
            "item_path": titles,
            "item_note": str(node.get("note") or ""),
        }
        # The SOW reference that covers the item (its own or an ancestor's),
        # for the fork's assignment and main's review. A reference only.
        sow = _item_sow(chain)
        if sow is not None:
            details[node_id]["item_sow"] = sow
    return details


def _item_sow(chain):
    """The nearest SOW reference on the item's path (leaf first), or None."""
    for node in reversed(chain):
        sow = node.get("sow") if isinstance(node.get("sow"), dict) else {}
        if sow.get("path"):
            return {"path": _clip(sow["path"], 1024), "item_id": str(node.get("id") or "")}
    return None


def _sow_revision_fields(item, memo):
    """``item_sow`` (object or None) and ``item_sow_revision`` (always a string).

    The host compares the revision of a running fork's effective SOW reference
    (inherited path + file content) to notify it of a change. Advisory only:
    a missing or unreadable file has its own revision and never blocks.
    ``memo`` holds one projection's reads, so each file is hashed once per
    snapshot and never reused across snapshots.
    """
    reference = item.get("item_sow")
    key = None if not reference else (reference["path"], reference["item_id"])
    if key not in memo:
        from .work_sow_revision import reference_projection
        memo[key] = reference_projection(reference)
    return copy.deepcopy(memo[key])


def _clip(value, limit):
    value = str(value or "")
    return value if len(value) <= limit else value[:limit - 1] + "…"


EVIDENCE_GROUPS = ("confirmed", "waiting", "reservation", "uncertain", "validating", "ended", "legacy_reviewer")
# A reviewer lease minted by 4eebfdc/5c91ea8 is never current work: it is shown
# in its own group until a legacy accept consumes it (then it is ended).
GROUP_LABELS = {"legacy_reviewer": "Legacy reviewer (57dbfb3, read-only, draining)"}
MODEL_LEASE_LIMIT = 24
# Report contracts this router accepts, advertised in every parallel status.
# gate_checker: work_side_gate_check carries the one gate checker (poll,
# instructions, rounds, report pages); the mod observes only such a router.
# restart_revival: work_parallel_event revive_orphaned / revive_end (kimbob 2026-12-08).
# gate_resume: a gate poll takes host_start (a new host process's first poll;
# its epochs count from zero). An older router would read a restarted host's
# epochs as activity and drop main's instructions (Ganti 2026-12-09).
# wait_check: release_hint accepts the versioned typed check (work_wait_checks,
# 2026-12-11); an older router refuses the extra key (exact field set).
# launch_preflight: a delayed fork re-checks its board item right before spawn
# (Walkie 2026-12-15 n3524 started 78 s after main completed it); an older
# router has no such event, so the mod calls it only when advertised.
PARALLEL_CAPABILITIES = ("question_wait", "execute_root", "durable_recovery_attempt", "gate_checker",
                         "restart_revival", "gate_resume", "wait_check", "launch_preflight")
MODEL_ENDED_LIMIT = 8
MODEL_TEXT_LIMIT = 180
MAX_ENDED_REVIEWS = 20

EVIDENCE_RULE = ("A fork counts as processing only when the native agent list showed it pending or running "
                 "within the last 30 seconds. A reserved slot, a running lease state or a bound host id alone "
                 "is not evidence. The main session is the coordinator and is never a fork; side actors are "
                 "counted separately.")


def _unbound_rework_replacements(store, identity, finalization, stranded):
    """Replacement lease ids whose launch name is host-only until bound."""
    try:
        reviews = finalization(store).read()["reviews"].values()
    except Exception:
        # Unknown launch state fails closed: hide every resume lease's name.
        try:
            leases = store.read()["leases"]
        except Exception:
            return frozenset()
        return frozenset(key for key, lease in leases.items()
                         if lease.get("scope") == identity and lease.get("role") == "resume")
    hidden = {row["replacement_lease_id"] for row in reviews
              if row["scope"] == identity and row["decision"] == "rework"
              and row["replacement_lease_id"] is not None and row["launch"]["state"] != "bound"}
    try:
        hidden |= {row["replacement_lease_id"] for row in stranded(store).read()["rows"].values()
                   if row["scope"] == identity and row["replacement_lease_id"] is not None
                   and row["launch"]["state"] != "bound"}
    except Exception:
        leases = store.read()["leases"]
        hidden |= {key for key, lease in leases.items()
                   if lease.get("scope") == identity and lease.get("role") == "resume"}
    return frozenset(hidden)


def _fork_projection(store, identity, leases, details, hidden=frozenset(), *, host_view=True, native_evidence):
    """Evidence-classified, allow-listed view of this conversation's leases.

    Only ids, titles, priorities, states, a fixed native status word and
    timestamps leave the host: never owner pids, workspaces, proofs, tokens
    or anything a fork wrote.
    """
    from .work_parallel_native import FRESH_SECONDS, classify
    try:
        evidence = native_evidence(store).read(served_scope=identity)
        available = True
    except Exception:
        evidence, available = {"version": None, "records": {}, "scans": {}}, False
    now = time.time()
    groups = {name: [] for name in EVIDENCE_GROUPS}
    # A P0 lease keeps the goal's canonical priority (P1); P0 lives in the P0
    # sidecar. Rows say which one runs as P0 (Celly 2026-11-17 saw P0 as P1).
    from .work_parallel import _p0_active_lease_ids
    p0_leases = _p0_active_lease_ids(store.path)
    for lease in sorted(leases.values(), key=lambda r: (r["priority"], r.get("created_at") or 0, r["id"])):
        record = evidence["records"].get(lease["id"])
        if record is not None and record.get("scope") != identity:
            record = None
        group = classify(lease, record, evidence["scans"].get(identity), now=now)
        legacy_reviewer = lease["role"] == "reviewer"
        if legacy_reviewer and group != "ended":
            group = "legacy_reviewer"
        item = details.get(lease["item_id"], {})
        row = {"lease_id": lease["id"], "item_id": lease["item_id"],
               "item_title": _clip(item.get("item_title"), 300), "item_ref": _clip(item.get("item_ref"), 100),
               "goal_id": str(item.get("goal_id") or ""),
               "goal_title": _clip(item.get("goal_title"), 300),
               "item_path": [_clip(t, 120) for t in (item.get("item_path") or [])[:8]],
               "priority": lease["priority"], "role": lease["role"], "state": lease["state"],
               "effective_priority": "P0" if lease["id"] in p0_leases else lease["priority"],
               "slot": lease["slot"],
               "agent_name": None if lease["id"] in hidden or (legacy_reviewer and not host_view)
               else (lease.get("agent_name") or lease.get("dispatch_name")),
               # Main never uses a legacy reviewer's fork identity.
               "agent_id": None if legacy_reviewer and not host_view else lease.get("host_id"),
               "rework": lease["rework"],
               # Lifecycle timestamps live in the coordination sidecar so this
               # shared lease file stays readable by old live builds.
               "reserved_at": lease.get("created_at"), "bound_at": None,
               "state_changed_at": None,
               "native": None if record is None else {k: record[k] for k in (
                   "status", "first_seen_at", "last_seen_at", "status_changed_at", "missing_since", "terminal_at")},
               "evidence": group}
        if lease.get("terminal"):
            row["terminal_reason"] = _clip(lease["terminal"].get("reason"), 100)
        groups[group].append(row)
    counts = {name: len(rows) for name, rows in groups.items()}
    for name in groups:
        groups[name] = groups[name][-(MODEL_ENDED_LIMIT if name == "ended" else MODEL_LEASE_LIMIT):]
    return {"schema": "native-fork-evidence/1", "rule": EVIDENCE_RULE, "available": available,
            "group_labels": dict(GROUP_LABELS),
            "evidence_version": evidence["version"], "fresh_seconds": FRESH_SECONDS,
            "observed_at": evidence["scans"].get(identity),
            "confirmed_count": counts["confirmed"], "counts": counts, **groups}


def _p0_ids(store):
    from .work_parallel import _p0_active_lease_ids
    return frozenset(_p0_active_lease_ids(store.path))


def _device_projection(d, identity, total_limit=None, p0_lease_ids=frozenset()):
    # P0 forks are unlimited and never take a P1–P5 slot: they are counted apart
    # (a P0 lease is stored with priority P1; the P0 sidecar names it).
    counts = active_by_priority(d["leases"], excluded_lease_ids=p0_lease_ids)
    mine = active_by_priority(d["leases"], excluded_lease_ids=p0_lease_ids, scope=identity)
    p0_mine = sum(1 for ident, lease in d["leases"].items()
                  if ident in p0_lease_ids and lease["slot"] and lease["scope"] == identity)
    limits = d["policy"]["priority_limits"]
    capacity = sum(limits.values()) if total_limit is None else min(sum(limits.values()), total_limit)
    return {"active_slots": sum(mine.values()) + p0_mine, "p0_active": p0_mine, "capacity": capacity,
            "priority_limits": dict(limits), "total_limit": total_limit, "active_by_priority": mine,
            "this_session_by_priority": mine,
            "other_sessions_by_priority": {k: counts[k] - mine[k] for k in counts},
            "paused": d["policy"]["paused"], "enabled": d["policy"]["enabled"],
            "note": "This session's slots; each session has its own priority limits and other sessions' forks "
                    "never take them. A slot is not proof that a fork is running."}


# The gate's confinement read: a missing key is denied, None is unconfined.
_NO_WORKSPACE_PATH = object()


def _host_workspace_path(lease):
    """A lease's absolute worktree path, None when it has no workspace binding.

    The router admits a reservation without a workspace (no workspace_repo
    from the host): such a lease is unconfined. A recorded binding whose path
    is not an absolute path is no confinement fact; the row omits the key.
    """
    workspace = lease.get("workspace")
    if workspace is None:
        return None
    path = workspace.get("path") if isinstance(workspace, dict) else None
    if isinstance(path, str) and 0 < len(path) <= 2000 and chr(0) not in path and Path(path).is_absolute():
        return path
    return _NO_WORKSPACE_PATH


def _public_workspace_summary(lease):
    """Read-only workspace summary for leases[] in work_parallel_status.

    Exposes the same public fields as coordination.runs[].workspace (path,
    branch, head, plus status) so main does not read leases[id].workspace as
    null when a worktree is already attached. Keeps internal git/host fields
    and the host-only confinement key ``workspace_path`` out of model views.
    """
    workspace = lease.get("workspace")
    if not isinstance(workspace, dict):
        return None
    path = workspace.get("path")
    if not (isinstance(path, str) and 0 < len(path) <= 2000 and chr(0) not in path and Path(path).is_absolute()):
        return None
    summary = {"path": path}
    for key in ("branch", "head", "status"):
        value = workspace.get(key)
        if isinstance(value, str) and value:
            summary[key] = value
    return summary


def project(store, identity, board=None, *, host_view=False, caller_nonce=None, config=None,
            attachments, coordination, finalization, native_evidence,
            p0_state, recovery_state, stranded, _approval_changed,
            _launch_handoff_drift, _legacy_reviews, _observe_supersessions, _owner_classes,
            _p0_native_binding_matches, _parked_wait_marks, _resume_approval_error,
            _root_for, _supersede_digest, _superseding_lease, parked_wait_cleared,
            priority_diagnosis, _parked_chain_wait=lambda board, item_id: None):
    from .work_parallel import MAX_LEASES
    d = store.read()
    all_mine = {k: v for k, v in d["leases"].items() if v["scope"] == identity}
    # An unbound rework launch name is a host recovery fact, not model context.
    # The authenticated mod keeps the lease fields it has always reconciled with.
    hidden = frozenset() if host_view else _unbound_rework_replacements(store, identity, finalization, stranded)
    # The scheduler/model default projection is actionable state, not an audit
    # dump. Terminal rows remain available through the coordination archive/UI.
    open_rows = [(k, v) for k, v in all_mine.items() if v["state"] in (
        "reserved", "running", "waiting_input", "submitted", "verifying",
        "reviewing", "accepted", "cleanup_pending")]
    open_rows.sort(key=lambda pair: (pair[1]["priority"], pair[1]["created_at"], pair[0]))
    details = _item_details(board) if board is not None and open_rows else {}
    sow_memo = {}
    leases = {}
    p0_doc = None
    if host_view:
        try:
            p0_doc = p0_state(store).read()
        except Exception:
            p0_doc = None
    allow = ("id", "item_id", "priority", "role", "state", "slot", "host_id",
             "agent_name", "dispatch_name", "plan_version", "artifact", "rework")
    # The host view lists every open lease, so a bound fork beyond the model's
    # cap is never read as unbound by the host. Parked leases (waiting for an
    # answer or for review) are outside MAX_LEASES (Stage 3, 2026-11-17), so the
    # host list is not cut at MAX_LEASES either; the ledger's byte bound limits it.
    lease_limit = max(MAX_LEASES, len(open_rows)) if host_view else MODEL_LEASE_LIMIT
    for ident, source in open_rows[:lease_limit]:
        row = {key: source.get(key) for key in allow if source.get(key) is not None}
        ws_summary = _public_workspace_summary(source)
        if ws_summary is not None:
            row["workspace"] = ws_summary
        if host_view:
            # Host-only: the Work fork gate confines a bound fork's file writes
            # to this path. The model's own status never carries it.
            workspace_path = _host_workspace_path(source)
            if workspace_path is not _NO_WORKSPACE_PATH:
                row["workspace_path"] = workspace_path
            if p0_doc is not None and board is not None:
                intent_rows = [value for value in p0_doc["intents"].values()
                               if value["lease_id"] == ident
                               and value["state"] in ("reserved", "spawning", "bound")
                               and value["scope"] == identity
                               and value["item_id"] == source["item_id"]]
                if len(intent_rows) == 1:
                    intent = intent_rows[0]
                    try:
                        root = _root_for(board, source["item_id"])
                        marker = p0_state(store).matching_active_marker(
                            p0_doc, identity, root["id"], root.get("created_at"))
                        new_fork_name = _p0_native_binding_matches(intent, source)
                        if (marker is not None and intent["root_id"] == root["id"]
                                and intent["root_created_at"] == root.get("created_at")
                                and new_fork_name):
                            row.update(effective_priority="P0",
                                       p0_intent_id=intent["intent_id"],
                                       p0_continuation=intent["continuation"],
                                       planning_write_authorized=True,
                                       authorization="p0_dispatch_without_approval")
                    except WorkParallelError:
                        pass
            # Host-only: a parked worker the mod may resume on its own lease
            # (wait_cleared below, once every row is projected). A P0 fork that
            # was launched through planning keeps that exact authorization here.
            if source["state"] == "waiting_input" and not source.get("slot") and board is not None:
                row["resume_approved"] = not _resume_approval_error(store, board, source)
                try:
                    row["wait_clear_now"] = parked_wait_cleared(
                        board, source["item_id"],
                        p0_authorized=row.get("effective_priority") == "P0")
                except Exception:
                    row["wait_clear_now"] = False
                # What the parked worker waits for (the first recorded wait or
                # block on its chain), so the pane names it (Ganti 2026-12-11).
                try:
                    wait = _parked_chain_wait(board, source["item_id"])
                except Exception:
                    wait = None
                if wait is not None:
                    row["parked_wait"] = {"node": wait["node"], "waiting_on": _clip(wait["waiting_on"], 200)}
        if ident in hidden:
            row.pop("dispatch_name", None)
            row.pop("agent_name", None)
        if source["role"] == "reviewer" and not host_view:
            for key in ("host_id", "agent_name", "dispatch_name"):
                row.pop(key, None)
        item = details.get(source["item_id"], {})
        row.update(item_title=_clip(item.get("item_title"), MODEL_TEXT_LIMIT),
                   item_ref=_clip(item.get("item_ref"), 100),
                   goal_id=item.get("goal_id", ""),
                   goal_title=_clip(item.get("goal_title"), MODEL_TEXT_LIMIT),
                   item_path=[_clip(value, 100) for value in (item.get("item_path") or [])[:6]])
        if host_view and board is not None:
            # Host-only, every open lease: the current effective SOW reference
            # and its content revision (a running fork is told when it changes).
            # No board read means unknown, so both keys are left out, never "none".
            row.update(_sow_revision_fields(item, sow_memo))
        if config is not None:
            from .work_fork_reviews import minimum
            row["fork_review_min"] = minimum(config, {**source, "effective_priority": row.get("effective_priority")})
        leases[ident] = row
    if host_view and board is not None:
        parked = {ident: row["item_id"] for ident, row in leases.items() if "wait_clear_now" in row}
        try:
            seen = _parked_wait_marks(store, board, parked) if parked else set()
        except Exception:
            seen = set()
        for ident in parked:
            leases[ident]["wait_seen"] = ident in seen
            leases[ident]["wait_cleared"] = leases[ident]["wait_clear_now"] and ident in seen
    forks = _fork_projection(store, identity, all_mine, details, hidden, host_view=host_view, native_evidence=native_evidence)
    state_counts = {}
    for row in all_mine.values():
        state_counts[row["state"]] = state_counts.get(row["state"], 0) + 1
    try:
        receipts = coordination(store).projection(identity, limit=MODEL_LEASE_LIMIT, host_view=host_view)
        if not host_view:
            reviewers = {key for key, row in all_mine.items() if row["role"] == "reviewer"}
            for run in receipts["runs"]:
                if run.get("lease_id") in reviewers:
                    run["agent_id"] = None
                    run["agent_name"] = None
        coordination_summary = {"version": receipts["version"],
            "runs": receipts["runs"], "receipts": receipts["receipts"],
            "pending_questions": receipts.get("pending_questions", []),
            "truncated": receipts["truncated"]}
    except Exception:
        coordination_summary = {"version": None, "assignments": [], "runs": [], "receipts": [],
                                "pending_questions": [], "truncated": False}
    from .work_lease_takeover import recovery_action
    recovery_runs = {row["lease_id"]: row for row in coordination_summary["runs"]}
    for row in forks["ended"]:
        lease_id = row["lease_id"]
        action = recovery_action(d, all_mine[lease_id], recovery_runs.get(lease_id, {}))
        if action.get("event") == "recover_ended_fork":
            row["recovery_candidate"] = True
    try:
        reviews_store = finalization(store)
        from .work_parallel_finalization import bound_replacement_ended
        raw_reviews = reviews_store.read()["reviews"]
        side_store = stranded(store)
        try:
            _observe_supersessions(store, identity)
        except WorkParallelConflict:
            pass  # read-time derivation below still applies
        side_state = side_store.read()
        side_rows = side_state["rows"]
        if host_view:
            from .work_sow_addenda import read as read_addendum
            from .work_sow_revision import reference_projection
            import hashlib
            for journal, predecessors in ((reviews_store.path, raw_reviews.values()),
                                           (side_store.path, side_rows.values())):
                for predecessor in predecessors:
                    if predecessor.get("scope") != identity:
                        continue
                    replacement = leases.get(predecessor.get("replacement_lease_id"))
                    addendum = read_addendum(journal, predecessor)
                    if replacement is None or addendum is None:
                        continue
                    current = reference_projection({**addendum, "item_id": predecessor["item_id"]})
                    replacement["sow_addendum"] = current["item_sow"]
                    basis = replacement.get("item_sow_revision", "") + "\n" + current["item_sow_revision"]
                    replacement["item_sow_revision"] = "sow1:" + hashlib.sha256(basis.encode()).hexdigest()
        # One row per item for main: an active stranded-v1 row hides the
        # schema-5 row of the same lease, and a completed rework/recovery hides
        # once its replacement generation has a row of its own in either journal
        # or its bound replacement already ended in the ledger.
        ledger_now = store.read()
        review_summary = reviews_store.projection(identity, limit=MODEL_LEASE_LIMIT, leases=ledger_now["leases"])
        superseding = {key: _superseding_lease(ledger_now, row) for key, row in side_rows.items()
                       if row["scope"] == identity and row["state"] in ("intent", "pending")}
        active_side = {key for key, row in side_rows.items()
                       if row["scope"] == identity and row["state"] not in ("done", "intent")}
        merged = []
        for row in review_summary["pending"]:
            side = side_rows.get(row["lease_id"])
            if side is not None and side["scope"] == identity and (
                    row["lease_id"] in active_side or side["decision_id"] is not None):
                # A stranded row (active, or decided and recovered) owns this
                # lease; the schema-5 row it was raised from is never decided.
                continue
            replacement = side_rows.get(row.get("replacement_lease_id") or "")
            if (row["state"] == "rework_ready" and replacement is not None
                    and replacement["generation"] == row.get("replacement_generation")):
                continue
            raw = raw_reviews[row["lease_id"]]
            row["updated_at"] = raw["updated_at"]
            from .work_sow_addenda import read as read_addendum, read_details
            addendum = read_addendum(reviews_store.path, raw)
            if addendum is not None:
                row["sow_addendum"] = addendum
            if host_view and (instructions := read_details(reviews_store.path, raw)) is not None:
                row["rework_details"] = instructions
            if raw.get("decision") is None:
                from .work_parallel_finalization import review_pin
                row["review_pin"] = review_pin(raw)
            merged.append(row)
        ended = []
        for key in active_side:
            source = side_rows[key]
            if source["state"] == "recovered" and (source["replacement_lease_id"] in raw_reviews
                                                   or source["replacement_lease_id"] in side_rows
                                                   or (source.get("blocked") is None
                                                       and all((source.get("stages") or {}).values())
                                                       and bound_replacement_ended(source, ledger_now["leases"]))):
                continue
            other = superseding.get(key)
            if source["state"] == "pending" and other is not None:
                source = {**source, "state": "superseded",
                          "superseded": {"lease_id": other["id"], "generation": 1,
                                         "observed_at": source["updated_at"],
                                         "digest": _supersede_digest(source, other)}}
            if source["state"] == "superseded":
                # Ended audit row: always listed (newest MAX_ENDED_REVIEWS), with
                # the superseding lease's current ledger state, whatever it is. It
                # is never decidable, so it never displaces a decidable row.
                winner = ledger_now["leases"].get(source["superseded"]["lease_id"])
                view = _stranded_view(source)
                view["stranded"]["superseding_state"] = winner["state"] if winner is not None else "absent"
                ended.append(view)
                continue
            view = _stranded_view(source)
            from .work_sow_addenda import read as read_addendum, read_details
            addendum = read_addendum(side_store.path, source)
            if addendum is not None:
                view["sow_addendum"] = addendum
            if host_view and (instructions := read_details(side_store.path, source)) is not None:
                view["rework_details"] = instructions
            merged.append(view)
        merged.sort(key=lambda row: (row["updated_at"], row["lease_id"]), reverse=True)
        ended.sort(key=lambda row: (row["stranded"]["observed_at"], row["lease_id"]), reverse=True)
        review_summary = {"version": review_summary["version"], "stranded_version": side_state["version"],
                          "pending": merged[:MODEL_LEASE_LIMIT],
                          "truncated": review_summary["truncated"] or len(merged) > MODEL_LEASE_LIMIT,
                          # Main sees only how many ended rows exist (never decidable).
                          "ended_count": len(ended)}
        if host_view:
            # Ended/audit state is for the host/operator UI only. A model's own
            # work_parallel_status never receives this key or its rows.
            review_summary["ended"] = ended[:MAX_ENDED_REVIEWS]
        all_reviews = review_summary["pending"] + review_summary.get("ended", [])
        review_details = _item_details(board) if board is not None and all_reviews else {}
        approval_state = coordination(store).read() if review_summary["pending"] else {}
        for row in review_summary["pending"]:
            if row.get("state") != "superseded":
                # The goal's scope was edited after this result's assignment;
                # main decides it anyway (user 2026-11-19). Read-only.
                row["approval_changed"] = _approval_changed(approval_state, board, row["lease_id"])
        for row in all_reviews:
            row.pop("updated_at", None)
            item = review_details.get(row["item_id"], {})
            row.update(item_title=_clip(item.get("item_title"), MODEL_TEXT_LIMIT),
                       item_ref=_clip(item.get("item_ref"), 100),
                       goal_title=_clip(item.get("goal_title"), MODEL_TEXT_LIMIT),
                       item_path=[_clip(value, 100) for value in (item.get("item_path") or [])[:6]])
            if host_view and board is not None:
                sow_fields = _sow_revision_fields(item, sow_memo)
                row["sow"] = sow_fields["item_sow"]
                row["sow_revision"] = sow_fields["item_sow_revision"]
            elif item.get("item_sow"):
                # Main may review with this SOW as a reference; absent means none.
                row["sow"] = item["item_sow"]
            if row["state"] == "superseded":
                # Ended audit row: no workspace, wake, launch, controls or reason.
                row["coverage_count"] = 0
                row["changed_before_bind"] = "not_applicable"
                continue
            # Saga identities and the repo root stay host-side; main inspects
            # the recorded worktree path, branch, HEAD and bounded diff only.
            ws = row["workspace"]
            if "stranded" not in row and ws is not None:
                row["workspace"] = {"path": ws["path"], "branch": ws["branch"], "head": ws["head"],
                                    "dirty": ws["dirty"], "changed_count": ws["changed_files_total"],
                                    "changed_files": [_clip(value, 200) for value in ws["changed_files"][:20]],
                                    "diff_stat": _clip(ws["diff_stat"], 2000)}
            row["coverage_count"] = len(row["coverage"])
            row["coverage"] = row["coverage"][:32]
            row["stages"] = None if row["decision"] is None else row["stages"]
            # Main sees only durable wake and launch state, never host attempt,
            # agent identity, dispatch name, proof or capability.
            if row.get("decision") == "rework" and row["wake"]["state"] == "acknowledged":
                row["decision_at"] = row["wake"]["updated_at"]
            row["wake"] = {"state": row["wake"]["state"], "attempts": row["wake"]["attempts"]}
            launch_view = {"state": row["launch"]["state"], "attempt": row["launch"]["attempt"]}
            if row["launch"]["launch_ref"] is not None:
                # Opaque and not a capability: a manual request with it still
                # needs the person's confirmation, and the host checks absence.
                launch_view["launch_ref"] = row["launch"]["launch_ref"]
            row["launch"] = launch_view
            own = raw_reviews.get(row["lease_id"]) or side_rows.get(row["lease_id"]) or {}
            predecessor = next((candidate for candidate in raw_reviews.values()
                                if candidate.get("replacement_lease_id") == row["lease_id"]), None)
            side_predecessor = next((candidate for candidate in side_rows.values()
                                     if candidate["replacement_lease_id"] == row["lease_id"]), None)
            if own.get("generation") == 1 or side_predecessor is not None:
                # First generation, or a recovery that starts in a fresh worktree:
                # there is no retained handoff to compare.
                row["changed_before_bind"] = "not_applicable"
            else:
                row["changed_before_bind"] = (_launch_handoff_drift(predecessor["launch"])
                                              if predecessor is not None else "unknown")
            row["blocked"] = None if row["blocked"] is None else {
                "code": row["blocked"]["code"], "message": _clip(row["blocked"]["message"], 300)}
    except Exception as error:
        # An unreadable review sidecar is not an empty review queue. Keep the
        # rest of the projection readable and name the exact diagnostic route.
        review_summary = {"version": None, "pending": [], "truncated": False,
                          "unavailable": True, "error": type(error).__name__,
                          "recovery_tools": [
                              {"tool": "work_storage", "args": {"action": "integrity", "target": "all"}},
                              {"tool": "work_storage", "args": {"action": "status", "target": "all"}}]}
    view = {"version": d["version"], "policy": {k: v for k, v in d["policy"].items() if k != "max_rework"},
            "active_device": sum(r["slot"] for r in d["leases"].values()),
            "active_by_priority": active_by_priority(d["leases"], scope=identity),
            # P1–P5 forks this session runs at once, together (work_parallel_total).
            "total_limit": getattr(store, "total_limit", None),
            "leases": leases, "lease_counts": state_counts,
            "leases_truncated": len(open_rows) > lease_limit,
            # host_id lets the host stop a taken-over item's fork (user 2026-12-18).
            "takeovers": [{"lease_id": ident, "item_id": lease["item_id"], "host_id": lease.get("host_id"),
                           "workspace": (lease.get("workspace") or {}).get("path"),
                           "started_at": (lease.get("terminal") or {}).get("observed_at"),
                           "reason": (lease.get("terminal") or {}).get("proof")}
                          for ident, lease in sorted(all_mine.items()) if lease["state"] == "unreported"
                          and (lease.get("terminal") or {}).get("reason") == "main_takeover"][:8],
            "forks": forks, "coordination": coordination_summary, "review": review_summary,
            "legacy_reviews": _legacy_reviews(d, identity, details),
            "device": _device_projection(d, identity, getattr(store, "total_limit", None), _p0_ids(store)),
            "runtime": "claude" if identity.startswith("claude:") else "codex",
            "codex_adapter": "unsupported",
            "limitations": ["dispatch is limited by concurrent fork slots and the launch rate, not by provider usage observations",
                            "external discovery requires a configured authenticated source connector"],
            "wait_boost": _wait_boost_status(store, identity, board),
            # Report contracts this router accepts. The mod gives a fork the
            # question_wait contract (waiting_on + release_hint in a question's
            # detail) only when this lists it: an older router refuses them.
            # execute_root: work_execute approves the exact root_id it names;
            # an older router ignores root_id and approves the active goal.
            "capabilities": list(PARALLEL_CAPABILITIES)}
    if config is not None:
        from .work_fork_reviews import minimum
        from .work_fork_reviews import PRIORITIES, for_priority
        view["work_fork_review_min"] = minimum(config)
        view["work_fork_review_min_by_priority"] = {p: for_priority(config, p) for p in PRIORITIES}
    if host_view:
        # The Work pane and /work-mode parallel show the same durable rows and
        # server texts as web, REST and ctl. Never in a model's own status.
        try:
            from .work_parallel_failures import public_failures
            view["parallel_failures"] = public_failures(store.path, identity, limit=10)["failures"]
        except (OSError, ValueError):
            view["parallel_failures"] = None
        # Forks of this conversation a sweep released while it had no router;
        # the host resumes them (revive_orphaned) before it dispatches anew.
        from .work_parallel import restart_revivable
        # The number the host puts in a fork's prompt; the report path reads the
        # setting itself. Absent from an older router, so the mod says nothing.
        if config is not None:
            view["fork_review_min"] = view["work_fork_review_min"]
        view["restart_revivable"] = [
            {"lease_id": lease["id"], "item_id": lease["item_id"], "priority": lease["priority"],
             "host_id": lease["host_id"], "agent_name": lease["agent_name"]}
            for lease in sorted(d["leases"].values(), key=lambda row: row["id"])
            if lease["scope"] == identity and restart_revivable(d, lease)][:16]
    if board is not None:
        try:
            side = p0_state(store)
            p0_view = side.read_view()
            roots = []
            for root in board.get("nodes", []):
                if root.get("parent_id") is not None:
                    continue
                effective = p0_view.effective_root_priority(identity, root)
                roots.append({"root_id": root["id"], "title": _clip(root.get("title", ""), 200),
                              "canonical_priority": root.get("priority", ""),
                              "effective_priority": effective})
            view["root_priorities"] = roots
        except Exception:
            view["root_priorities"] = []
    try:
        p0_goals = []
        view["priority_diagnosis"] = priority_diagnosis(store, identity, board, ledger_document=d,
                                                        caller_nonce=caller_nonce, goals_out=p0_goals)
        if host_view:
            view["p0_goals"] = p0_goals
    except Exception:
        view["priority_diagnosis"] = None
    if config is not None:
        try:
            # Per-priority Work-fork and side-fork models (P0-P5, side), resolved
            # against the current provider's list; ciel-work-gate applies them at
            # each fork model request. Model ids only, no credentials.
            from .work_fork_models import projection as fork_model_projection
            view["fork_models"] = fork_model_projection(config)
        except Exception:
            view["fork_models"] = {"provider": "", "models": {}, "status": {}, "unavailable": True}
        if isinstance(board, dict) and board.get("workflows"):
            try:
                # Approval workflow escalation: a step main moved to another model.
                from .work_workflow_parallel import model_overrides
                view["fork_models"]["overrides"] = model_overrides(board, view["leases"], config)
            except Exception:
                pass
    if isinstance(board, dict) and board.get("workflows"):
        try:
            from .work_workflow import projection as workflow_projection
            summary = workflow_projection(board)
            view["workflow"] = {"counts": summary["counts"], "todo": summary["todo"][:10],
                                "awaiting_approval": summary["awaiting_approval"][:20]}
        except Exception:
            view["workflow"] = None
    if host_view:
        # G5, display only: the mod's last live probe of the Work fork gate.
        from .work_parallel_gate_presence import fork_gate_view
        view.update(fork_gate_view(store.path, identity))
        try:
            view["recovery_attempts"] = recovery_state(store).status(identity)
        except Exception:  # noqa: BLE001 - status remains readable when recovery state is unavailable
            view["recovery_attempts_error"] = "Work recovery attempts unavailable"
        # R2 B2: host-only process-attachment summary and per-lease owner
        # classification. The model projection receives neither field.
        view["session_attachments"] = attachments(store).summary(identity)
        classes = _owner_classes(store, list(view["leases"]), caller_nonce)
        for lease_id, lease_view in view["leases"].items():
            # Same launcher (one claude.exe at a time) reads as own for display.
            owner_class = classes[lease_id]
            lease_view["owner_process"] = "own" if owner_class == "earlier_child" else owner_class
        try:
            from .work_fork_api_retry import inspect_running_forks
            view["fork_api_errors"] = inspect_running_forks(all_mine, identity)
        except Exception:  # noqa: BLE001 - advisory to host status projection
            view["fork_api_errors"] = {}
    return view


# A durable rework, or a stranded recovery, whose owner is not provable now:
# nothing is reserved until that conversation's own host rolls it forward.
OWNER_OFFLINE = "owner_offline"
OWNER_OFFLINE_TEXT = "rework queued: waiting for the conversation to resume"
STRANDED_WAIT_CODES = ("paused", "duplicate_assignment", "capacity", "lease_bound", OWNER_OFFLINE)


def _stranded_view(source):
    """The public review shape of a stranded-v1 row; no placeholder is a fact."""
    pin = None
    if source.get("decision_id") is None and source.get("state") != "superseded":
        from .work_parallel_stranded import review_pin
        pin = review_pin(source)
    if source["state"] == "superseded":
        outcome = source["superseded"]
        return {"lease_id": source["lease_id"], "item_id": source["item_id"], "root_id": source["root_id"],
                "priority": source["priority"], "artifact": None, "completion_receipt": None,
                "summary": "Stranded result superseded by another execution of this Work item.",
                "coverage": [], "verification": "Not decidable: another execution owns this item.",
                "state": "superseded", "decision": None, "evidence": None, "blocked": None,
                "updated_at": source["updated_at"],
                "stranded": {"kind": source["kind"], "phase": "superseded", "approve": "refused",
                             "rework": "fresh_workspace",
                             "superseding_lease_id": outcome["lease_id"],
                             "observed_at": outcome["observed_at"]}}
    no_report = source["kind"] == "no_report"
    blocked = source["blocked"]
    if source["state"] == "pending":
        state = "pending"
        blocked = {"code": source["kind"], "message": source["reason"]}
    elif source["state"] == "recovered":
        state = "rework_ready"
    elif blocked is not None and blocked["code"] in STRANDED_WAIT_CODES:
        state = "awaiting_capacity"
    else:
        state = "deciding"
    binding = source["binding"]
    return {"lease_id": source["lease_id"], "item_id": source["item_id"], "root_id": source["root_id"],
            "priority": source["priority"], **({"review_pin": pin} if pin is not None else {}),
            "artifact": None if no_report else source["artifact"],
            "completion_receipt": None if no_report else source["completion_receipt"],
            "fingerprint": source["fingerprint"], "summary": source["summary"],
            "coverage": copy.deepcopy(source["coverage"]), "verification": source["verification"],
            "workspace": {"path": binding["path"], "branch": binding["branch"], "head": binding["head"],
                          "unavailable": True, "reason": source["reason"]},
            "state": state, "decision_id": source["decision_id"],
            "decision": None if source["decision_id"] is None else "rework",
            "evidence": source["evidence"], "replacement_lease_id": source["replacement_lease_id"],
            "replacement_generation": source["replacement_generation"],
            "stages": copy.deepcopy(source["stages"]), "wake": copy.deepcopy(source["wake"]),
            "launch": copy.deepcopy(source["launch"]), "blocked": copy.deepcopy(blocked),
            "updated_at": source["updated_at"],
            "stranded": {"kind": source["kind"], "reason": source["reason"], "phase": source["state"],
                         "approve": "refused", "rework": "fresh_workspace"}}


def public_projection(projected, identity):
    """Browser-safe /parallel: evidence groups and aggregates, no raw leases."""
    return {"session_id": identity, "version": projected["version"],
            "forks": projected["forks"], "device": projected["device"],
            "policy": {k: projected["policy"][k] for k in ("enabled", "paused", "priority_limits",
                                                          "launches_per_minute")},
            "runtime": projected["runtime"], "limitations": projected["limitations"],
            "wait_boost": projected.get("wait_boost"),
            "fork_models": projected.get("fork_models"),
            "root_priorities": projected.get("root_priorities", []),
            "priority_diagnosis": projected.get("priority_diagnosis"),
            "fork_api_errors": {lease_id: {
                "item_id": (projected.get("leases", {}).get(lease_id) or {}).get("item_id"),
                **{key: row.get(key) for key in ("agent_id", "kind", "status_code", "reason", "record_at",
                                               "last_progress_at", "retryable", "awaiting", "automatic_retry",
                                               "alternatives")},
                **({"upstream_in_flight": True} if row.get("upstream_in_flight") is True else {})}
                for lease_id, row in (projected.get("fork_api_errors") or {}).items()}}


def _wait_boost_status(store, identity, board=None):
    """One allowlisted wait-boost summary shared by menu, web, REST and ctl."""
    from .work_wait_surfaces import project_wait_status
    try:
        from .work_parallel_wait_boost import WaitBoostStore
        document = WaitBoostStore(
            Path(store.path).with_name("work-parallel-wait-boost-v1.json")).read()
    except Exception as error:
        from .work_guard_diagnostics import diagnose_exception
        diagnostic = diagnose_exception(error, unavailable=True)
        return project_wait_status({"eligible": False, "reason": "unavailable",
                                    "unavailable": True,
                                    "cause": diagnostic.observed['cause']})
    mine = [row for row in document["rows"].values() if row["scope"] == identity]
    active = [row for row in mine if row["state"] in ("boosted", "consuming")]
    if not active:
        return project_wait_status({"eligible": False, "reason": "none"})
    try:
        from .work_wait_schedule import parked_lease
        ledger_document = store.read()
        parked = [row for row in active if row["state"] == "boosted"
                  and parked_lease(row, ledger_document) is not None]
    except Exception:
        ledger_document, parked = None, []
    # Parked reacquire ranks before other released waits (design: Scheduling order).
    pool = parked or active
    first = min(pool, key=lambda row: (-row["release_at"], row["release_receipt"], row["item_id"]))
    if first["state"] == "consuming":
        behavior = "consuming"
    elif parked:
        behavior = "parked_first_eligible"
    else:
        behavior = "launch_first_eligible"
    lease = parked_lease(first, ledger_document) if parked else None
    return project_wait_status({
        "eligible": True, "behavior": behavior, "reason": None,
        "ordinary_allowed": not parked, "item_id": first["item_id"],
        "title": next((node.get("title") for node in (board or {}).get("nodes", [])
                       if node.get("id") == first["item_id"]), None),
        "root_id": first["root_id"], "priority": lease["priority"] if lease else None,
    })
