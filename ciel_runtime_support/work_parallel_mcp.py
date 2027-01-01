"""Conversation-scoped projection over the device-wide Work execution ledger."""
from __future__ import annotations
import copy
import hashlib
import json
import hmac
import re
import secrets
import time
from pathlib import Path
from . import work_plan_tree as tree
from .durable_file_lock import exclusive_file_lock
from .work_parallel import (WorkParallelStore, WorkParallelConflict, WorkParallelError,
                            active_by_priority, digest, hash_worker_token, integer, require,
                            text, worker_token_matches)
from .workspace_router_selection import _process_identity as process_identity
from .work_parallel_question import _worker_question
from .work_parallel_fork_lookup import _fork_attribution, _fork_identity

from .work_parallel_workspace_cleanup import _remove_workspace
from .work_lineage_leases import lineage_leases
from .work_parallel_schemas import TOOL_NAMES as TOOL_NAMES, schemas as schemas
from .work_parallel_projection import (EVIDENCE_GROUPS as EVIDENCE_GROUPS, MODEL_LEASE_LIMIT, MODEL_TEXT_LIMIT,
                                       OWNER_OFFLINE, OWNER_OFFLINE_TEXT, _NO_WORKSPACE_PATH, _clip,
                                       _host_workspace_path, _item_details, _stranded_view as _stranded_view,
                                       project as _project,
                                       public_projection as public_projection)

def ledger(config=None):
    """This workspace's ledger (work_ledger_location), the device one until split.

    With the router's config, admissions on it apply the Work setting that caps
    the session's P1–P5 forks together (work_parallel_total, default 2).
    """
    from .work_ledger_location import ledger_path
    if config is None:
        return WorkParallelStore(ledger_path())
    from .work_parallel_total import limit
    return WorkParallelStore(ledger_path(), total_limit=limit(config if isinstance(config, dict) else None))

def native_evidence(store=None):
    """The native fork evidence file beside the given (or device) ledger."""
    from .work_parallel_native import NativeForkEvidence
    base = store.path if store is not None else Path(ledger().path)
    return NativeForkEvidence(base.with_name("work-parallel-native.json"))

def attachments(store=None):
    """Cross-process Work host ownership, in a sidecar 57dbfb3 never names."""
    from .work_parallel_attachments import WorkParallelAttachments
    return WorkParallelAttachments.beside((store or ledger()).path)

def coordination(store=None):
    """Host-owned assignment/receipt state kept out of the legacy lease schema."""
    from .work_parallel_receipts import coordination_store
    return coordination_store(store or ledger())

def finalization(store=None):
    """Main-review journal kept outside the old-reader execution ledger."""
    from .work_parallel_finalization import finalization_store
    return finalization_store(store or ledger())

def stranded(store=None):
    """Stranded-result journal that builds through 57dbfb3 never read."""
    from .work_parallel_stranded import stranded_store
    return stranded_store(store or ledger())

def p0_state(store=None):
    """P0 root/launch state ignored by builds through 57dbfb3."""
    from .work_parallel_p0 import p0_store
    return p0_store(store or ledger())


def recovery_state(store=None):
    """Durable parked-worker recovery journal beside the legacy ledger."""
    from .work_parallel_recovery import WorkParallelRecoveryStore
    return WorkParallelRecoveryStore.beside((store or ledger()).path)


def _retry_recovery_conflict(fn, attempts=4):
    """Bounded CAS retry for one durable attempt write."""
    for attempt in range(attempts):
        try:
            return fn()
        except WorkParallelConflict:
            if attempt == attempts - 1:
                raise
    raise AssertionError("unreachable")


def _recovery_attempt_view(row, *, include_receipt=False):
    """Public host view of one attempt; the private receipt is opt-in only."""
    view = {key: row[key] for key in (
        "attempt_id", "request_id", "lease_id", "item_id", "agent_id",
        "native_name", "generation", "question_digest", "answer_digest",
        "state", "ledger_before_version", "ledger_after_version",
        "rollback_receipt_digest", "operation_digest", "outcome",
        "created_at", "updated_at")}
    if include_receipt:
        view["attempt_receipt"] = row["attempt_receipt"]
        view["answer_text"] = row["answer_text"]
    return view


def _verified_recovery_context(store, identity, board_store, host, args, *, require_prepare_slot=True):
    """Fresh exact recovery facts; no learner fields are authoritative here."""
    lease_id = args.get("lease_id")
    detail_digest = args.get("detail_digest")
    generation = args.get("generation")
    answer = args.get("evidence")
    require(text(lease_id, 200) and integer(generation, 1) and digest(detail_digest),
            "exact lease, generation and question digest required")
    require(answer is None or (text(answer, 2000) and answer.strip()),
            "recovery answer must be 1-2000 characters without NUL")
    current = store.read()
    if current["version"] != args.get("expected_version"):
        raise WorkParallelConflict("state changed; reread")
    lease = current["leases"].get(lease_id)
    board = _board_or_none(board_store)
    require(board is not None, "Work board unavailable for recovery")
    require(lease is not None and lease["scope"] == identity
            and lease["role"] in ("worker", "resume")
            and lease["state"] in ("waiting_input", "running")
            and lease.get("host_id")
            and (lease.get("agent_name") or lease.get("dispatch_name")),
            "exact owned parked lease and current question receipt required")
    p0_intent = _p0_approval_intent(store, board, lease)
    if p0_intent is not None and args.get("recovery_kind") != "restart":
        raise WorkParallelError("P0 reacquire uses its existing durable child; durable recovery is unavailable for this lease")
    wait_cleared = parked_wait_cleared(board, lease["item_id"], p0_authorized=p0_intent is not None)
    wait_name_seen = bool(_parked_wait_marks(store, board, {lease_id: lease["item_id"]}))
    if not current["policy"].get("enabled") or current["policy"].get("paused"):
        raise WorkParallelError("Work parallel is off or paused; recovery is blocked")
    refusal = _resume_approval_error(store, board, lease)
    require(not refusal, refusal)
    if not wait_cleared:
        wait = _parked_chain_wait(board, lease["item_id"])
        raise WorkParallelError(f"Recorded wait on {wait['node']}; diagnose and clear it once verified"
                                if wait else "Work item is not ready; diagnose its current state")
    if answer is None and not wait_name_seen:
        raise WorkParallelError("Main answer required for this parked question")
    if args.get("recovery_kind") == "sendmessage":
        if require_prepare_slot and lease["state"] != "waiting_input":
            raise WorkParallelError("SendMessage durable recovery requires an exact parked lease")
        if lease["state"] not in ("waiting_input", "running"):
            raise WorkParallelError("SendMessage durable recovery is not available for this lease")
        if lease["state"] == "waiting_input":
            if require_prepare_slot and lease["slot"] is not False:
                raise WorkParallelError("SendMessage durable recovery requires a slot-free parked lease")
            if not require_prepare_slot and lease["slot"] is not True:
                raise WorkParallelError("SendMessage recovery slot was not acquired")
        if args.get("message_text") is not None:
            answer = args["message_text"]
            require(text(answer, 2000) and answer.strip(),
                    "recovery answer must be 1-2000 characters without NUL")
    if args.get("recovery_kind") == "restart":
        require(lease["state"] == "running" and lease["slot"] is True,
                "restart durable recovery requires an exact running lease")
    run = coordination(store).read().get("runs", {}).get(lease_id)
    if args.get("recovery_kind") == "parked" or args.get("recovery_kind") == "sendmessage":
        if args.get("recovery_kind") == "parked":
            require(lease["state"] == "waiting_input" and lease["slot"] is False,
                    "exact parked lease and current question receipt required")
        require(run is not None and run["scope"] == identity
                and run["item_id"] == lease["item_id"] and run["agent_id"] == lease["host_id"]
                and run["generation"] == generation and run["state"] in ("waiting", "active")
                and run["exit"] == {"kind": "question", "digest": detail_digest},
                "exact parked lease and current question receipt required")
        receipt = coordination(store).read()["receipts"].get(detail_digest)
        require(receipt is not None and receipt["lease_id"] == lease_id and receipt["kind"] == "question",
                "exact durable question receipt required")
    elif args.get("recovery_kind") == "restart":
        require(run is not None and run["scope"] == identity
                and run["item_id"] == lease["item_id"] and run["agent_id"] == lease["host_id"]
                and run["generation"] == generation and run["state"] in ("active", "bound"),
                "exact running lease and current run required for restart recovery")
    return {"current": current, "lease": lease, "run": run, "board": board,
            "p0_intent": p0_intent, "recovery_kind": args.get("recovery_kind"),
            "answer": answer}


STALE_PREPARED_RECOVERY_SECONDS = 30.0


def _prepare_recovery_attempt(store, identity, board_store, host, args):
    """Mint the private durable attempt before any slot/native action."""
    from .work_parallel_recovery import new_attempt_credentials

    lease_id = args.get("lease_id")
    request_id = args.get("recovery_request_id")
    detail_digest = args.get("detail_digest")
    generation = args.get("generation")
    require(text(lease_id, 200) and text(request_id, 80)
            and all(32 <= ord(char) <= 126 for char in request_id),
            "exact lease and recovery request id required")
    journal = recovery_state(store)
    existing = journal.open_for_lease(identity, lease_id)
    if existing is not None and existing["request_id"] != request_id:
        lease_now = store.read()["leases"].get(lease_id)
        stale_slotless = (
            existing["state"] == "prepared"
            and (time.time() - existing["updated_at"]) >= STALE_PREPARED_RECOVERY_SECONDS
            and lease_now is not None and lease_now["scope"] == identity
            and lease_now["state"] == "waiting_input" and lease_now["slot"] is False
            and _restart_owner_class(store, lease_id, host.get("launch_nonce")) in ("own", "earlier_child", "gone")
        )
        if not stale_slotless:
            raise WorkParallelError("Work recovery already in progress for this lease; reconcile the open attempt")
        _retry_recovery_conflict(lambda: journal.cancel_prepared(
            existing["attempt_id"], expected_version=journal.read()["version"]))
        existing = None
    if existing is not None:
        # A process can lose the in-memory private receipt after the first
        # router call commits but before its reply is observed. Re-verification
        # fails after the parked lease has already taken its slot, so the exact
        # request can still resume the durable attempt by generation/digest.
        if existing["generation"] != generation or existing["question_digest"] != detail_digest:
            raise WorkParallelError("Work recovery request changed")
        supplied = args.get("evidence")
        require(supplied is None or (text(supplied, 2000) and supplied.strip()),
                "recovery answer must be 1-2000 characters without NUL")
        require(supplied is None or hashlib.sha256(supplied.encode("utf-8")).hexdigest() == existing["answer_digest"],
                "Work recovery answer changed")
        current = store.read()["leases"].get(lease_id)
        board = _board_or_none(board_store)
        run = coordination(store).read()["runs"].get(lease_id)
        require(current is not None and current["scope"] == identity
                and current["host_id"] == existing["agent_id"]
                and current["state"] in ("waiting_input", "running")
                and run is not None and run["generation"] == generation
                and run["exit"] == {"kind": "question", "digest": detail_digest}
                and board is not None and parked_wait_cleared(board, current["item_id"])
                and store.read()["policy"]["enabled"] and not store.read()["policy"]["paused"],
                "Work recovery context changed; existing attempt retained")
        return existing
    context = _verified_recovery_context(store, identity, board_store, host, args)
    current = context["current"]
    lease = current["leases"][lease_id]
    facts = {"scope": identity, "lease_id": lease_id, "item_id": lease["item_id"],
             "agent_id": lease["host_id"],
             "native_name": lease.get("agent_name") or lease.get("dispatch_name"),
             "generation": generation, "question_digest": detail_digest}
    attempt_id, attempt_receipt = new_attempt_credentials()

    def write():
        return journal.prepare(
            facts, attempt_id=attempt_id, request_id=request_id, answer=context["answer"],
            attempt_receipt=attempt_receipt, ledger_before_version=current["version"],
            expected_version=journal.read()["version"])

    _, row = _retry_recovery_conflict(write)
    if row["request_id"] != request_id:
        raise WorkParallelError("Work recovery already in progress for this lease; reconcile the open attempt")
    return row


def _complete_recovery_attempt(journal, row, args, attempt_receipt):
    outcome = args.get("recovery_outcome")
    require(outcome in ("sent", "uncertain"),
            "Work recovery outcome must be sent or uncertain; failures require verified slot rollback")
    _, completed = _retry_recovery_conflict(lambda: journal.complete(
        row["attempt_id"], outcome=outcome,
        ledger_after_version=args.get("recovery_ledger_after_version"),
        expected_version=journal.read()["version"], attempt_receipt=attempt_receipt))
    return _recovery_attempt_view(completed)


def _reconcile_recovery_outcome(store, identity, lease_id):
    """Inspect an open send without inferring delivery from unrelated reports.

    A report timestamp has no causal binding to this recovery attempt: it may
    be an earlier in-flight report that arrives after prepare or consume.
    Only exact mod-internal recovery_complete(sent) can attest delivery; keep
    every unproved outcome open, including its slot and one-shot fence.
    """
    journal = recovery_state(store)
    row = journal.open_for_lease(identity, lease_id)
    if row is None:
        return {"lease_id": lease_id, "state": "no_open_attempt", "changed": False}
    lease = store.read()["leases"].get(lease_id)
    coord = coordination(store).read()
    run = coord["runs"].get(lease_id)
    require(lease is not None and lease["scope"] == identity
            and lease["host_id"] == row["agent_id"] and lease["item_id"] == row["item_id"]
            and run is not None and run["scope"] == identity and run["agent_id"] == row["agent_id"]
            and run["generation"] == row["generation"],
            "Work recovery binding changed; attempt retained")
    raise WorkParallelError(
        "Worker reports do not attest this recovery send; attempt retained. "
        "Only the exact internal recovery_complete(sent) host receipt can settle delivery; "
        "run fork_diagnose for main takeover without resending.")


def _root_for(board, item_id):
    nodes = {node["id"]: node for node in board.get("nodes", [])}
    current = nodes.get(item_id)
    if current is None:
        raise WorkParallelError("unknown Work item")
    while current.get("parent_id") is not None:
        current = nodes[current["parent_id"]]
    return current


def parked_wait_cleared(board, item_id, *, p0_authorized=False):
    """True when nothing on the board holds a parked worker's item now (Stage 3).

    Clear: the item is unfinished, its goal's phase is executing, and neither
    the item nor any ancestor has waiting_on or the blocked status. An exact
    already-launched P0 intent already carried dispatch authorization through
    planning, so that exception is accepted only from the host projection when
    it has verified the intent owns this lease. Anything unknown is not clear,
    so the host never resumes on a guess. This alone is not "the wait was
    cleared": a worker question parks the lease without recording waiting_on
    (``_worker_event``), so see ``_parked_wait_marks``.
    """
    nodes = {node["id"]: node for node in (board or {}).get("nodes", [])}
    current = nodes.get(item_id)
    if current is None or current.get("status") == "done":
        return False
    for _ in range(tree.MAX_DEPTH + 1):
        if str(current.get("waiting_on") or "").strip() or current.get("status") == "blocked":
            return False
        parent = current.get("parent_id")
        if parent is None:
            return current.get("status") != "done" and (
                p0_authorized or tree.root_phase(board, current["id"]) == "executing")
        current = nodes.get(parent)
        if current is None:
            return False
    return False


PARKED_WAITS_NAME = "work-parallel-parked-waits.json"


def _parked_chain_wait(board, item_id):
    """The first recorded wait or block on a parked item's chain, or None."""
    nodes = {node["id"]: node for node in (board or {}).get("nodes", [])}
    current = nodes.get(item_id)
    for _ in range(tree.MAX_DEPTH + 1):
        if current is None:
            return None
        if str(current.get("waiting_on") or "").strip() or current.get("status") == "blocked":
            return {"node": current["id"], "waiting_on": str(current.get("waiting_on") or "blocked")[:200]}
        current = nodes.get(current.get("parent_id")) if current.get("parent_id") is not None else None
    return None


def _parked_wait_marks(store, board, parked):
    """Lease ids whose chain was seen with a recorded wait while parked.

    A worker that asked a question parks with no waiting_on on the board, and
    it waits for main's answer, not for the board. Only a wait the host has
    seen recorded on the item's chain while the lease was parked, and that is
    now gone, lets the host resume it on its own (Stage 3, 2026-11-17). The
    marks live beside the ledger and are pruned to the leases parked now.
    ``parked`` maps lease id -> item id. Any failure marks nothing.
    """
    from .durable_file_lock import exclusive_file_lock
    path = Path(store.path).with_name(PARKED_WAITS_NAME)
    with exclusive_file_lock(path):
        try:
            marks = json.loads(path.read_text(encoding="utf-8")).get("leases", {})
        except (OSError, ValueError, AttributeError):
            marks = {}
        marks = {key: value for key, value in marks.items() if key in parked and isinstance(value, dict)}
        changed = False
        for lease_id, item_id in parked.items():
            wait = _parked_chain_wait(board, item_id)
            if wait is not None and lease_id not in marks:
                marks[lease_id] = {**wait, "item_id": item_id, "seen_at": time.time()}
                changed = True
        try:
            stored = json.loads(path.read_text(encoding="utf-8")).get("leases", {})
        except (OSError, ValueError, AttributeError):
            stored = None
        if changed or stored != marks:
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_text(json.dumps({"leases": marks}, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
    return set(marks)


def _parked_notice_claim(store, lease_id, *, release=False):
    """True for the one caller that may tell main this parked worker needs SendMessage."""
    from .durable_file_lock import exclusive_file_lock
    path = Path(store.path).with_name(PARKED_WAITS_NAME)
    with exclusive_file_lock(path):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            marks = doc.get("leases", {})
        except (OSError, ValueError, AttributeError):
            return False
        mark = marks.get(lease_id)
        if not isinstance(mark, dict) or (not release and mark.get("notified_at")):
            return False
        if release:
            mark.pop("notified_at", None)
        else:
            mark["notified_at"] = time.time()
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps({"leases": marks}, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    return True


def workflow_gate(board, root_id):
    from .work_workflow import gate
    return gate(board, root_id)


def _root_scope_digest(board, root_id):
    nodes = {node["id"]: node for node in board.get("nodes", [])}
    rows = []
    stack = [root_id]
    while stack:
        ident = stack.pop()
        node = nodes.get(ident)
        if node is None:
            raise WorkParallelError("unknown Work root")
        rows.append({key: node.get(key, "") for key in ("id", "parent_id", "title", "note", "ref")})
        stack.extend(reversed([row["id"] for row in board["nodes"] if row.get("parent_id") == ident]))
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _reconcile_root(coord, board, root_id, identity):
    """CAS-reconcile one root's semantic approval generation."""
    root = _root_for(board, root_id)
    phase = tree.root_phase(board, root["id"])
    row = {"root_id": root["id"], "phase": phase,
           "scope_digest": _root_scope_digest(board, root["id"])}
    for attempt in range(3):
        current = coord.read()
        try:
            state, generations = coord.reconcile_roots(identity, [row], expected_version=current["version"])
            saved = state["root_generations"][identity + "\0" + root["id"]]
            return {"approved": saved["phase"] == "executing",
                    "generation": generations[root["id"]], "fingerprint": saved["scope_digest"]}
        except WorkParallelError as error:
            if attempt == 2 or "changed; reread" not in str(error):
                raise


def _p0_runnable_leaves(store, board, identity):
    """Planning-safe runnable leaves of active exact P0 roots in queue order (active first, then tree order)."""
    nodes = {node["id"]: node for node in board.get("nodes", [])}
    try:
        side = p0_state(store)
        side_state = side.read()
    except Exception:
        # Corrupt P0 state is displayed by status and conservatively schedules P1.
        return []
    rows = []
    active = board.get("active_root")
    for root in sorted((n for n in board.get("nodes", []) if n.get("parent_id") is None), key=lambda n: n["id"] != active):
        if root.get("status") == "done":
            continue
        if side.matching_active_marker(
                side_state, identity, root["id"], root.get("created_at")) is None:
            continue
        if board.get("workflows") and workflow_gate(board, root["id"]):
            # Approval workflow: a side-registered P0 also waits for the
            # proposal and the verified approval (spec 2, 5.1).
            continue
        for node_id in tree._execution_items(board, root["id"]):
            node = nodes[node_id]
            ancestors = [node]
            while ancestors[-1].get("parent_id") is not None:
                ancestors.append(nodes[ancestors[-1]["parent_id"]])
            if all(row.get("status") not in ("done", "blocked")
                   and not row.get("waiting_on") for row in ancestors):
                rows.append({"item_id": node_id, "root_id": root["id"],
                             "created_at": node.get("created_at", node.get("updated_at", 0))})
    return rows


def _p0_next_rows(store, board, identity, *, include_refused=True):
    """P0 leaves a reservation may take now, in dispatch order.

    A leaf that already holds an open lease is not a candidate, except the one
    launch a crash left unbound (reserved or spawning intent, no fork yet), which
    the next reserve replays. Before 2026-11-18 the newest P0 leaf stayed first
    while its fork ran or its result awaited review, so every later reserve of
    both lanes was refused and no other fork started. Goals whose last launch was
    refused go last, so one failing goal does not hold the others back, and the
    ordinary lane skips them (``include_refused=False``): its dispatch goes on.
    """
    from .work_parallel import ACTIVE_STATES
    from .work_parallel_diagnosis import main_takeovers
    from .work_parallel_p0_outcomes import P0Outcomes, outcome_key
    rows = [row for row in _p0_runnable_leaves(store, board, identity)
            if not _stranded_item_pending(store, identity, row["item_id"])]
    if not rows:
        return rows
    side_doc = p0_state(store).read()
    replayable = {row["dispatch_name"] for row in side_doc["intents"].values()
                  if row["scope"] == identity and row["state"] in ("intent", "reserved", "spawning")}
    # A main takeover fences its item exactly as ledger admission does, so the
    # P0 lane does not pick an item reserve() can only refuse.
    leases = store.read()["leases"]
    fenced = {lease["item_id"] for lease in leases.values()
              if lease["scope"] == identity and lease["role"] in ("worker", "resume")
              and lease["state"] in ACTIVE_STATES
              and not (lease.get("dispatch_name") in replayable and lease.get("host_id") is None)}
    fenced |= set(main_takeovers(leases, identity))
    rows = [row for row in rows if row["item_id"] not in fenced]
    saved = P0Outcomes(store.path).read()["roots"]
    nodes = {node["id"]: node for node in board.get("nodes", [])}
    side = p0_state(store)

    def refused(row):
        root = nodes[row["root_id"]]
        marker = side.matching_active_marker(side_doc, identity, row["root_id"], root.get("created_at")) or {}
        key = outcome_key(identity, row["root_id"], marker.get("set_at") or 0)
        return (saved.get(key) or {}).get("refusal") is not None
    return sorted(rows, key=refused) if include_refused else [row for row in rows if not refused(row)]


def _p0_outcome_key(store, board, identity, item_or_root):
    """(outcome key, root id) of the active P0 marker over this item, or None."""
    from .work_parallel_p0_outcomes import outcome_key
    root = _root_for(board, item_or_root)
    side = p0_state(store)
    marker = side.matching_active_marker(side.read(), identity, root["id"], root.get("created_at"))
    return None if marker is None else (outcome_key(identity, root["id"], marker["set_at"]), root["id"])


def _p0_note_refusal(store, board, identity, item_id, code, detail):
    """Advisory: the exact reason a P0 launch did not happen. Never blocks the refusal."""
    from .work_parallel_p0_outcomes import P0Outcomes
    try:
        found = _p0_outcome_key(store, board, identity, item_id)
        if found is not None:
            P0Outcomes(store.path).note_refusal(found[0], item_id, code, detail)
    except Exception:  # noqa: BLE001 - the launch refusal itself still reaches the caller
        pass


def _p0_clear_refusal(store, board, identity, item_id):
    from .work_parallel_p0_outcomes import P0Outcomes
    try:
        found = _p0_outcome_key(store, board, identity, item_id)
        if found is not None:
            P0Outcomes(store.path).clear_refusal(found[0])
    except Exception:  # noqa: BLE001
        pass


def project(store, identity, board=None, *, host_view=False, caller_nonce=None, config=None):
    return _project(store, identity, board, host_view=host_view, caller_nonce=caller_nonce, config=config,
                    attachments=attachments, coordination=coordination, finalization=finalization,
                    native_evidence=native_evidence, p0_state=p0_state, recovery_state=recovery_state,
                    stranded=stranded, _approval_changed=_approval_changed, _launch_handoff_drift=_launch_handoff_drift,
                    _legacy_reviews=_legacy_reviews, _observe_supersessions=_observe_supersessions, _owner_classes=_owner_classes,
                    _p0_native_binding_matches=_p0_native_binding_matches, _parked_wait_marks=_parked_wait_marks, _resume_approval_error=_resume_approval_error,
                    _root_for=_root_for, _supersede_digest=_supersede_digest,
                    _superseding_lease=_superseding_lease, parked_wait_cleared=parked_wait_cleared, priority_diagnosis=priority_diagnosis,
                    _parked_chain_wait=_parked_chain_wait)


def _wait_lane_order(store, board, identity, rows):
    """Boosted launches first and parked slot holds; sidecar trouble falls back
    to the ordinary order and never blocks scheduling."""
    try:
        from .work_parallel import _p0_active_lease_ids, active_by_priority
        from .work_wait_schedule import WaitLane, held_out
        lane = WaitLane(store.path)
        ledger_document = store.read()
        lane.reconcile(board, ledger_document, identity)
        ordered, holds, _ = lane.order(rows, identity, ledger_document, board)
        if not holds:
            return ordered, []
        counts = active_by_priority(ledger_document["leases"],
                                    excluded_lease_ids=_p0_active_lease_ids(store.path), scope=identity)
        return held_out(ordered, holds, counts, ledger_document["policy"]["priority_limits"], store.total_limit)
    except Exception:
        return rows, []


def _wait_lane_consume(store, identity, lease, *, kind, outcome, ledger_before, ledger_after):
    """Consume the item's boost after the ledger commit that used it."""
    try:
        from .work_wait_schedule import WaitLane
        return WaitLane(store.path).consume(identity, lease["item_id"], lease, kind=kind, outcome=outcome,
                                            ledger_before=ledger_before, ledger_after=ledger_after)
    except Exception:
        return False


def priority_diagnosis(store, identity, board, *, ledger_document=None, now=None, caller_nonce=None,
                       goals_out=None):
    """Per-priority dispatch diagnosis shared by status, menu, web, REST and ctl.

    Read-only: the wait-lane holds are read without reconciling the sidecar.
    Any unreadable sidecar degrades to "no hold / no P0", never to a failure.
    ``goals_out`` receives the host-only P0 goal rows (titles, refusal detail).
    """
    from .work_parallel import (MAX_LEASES, _p0_active_lease_ids, bounded_open_leases, lease_bound_reached)
    from .work_parallel_diagnosis import diagnose
    from .work_parallel_p0_outcomes import P0Outcomes, goal_rows, public_row
    d = ledger_document if ledger_document is not None else store.read()
    p0_roots, p0_runnable, p0_markers = set(), set(), {}
    if board is not None:
        try:
            side = p0_state(store)
            side_state = side.read()
            for root in board.get("nodes", []):
                if root.get("parent_id") is None and root.get("status") != "done":
                    marker = side.matching_active_marker(side_state, identity, root["id"], root.get("created_at"))
                    if marker is not None:
                        p0_markers[root["id"]] = marker
            p0_roots = set(p0_markers)
            p0_runnable = {row["item_id"] for row in _p0_runnable_leaves(store, board, identity)}
        except Exception:
            p0_roots, p0_runnable, p0_markers = set(), set(), {}
    holds = {}
    if board is not None:
        try:
            from .work_wait_schedule import WaitLane
            _, holds, _ = WaitLane(store.path).order([], identity, d, board)
        except Exception:
            holds = {}
    try:
        stranded_items = {row["item_id"] for row in stranded(store).read()["rows"].values()
                          if row["scope"] == identity and row["decision_id"] is None
                          and row["state"] in ("intent", "pending")}
    except Exception:
        stranded_items = set()
    goals = []
    if p0_markers:
        try:
            mine = [key for key, row in d["leases"].items() if row.get("scope") == identity]
            goals = goal_rows(board, identity, p0_markers, d["leases"], runnable=p0_runnable,
                              stranded_items=stranded_items, outcomes=P0Outcomes(store.path).read(),
                              owner_classes=_owner_classes(store, mine, caller_nonce),
                              bound=lease_bound_reached(d["leases"]))
        except Exception:
            goals = []
    if goals_out is not None:
        from .runtime_paths import WORKSPACE_STATE_DIR
        from .work_parallel_p0_outcomes import handover_hint
        for row in goals:
            # How main hands a leaf it holds to a fork, for its one outcome notice.
            hint = handover_hint(WORKSPACE_STATE_DIR, row, d["version"])
            if hint:
                row["hint"] = hint
        goals_out.extend(goals)
    return diagnose(d, board, identity, p0_roots=p0_roots, p0_runnable=p0_runnable,
                    p0_active_ids=_p0_active_lease_ids(store.path), stranded_items=stranded_items,
                    holds=holds, now=time.time() if now is None else now, max_leases=MAX_LEASES,
                    bounded_open=bounded_open_leases(d["leases"]), p0_goals=[public_row(row) for row in goals],
                    total_limit=store.total_limit)


def priority_dispatch(store, identity, board, root_id, target):
    """What a priority change can truthfully say about the goal's fork (work_priority_command).

    Read after the change. A read that fails says "unknown"; it never undoes the change.
    """
    if target != "P0":
        return {"dispatch": "by_priority"}
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .work_parallel_p0_outcomes import dispatch_answer
    try:
        goals = []
        document = store.read()
        priority_diagnosis(store, identity, board, ledger_document=document, goals_out=goals)
        return dispatch_answer(next((row for row in goals if row["root_id"] == root_id), None),
                               state_dir=WORKSPACE_STATE_DIR, version=document["version"])
    except Exception:
        return {"dispatch": "unknown"}


def _p0_key_required(state):
    """Any nonterminal intent or open send depends on the existing key."""
    from .work_parallel_p0 import OPEN_INTENT_STATES, SEND_OPEN_STATES
    return (any(row["state"] in OPEN_INTENT_STATES for row in state["intents"].values())
            or any(row["state"] in SEND_OPEN_STATES for row in state["sends"].values()))


def _p0_key_ready(store, action):
    """Read-only key validation; never creates or rotates."""
    from .work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable
    try:
        return P0AssignmentKeyStore.beside_ledger(store.path).read()
    except P0AssignmentKeyUnavailable as error:
        raise WorkParallelError(
            "P0 assignment key recovery required; " + action + " blocked (" + error.reason + ")") from error


def _p0_key_for_admission(store, p0):
    """Create only after a locked zero-dependent check; otherwise validate."""
    if p0.has_key_dependency():
        return _p0_key_ready(store, "admission")
    from .work_p0_assignment_key import P0AssignmentKeyStore
    # Key-store publication is also exclusive. A concurrent first admission may
    # publish the same one-time file; it never replaces an existing value.
    return P0AssignmentKeyStore.beside_ledger(store.path).ensure_before_first_intent()


def _end_predecessor_continuation(store, p0, identity, item_id, continuation, predecessor_lease_id):
    """End the intent that launched the result this continuation replaces.

    A rework of a result that was itself a rework (or a stranded recovery of a
    recovery) finds its predecessor's intent of the same continuation still
    bound: it ends only with the predecessor's lease, which is retired after
    this continuation is reserved. Matching it as the one open intent refused
    every such roll-forward as "open P0 intent facts changed" (Andy 2026-11-20,
    n2471 gen-3). The predecessor holds no slot, so its intents end here.
    """
    from .work_parallel_p0 import OPEN_INTENT_STATES
    predecessor = store.read()["leases"].get(predecessor_lease_id)
    if predecessor is None or predecessor["slot"]:
        return
    state = p0.read()
    if any(row["scope"] == identity and row["item_id"] == item_id
           and row["continuation"] == continuation and row["lease_id"] == predecessor_lease_id
           and row["state"] in OPEN_INTENT_STATES for row in state["intents"].values()):
        p0.close_lease_intents(predecessor_lease_id, expected_version=state["version"])


def _p0_continuation_intent(store, board_store, identity, item_id, continuation,
                            predecessor_lease_id):
    """Create/reuse a durable intent only while the exact root is effectively P0."""
    board = board_store.read()
    root = _root_for(board, item_id)
    p0 = p0_state(store)
    if p0.effective_priority(identity, root, root.get("priority", "")) != "P0":
        return None
    _p0_key_for_admission(store, p0)
    _end_predecessor_continuation(store, p0, identity, item_id, continuation, predecessor_lease_id)
    state, intent = p0.create_intent({
        "scope": identity, "root_id": root["id"],
        "root_created_at": root["created_at"], "item_id": item_id,
        "continuation": continuation,
        "predecessor_lease_id": predecessor_lease_id,
    }, expected_version=p0.read()["version"])
    del state
    return intent


def _p0_native_binding_matches(intent, lease):
    """P0 rework uses a replacement-lease native name, not the intent name."""
    if intent["continuation"] == "reacquire" or lease.get("dispatch_name") == intent["dispatch_name"]:
        return True
    name = lease.get("agent_name") or lease.get("dispatch_name") or ""
    return (intent["continuation"] == "rework" and intent["state"] == "bound"
            and bool(lease.get("host_id"))
            and re.fullmatch(r"work-rework-" + re.escape(lease["id"]) + r"-a[1-9][0-9]*", name) is not None)


def _p0_approval_intent(store, board, lease):
    """Exact sidecar authorization for an already-launched P0 generation."""
    intent = p0_state(store).approval_intent(
        lease["id"], scope=lease["scope"], item_id=lease["item_id"])
    if intent is None:
        return None
    try:
        root = _root_for(board, lease["item_id"])
    except WorkParallelError:
        return None
    if (root["id"] != intent["root_id"]
            or root.get("created_at") != intent["root_created_at"]):
        return None
    return intent


def _approval_current(store, board, lease):
    """Validate only the assigned root generation, not unrelated board edits."""
    if _p0_approval_intent(store, board, lease) is not None:
        return True
    coord = coordination(store)
    assignment = coord.read().get("runs", {}).get(lease["id"])
    if assignment is None:
        # Compatibility for leases minted by an older live build.
        return board["version"] == lease["plan_version"] and candidate(
            board, lease["item_id"], lease["priority"], lease["role"])["approved"]
    root = _root_for(board, lease["item_id"])
    if root["id"] != assignment["root_id"]:
        return False
    approval = _reconcile_root(coord, board, root["id"], lease["scope"])
    return (approval["approved"] and approval["generation"] == assignment["approval_generation"]
            and approval["fingerprint"] == assignment["fingerprint"])


def _root_approved(store, board, lease):
    """Whether the lease's goal may run now: approved for execution, or an exact P0 launch.

    Unlike _approval_current it ignores scope edits made since the assignment
    (user 2026-11-19): an in-flight assignment is never stranded by them; main
    judges its result, and the review shows ``approval_changed``.
    """
    if _p0_approval_intent(store, board, lease) is not None:
        return True
    try:
        root = _root_for(board, lease["item_id"])
    except WorkParallelError:
        return False
    return tree.root_phase(board, root["id"]) == "executing"


def _native_resume_delivered(host, lease):
    """The trusted mod observed the native operation for this bound worker."""
    return (_internal_host(host) and host.get("state") == "native_resume_delivered"
            and bool(lease["host_id"]) and host.get("host_id") == lease["host_id"]
            and lease["role"] in ("worker", "resume"))


def _resume_approval_error(store, board, lease, *, native_delivered=False):
    item_id = lease["item_id"]
    item = next((node for node in board.get("nodes", []) if node["id"] == item_id), None)
    if item is None:
        return f"Work item {item_id} was removed from the board; its worker cannot resume"
    if item.get("status") == "done":
        return f"Work item {item_id} is already completed; its worker cannot resume"
    if not native_delivered and not _root_approved(store, board, lease):
        root = _root_for(board, item_id)
        return (f"Goal {root['id']} for Work item {item_id} is not approved for execution; "
                "approve the goal before resuming the worker")
    return ""


def _approval_changed(cstate, board, lease_id):
    """Read-only: the goal's scope no longer matches the run's assignment fingerprint.

    Compared against the board itself, so it is current before any reconcile
    has moved the stored approval generation. A removed goal counts as changed.
    """
    if not board:
        return False
    run = (cstate.get("runs") or {}).get(lease_id)
    if run is None:
        run = next((entry["run"] for entry in reversed(cstate.get("archive") or [])
                    if entry.get("run", {}).get("lease_id") == lease_id), None)
    if run is None or not run.get("fingerprint"):
        return False
    try:
        return _root_scope_digest(board, run["root_id"]) != run["fingerprint"]
    except WorkParallelError:
        return True


def _completion_receipt_recorded(store, lease):
    run = coordination(store).read().get("runs", {}).get(lease["id"]) or {}
    recorded = run.get("exit") or {}
    return recorded.get("kind") == "completion" and digest(recorded.get("digest"))


def _worker_event(store, board_store, lease, args, review_min=0):
    event = args.get("event")
    if event == "review" or lease["role"] == "reviewer":
        raise WorkParallelError("reviewer reports are retired; main reviews completed results")
    if event not in ("question", "result", "completion", "handoff"):
        raise WorkParallelError("worker may only report question, completion or handoff")
    # Reporting existing evidence does not admit execution. A native manual
    # resume can deliver while slot bookkeeping stays parked at the configured
    # cap; that worker still reports through its exact authenticated capability.
    parked_report = (lease["state"] == "waiting_input" and not lease["slot"]
                     and lease.get("artifact") is None and lease.get("host_id") is not None)
    parked_handoff = event == "handoff" and parked_report
    if not parked_report and (lease["state"] != "running" or not lease["slot"]):
        raise WorkParallelError("worker lease is not active")
    # A report is never refused because the goal's scope was edited after the
    # assignment (user 2026-11-19; Celly lost 10 completions to it): main
    # reviews the result, which shows approval_changed.
    evidence = args.get("evidence")
    # A report is communication to main: its shape never refuses delivery
    # (user 2026-12-18, Test1 n294 "handoff proof required"). The shaping is
    # done before any write, so the ledger half always has its text and the
    # Prody 2026-11-22 n1076 split (receipt stored, ledger refused) cannot recur.
    from .work_parallel_report_shape import completion_detail, completion_report, handoff_report
    shape_notes = []
    review_text = ""
    if event in ("result", "completion"):
        # The one exception (user 2026-12-29): a completion with fewer review
        # records than work_fork_review_min goes back to the fork, with the ways
        # around it (work_fork_reviews). Nothing is written and the lease keeps
        # running. A retry of a completion whose receipt is already durable only
        # finishes the ledger half, so it is not held.
        from .work_fork_reviews import returned, settled, shortage, take, with_records
        lacking = shortage(args.get("detail"), review_min)
        if lacking and not _completion_receipt_recorded(store, lease) and returned(lease["id"]):
            raise WorkParallelError(lacking)
        # The records go into the receipt's verification text below, whatever
        # shape the rest of the detail has.
        detail, review_text = take(args.get("detail"), review_min)
        args = {**args, "detail": detail}
        args, shape_notes = completion_report(lease, args, evidence)
        evidence = args["evidence"]
    elif event == "handoff":
        handoff_body, evidence = handoff_report(lease, args.get("detail"), evidence)
    artifact = args.get("artifact")
    coord = coordination(store)
    # The authenticated capability proves the ledger binding. Complete a
    # coordination bind lost between the two stores before any receipt below
    # moves the run past "reserved", where it could never be bound again.
    _repair_lost_coordination_bind(store, lease)
    assignment = coord.read().get("runs", {}).get(lease["id"])
    workflow_report = None
    if event in ("result", "completion", "review"):
        if event != "review":
            # Approval workflow (spec 4.6): a missing linked QA, a missing
            # evidence file or a wrong hash refuses the report before any write.
            from .work_workflow_parallel import report_check
            try:
                workflow_report = report_check(board_store, lease, args)
            except tree.WorkPlanError as error:
                raise WorkParallelError(str(error)) from None
        kind = "review" if event == "review" else "completion"
        if assignment is not None:
            if workflow_report is not None:
                detail = with_records(workflow_report["receipt_detail"], review_text)
            else:
                detail, note = completion_detail(lease, args.get("detail"), evidence)
                detail = with_records(detail, review_text)
                if note:
                    shape_notes.append(note)
            cstate = coord.read()
            prior_exit = (cstate.get("runs", {}).get(lease["id"]) or {}).get("exit") or {}
            # Celly 2026-12-01 (n181/n192/n182): when a previous attempt wrote the
            # durable completion receipt and then failed on the ledger half (for
            # example "byte limit"), the lease stayed running+slot with its token
            # intact. Do not reject a retry with "completed run exit receipt is
            # final": preserve that immutable receipt and finish the ledger half.
            if not (kind == "completion" and prior_exit.get("kind") == "completion"
                    and digest(prior_exit.get("digest"))):
                coord.persist_receipt(lease["id"], kind, detail, expected_version=cstate["version"])
        # The completion receipt is final. Retry only the ledger write with a
        # fresh version; replaying the coordination write cannot succeed.
        d, _ = _retry_conflict(lambda: store.report_completion(
            lease["id"], plan_version=lease["plan_version"], artifact=artifact,
            evidence=evidence, expected_version=store.read()["version"]), attempts=4)
        if workflow_report is not None:
            from .work_workflow_parallel import report_record
            usage = args.get("usage") if isinstance(args.get("usage"), dict) else {}
            report_record(board_store, workflow_report, lease,
                          {key: usage[key] for key in ("model", "main_model", "tokens", "seconds")
                           if type(usage.get(key)) in (str, int, float)})
    elif event == "question":
        return _worker_question(store, board_store, lease, coord, assignment, args, evidence)
    else:
        receipt_digest = args.get("detail_digest")
        if assignment is not None:
            cstate = coord.read()
            _, receipt_digest = coord.persist_receipt(lease["id"], "handoff", handoff_body,
                                                      expected_version=cstate["version"])
        elif not digest(receipt_digest):
            import hashlib
            receipt_digest = hashlib.sha256(json.dumps(handoff_body, ensure_ascii=False, sort_keys=True)
                                            .encode("utf-8")).hexdigest()
        if parked_handoff:
            d, _ = _retry_conflict(lambda: store.retire_parked(
                lease["id"], proof=evidence, expected_version=store.read()["version"]))
        else:
            d, _ = store.report_handoff(lease["id"], plan_version=lease["plan_version"],
                                        receipt_digest=receipt_digest, proof=evidence,
                                        expected_version=store.read()["version"])
    if event == "handoff":
        side = p0_state(store)
        side.close_lease_intents(lease["id"], expected_version=side.read()["version"])
    result = {"lease_id": lease["id"], "version": d["version"], "item_id": lease["item_id"],
              "state": d["leases"][lease["id"]]["state"], "slot_released": True}
    from .work_fork_api_retry import fork_transcript
    from .work_fork_usage import record as record_tokens
    record_tokens(board_store, lease, fork_transcript)
    if event in ("result", "completion"):
        settled(lease["id"])
    if shape_notes:
        result["notes"] = shape_notes
    return result


# The host binds a fork's lease only after $.agent.spawn returns its native id,
# and the fork can report before that: a fork answered in 1.4 s and in 0.1 s
# was refused "worker lease is not active" while its lease was still reserved
# (real-CLI run 2026-12-09, bound 1.43 s after reserve). A report on an unbound
# reservation waits for the bind; the router serves requests on threads, so the
# host's bind call is not held behind it.
REPORT_BIND_WAIT_SECONDS = 30.0
REPORT_BIND_POLL_SECONDS = 0.2


def _awaiting_bind(lease):
    return lease["state"] == "reserved" and lease["slot"] is True and lease.get("host_id") is None


def _bind_pending_text():
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .work_workflow_prompts import render
    return render(WORKSPACE_STATE_DIR, "worker_report_bind_pending")[0]


def _wait_for_bind(store, lease, token, bind_wait, clock, sleep):
    """The lease once its host bind lands, or once ``bind_wait`` seconds pass.

    Raises when the reservation is released or its capability rotates meanwhile
    (a denied launch, a new rework attempt): this token no longer reports.
    """
    deadline = clock() + bind_wait
    while _awaiting_bind(lease) and clock() < deadline:
        sleep(REPORT_BIND_POLL_SECONDS)
        lease = store.read()["leases"].get(lease["id"])
        if not lease or not worker_token_matches(lease, token):
            raise WorkParallelError("invalid or revoked worker capability")
    return lease


def report(args, board_store, config, *, bind_wait=None, on_bind_wait=None, clock=time.monotonic, sleep=time.sleep):
    """Capability-scoped worker report; no conversation or host identity needed.

    ``on_bind_wait(lease_id, seconds, bound)`` is told how long a report on an
    unbound reservation waited. ``bind_wait`` defaults to REPORT_BIND_WAIT_SECONDS.
    """
    from .work_fork_reviews import minimum
    store = ledger()
    d = store.read()
    token = args.get("worker_token")
    lease = d["leases"].get(args.get("lease_id"))
    if not lease or not worker_token_matches(lease, token):
        raise WorkParallelError("invalid or revoked worker capability")
    if _awaiting_bind(lease):
        started = clock()
        lease = _wait_for_bind(store, lease, token, REPORT_BIND_WAIT_SECONDS if bind_wait is None else bind_wait,
                               clock, sleep)
        if on_bind_wait is not None:
            on_bind_wait(lease["id"], clock() - started, not _awaiting_bind(lease))
        if _awaiting_bind(lease):
            raise WorkParallelError(_bind_pending_text())
    from .work_parallel import _p0_active_lease_ids
    review_min = minimum(config if isinstance(config, dict) else None, lease,
                         p0=lease["id"] in _p0_active_lease_ids(store.path))
    return json.dumps(_worker_event(store, board_store, lease, args, review_min), ensure_ascii=False)


def worker_capability_scope(args):
    """Conversation scope proven by a valid worker capability, or None.

    Read-only Work status tools use this only when the Claude tool hook did not
    attach session_id (e.g. a compacted or resumed fork whose gate could not
    classify the agent). The lease capability is scoped to the conversation
    that reserved it; an invalid or revoked token never grants a shared fallback.
    """
    lease_id = args.get("lease_id")
    token = args.get("worker_token")
    if not isinstance(lease_id, str) or not lease_id or not isinstance(token, str) or not token:
        return None
    try:
        lease = ledger().read()["leases"].get(lease_id)
    except Exception:
        return None
    if not isinstance(lease, dict) or not worker_token_matches(lease, token):
        return None
    scope = lease.get("scope")
    if isinstance(scope, str) and scope.startswith("claude:"):
        return scope
    return None


def _authenticated_host_read(args, config):
    if not isinstance(args.get("_host"), dict):
        return False
    try:
        host, _ = host_context(args, config)
    except (ValueError, OSError):
        return False
    return host.get("agent_id") is None


def _p0_send_reported_after(store, send):
    """True when the worker reported on this lease after the P0 send child was made."""
    rows = coordination(store).read().get("receipts", {}).values()
    return any(row["lease_id"] == send["lease_id"] and row["kind"] in ("question", "completion", "handoff")
               and row["created_at"] > send["created_at"] for row in rows)


def _internal_host(host):
    return host.get("agent_id") is None and host.get("internal") is True


def host_context(args, config):
    """Authenticate the packaged host bridge, NOT model-provided identity flags.

    Deployment must provision a random host token out of band to the router and
    mod's api.hostToken. No token or failed capability check means fail closed.
    This is not a shell/filesystem sandbox: a process able to read that secret
    can impersonate the bridge. Never put the token in a schema or model result.
    """
    private = config.get("work_parallel_host", {})
    host = args.get("_host")
    secret = private.get("token")
    if secret is None:
        from .work_parallel_host import host_token
        secret = host_token()
    if (not isinstance(host, dict) or not isinstance(secret, str) or len(secret) < 32
            or not isinstance(host.get("token"), str)
            or not hmac.compare_digest(secret, host["token"])):
        raise WorkParallelError("authenticated parallel host required")
    return host, private.get("capability_ready", True) is True


def parked_wait_projection(store, board_store, scope, released_items, ledger_version=None):
    """Bounded host pre-read for side-released waits; never an execution proof."""
    require(text(scope, 200) and type(released_items) is list
            and len(released_items) <= 16, "released wait projection")
    clean = []
    for value in released_items:
        require(type(value) is dict and set(value) == {"item_id", "root_id"}
                and text(value["item_id"], 200) and text(value["root_id"], 200),
                "released wait projection row")
        clean.append(value)
    ledger_state = store.read()
    if ledger_version is not None and ledger_version != ledger_state["version"]:
        return None
    board = board_store.read()
    nodes = {row["id"]: row for row in board.get("nodes", [])}
    rows = []
    for value in clean:
        node = nodes.get(value["item_id"])
        if node is None:
            continue
        root = node
        while root.get("parent_id") is not None:
            root = nodes.get(root["parent_id"])
            if root is None:
                break
        if root is None or root["id"] != value["root_id"]:
            continue
        matches = [lease for lease in ledger_state["leases"].values()
                   if lease["scope"] == scope and lease["item_id"] == value["item_id"]
                   and lease["role"] in ("worker", "resume")
                   and lease["state"] == "waiting_input" and lease["slot"] is False]
        if len(matches) != 1:
            continue
        lease = matches[0]
        rows.append({"item_id": value["item_id"], "root_id": value["root_id"],
                     "lease_id": lease["id"], "state": "waiting_input", "slot": False})
    return {"ledger_version": ledger_state["version"], "rows": rows}


def _adopt_lineage_p0(store, board_store, identity, log=None):
    """Carry P0 markers to this session from the sessions continuing its board.

    The authenticated host's status read runs this before projecting, so P0
    survives a native parked continuation instead of reading canonical P1
    (Celly 2026-11-23). Only a board store that knows its lineage takes part;
    a failed adoption leaves every store unchanged and is logged.
    """
    scopes_of = getattr(board_store, "lineage_scopes", None)
    if scopes_of is None:
        return
    try:
        scopes = scopes_of()
        if len(scopes) <= 1:
            return
        board = board_store.read()
        side = p0_state(store)
        adopted = side.adopt_lineage_markers(identity, scopes, board,
                                             expected_version=side.read()["version"])
    except WorkParallelConflict:
        return  # another writer moved the sidecar; the next status read retries
    except (WorkParallelError, tree.WorkPlanError, OSError, ValueError) as error:
        if log is not None:
            log("WARN", "work_p0_lineage_adopt_failed error=" + type(error).__name__ + ": " + str(error)[:200])
        return
    if adopted and log is not None:
        log("INFO", "work_p0_lineage_adopted roots=" + ",".join(row["root_id"] for row in adopted))


def _add_lineage_leases(view, store, board_store, identity, board, log=None):
    """Show a continued conversation where its predecessor's forks worked."""
    try:
        rows = lineage_leases(store.read(), board_store, identity, board)
    except (WorkParallelError, tree.WorkPlanError, OSError, ValueError) as error:
        if log is not None:
            log("WARN", "work_lineage_leases_failed error=" + type(error).__name__ + ": " + str(error)[:200])
        return
    if rows:
        view["lineage_leases"] = rows
        view["lineage_leases_note"] = _lineage_note()


def _lineage_note():
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .work_workflow_prompts import render
    try:
        return render(WORKSPACE_STATE_DIR, "lineage_leases_note")[0]
    except Exception:  # noqa: BLE001 - an unreadable override never hides the rows
        return render(None, "lineage_leases_note")[0]


def _board_or_none(board_store):
    try:
        return board_store.read()
    except Exception:
        return None


def _caller_attachment_owner(store, host, conversation):
    """This host's exactly attached launcher owner, or None (fallback stays below)."""
    return attachments(store).caller_owner(conversation, host.get("launch_nonce"))


def _owner_from_host(host, conversation):
    """The launcher process that owns this conversation's leases, when provable.

    The router's bound scope names the launcher of its current conversation;
    it is used only when that conversation is the one reserving, so a lease is
    never attributed to a different session's process.
    """
    pid = host.get("session_pid")
    identity = host.get("session_process_identity")
    if type(pid) is not int or pid <= 0:
        try:
            from .runtime_paths import ROUTER_INSTANCE_DIR
            scope = json.loads((Path(ROUTER_INSTANCE_DIR) / "compaction-scope.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(scope, dict) or str(scope.get("runtime")) + ":" + str(scope.get("session_id")) != conversation:
            return None
        pid = scope.get("launcher_pid")
        if type(pid) is not int or pid <= 0:
            return None
        identity = process_identity(pid)
    return {"session_pid": pid, "identity": identity if isinstance(identity, str) else None}


def _proven_owner(host, conversation):
    """The live launcher that owns ``conversation``, proven exactly now, or None.

    Either the authenticated host names its session process (session_pid, and
    the birth identity it observed when it gives one), or the router's bound
    scope names exactly this conversation and its launcher. In both cases the
    process must be alive: its birth identity is observable now and, when the
    host stated one, equal to it. A request for another conversation (ctl or
    REST for a session this router is not bound to), an unbound router, or a
    dead or unobservable launcher proves nothing.
    """
    pid = host.get("session_pid")
    claimed = host.get("session_process_identity")
    if type(pid) is not int or pid <= 0:
        claimed = None
        try:
            from .runtime_paths import ROUTER_INSTANCE_DIR
            scope = json.loads((Path(ROUTER_INSTANCE_DIR) / "compaction-scope.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if (not isinstance(scope, dict) or not scope.get("session_id")
                or str(scope.get("runtime")) + ":" + str(scope.get("session_id")) != conversation):
            return None
        pid = scope.get("launcher_pid")
        if type(pid) is not int or pid <= 0:
            return None
    observed = process_identity(pid)
    if not isinstance(observed, str) or not observed:
        return None
    if claimed is not None and claimed != observed:
        return None
    return {"session_pid": pid, "identity": observed}


def _workspace_failure(store, identity, code, item_id, log, detail):
    """Durable fixed code (workspace failure log) and Git's own text in the router log."""
    try:
        from .work_parallel_failures import WorkParallelFailureLog
        key = "ws:" + hashlib.sha256((code + "\0" + str(item_id or "-")).encode("utf-8")).hexdigest()[:32]
        WorkParallelFailureLog.workspace_beside(store.path).record(identity, code, dedup_key=key)
    except Exception:  # noqa: BLE001 - the record is advisory; the refusal below still happens
        pass
    if log is not None:
        try:
            log("WARN", "work_workspace_failed code=" + code + " item=" + str(item_id or "-")[:40]
                + " detail=" + json.dumps(str(detail)[:600], ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass


def _retry_conflict(write, attempts=3):
    for attempt in range(attempts):
        try:
            return write()
        except WorkParallelConflict:
            if attempt == attempts - 1:
                raise


def _release_failed_reservation(store, ident, p0_intent, *,
                                reason="workspace preparation failed before launch",
                                preserve_on_lease_failure=False):
    """Undo one reservation that never launched: lease, coordination run, P0 intent.

    Each half is checked first and skipped when it is already gone (the orphan
    reconciliation may have taken it). Returns what could not be undone.
    """
    left = []
    try:
        def release():
            current = store.read()
            lease = current["leases"].get(ident)
            if lease is None:
                return
            if lease["state"] == "reserved" and lease["host_id"] is None:
                store.release_unbound(ident, proof=reason, expected_version=current["version"])
            elif preserve_on_lease_failure:
                raise WorkParallelConflict("reservation bound before release")
        _retry_conflict(release)
    except Exception:  # noqa: BLE001
        left.append("lease")
        if preserve_on_lease_failure:
            return left
    coord = coordination(store)
    try:
        def cancel():
            current = coord.read()
            run_row = current["runs"].get(ident)
            if run_row is not None and run_row["state"] == "reserved" and run_row["agent_id"] is None:
                coord.cancel_reserved(ident, outcome=reason, expected_version=current["version"])
        _retry_conflict(cancel)
    except Exception:  # noqa: BLE001
        left.append("coordination")
    if p0_intent is not None:
        side = p0_state(store)
        try:
            def unreserve():
                current = side.read()
                row = current["intents"].get(p0_intent["intent_id"])
                if row is not None and row["state"] == "reserved" and row["lease_id"] == ident:
                    side.release_reservation(row["intent_id"], ident, expected_version=current["version"])
            _retry_conflict(unreserve)
        except Exception:  # noqa: BLE001
            left.append("p0_intent")
    return left


ENDED_LEASE_STATES = ("done", "orphaned", "unreported")


P0_ENDED_BEFORE_LAUNCH = "P0 ended before launch"


def _p0_launch_lock(store):
    """Serialize spawn authorization and ended-reservation cleanup across hosts."""
    return exclusive_file_lock(Path(store.path).with_name("work-p0-launch"))


def _release_unlaunched_ended_p0(store, identity):
    """Release P0 reservations that never launched and whose root is no longer P0.

    Only the P0 lane replays a reserved P0 intent, and it reads only active P0
    roots; the ordinary lane sees the item fenced by that lease. A marker
    cleared before the launch therefore left the slot reserved with no fork
    (Celly 2026-11-22 n1326). A ``reserved`` intent has started no fork (the
    ``spawning`` transition precedes every native spawn), so its lease,
    coordination run and reservation are undone; the item stays queued.
    """
    side = p0_state(store)
    side_doc = side.read()
    leases = store.read()["leases"]
    released = []
    for row in list(side_doc["intents"].values()):
        if row["scope"] != identity or row["state"] != "reserved" or row["lease_id"] is None:
            continue
        lease = leases.get(row["lease_id"])
        if (lease is None or lease["state"] != "reserved" or lease["host_id"] is not None
                or lease.get("dispatch_name") != row["dispatch_name"]):
            continue
        if side.matching_active_marker(side_doc, identity, row["root_id"], row["root_created_at"]):
            continue
        with _p0_launch_lock(store):
            current = side.read()
            if (current["intents"].get(row["intent_id"]) != row
                    or side.matching_active_marker(current, identity, row["root_id"], row["root_created_at"])):
                continue
            left = _release_failed_reservation(store, row["lease_id"], row,
                                               reason=P0_ENDED_BEFORE_LAUNCH,
                                               preserve_on_lease_failure=True)
            released.append((row["lease_id"], left))
    return released


def _close_ended_p0_intents(store, p0, identity, item_id):
    """Close this item's open P0 intents whose lease has ended (or is gone).

    An orphan sweep, a finalized review or a release ends a lease without the
    host event that closes its intent. create_intent then returned that stale
    bound intent, the reserve reused its old run, and every P0 launch of the
    item failed (Andy 2026-11-19: n2471, n2452 "coordination persistence failed").
    """
    leases = store.read()["leases"]
    for row in list(p0.read()["intents"].values()):
        if (row["scope"] != identity or row["item_id"] != item_id or row["lease_id"] is None
                or row["state"] not in ("reserved", "spawning", "bound")):
            continue
        lease = leases.get(row["lease_id"])
        if lease is None or lease["state"] in ENDED_LEASE_STATES:
            p0.close_lease_intents(row["lease_id"], expected_version=p0.read()["version"])


def _reserve_assignment(store, board_store, identity, host, version, *, item_id=None,
                        role="worker", p0_only=False, log=None, review_min=None):
    _repair_no_report_rows(store, identity)
    _release_unlaunched_ended_p0(store, identity)
    board = board_store.read()
    p0 = p0_state(store)
    p0_intent = None
    if item_id is None:
        p0_rows = _p0_next_rows(store, board, identity, include_refused=p0_only)
        if p0_rows:
            item_id = p0_rows[0]["item_id"]
        elif p0_only:
            raise WorkParallelError("no eligible candidate")
        else:
            rows = [row for row in tree.runnable_leaves(board)
                    if not _stranded_item_pending(store, identity, row["item_id"])]
            if not rows:
                raise WorkParallelError("no eligible candidate")
            from .work_wait_schedule import hold_for_reworks
            rows, held_rework = hold_for_reworks(
                store, identity, rows, p0.active_lease_ids(),
                read_reviews=lambda: finalization(store).read()["reviews"].values(),
                approval_error=lambda old: _resume_approval_error(store, board, old))
            if not rows:
                raise WorkParallelError("no eligible candidate: next " + "/".join(held_rework)
                                        + " slot held for accepted rework")
            rows, held = _wait_lane_order(store, board, identity, rows)
            if not rows:
                raise WorkParallelError(
                    "the next " + "/".join(held) + " slot is kept for a released parked worker; "
                    "main resumes it with SendMessage")
            candidates = [candidate(board, row["item_id"], row["priority"], role)
                          for row in rows]
    if item_id is not None:
        details = _item_details(board).get(item_id)
        if details is None:
            raise WorkParallelError("unknown Work item")
        nodes = {node["id"]: node for node in board["nodes"]}
        current = nodes[item_id]
        while current["parent_id"] is not None:
            current = nodes[current["parent_id"]]
        priority = tree.effective_priority(current.get("priority"))
        root = current
        while root["parent_id"] is not None:
            root = nodes[root["parent_id"]]
        if board.get("workflows") and workflow_gate(board, root["id"]):
            from .work_workflow import gate_text
            raise WorkParallelError(f"Work item {item_id} cannot dispatch: "
                                    + gate_text(root["id"], workflow_gate(board, root["id"])))
        effective = p0.effective_priority(identity, root, priority)
        if effective == "P0":
            # Key creation precedes the first durable launch intent. While any
            # dependent intent/send exists, a missing/unreadable key is
            # recovery_required and is never recreated or rotated.
            _p0_key_for_admission(store, p0)
            _close_ended_p0_intents(store, p0, identity, item_id)
            _, p0_intent = p0.create_intent({
                "scope": identity, "root_id": root["id"],
                "root_created_at": root["created_at"], "item_id": item_id,
                "continuation": "initial", "predecessor_lease_id": None,
            }, expected_version=p0.read()["version"])
            priority = "P1"
        elif p0_only:
            raise WorkParallelError("no eligible candidate")
        candidates = [candidate(board, item_id, priority, role)]
        refusal = dispatch_refusal(board, item_id)
        if refusal and p0_intent is None:
            raise WorkParallelError(refusal)
        if _stranded_item_pending(store, identity, item_id):
            raise WorkParallelError("Work item " + item_id + " has a stranded result awaiting main's "
                                    "decision; rework it from the review instead of dispatching again")
    token = None if p0_intent is not None else secrets.token_hex(32)
    dispatch = p0_intent["dispatch_name"] if p0_intent is not None else host.get("dispatch_name")
    ident = None
    if p0_intent is not None and p0_intent["lease_id"] is not None:
        d = store.read()
        existing = d["leases"].get(p0_intent["lease_id"])
        require(existing is not None and existing["scope"] == identity
                and existing["item_id"] == p0_intent["item_id"]
                and existing.get("dispatch_name") == p0_intent["dispatch_name"]
                and p0_intent["state"] in ("reserved", "spawning", "bound"),
                "P0 intent lease identity")
        # A bound P0 intent already owns a live worker lease (for example when
        # the host pump bound the item concurrently with a manual reserve call,
        # Celly 2026-11-26 n1600). Refuse cleanly instead of falling through to
        # coord.record_assignment and reporting a misleading manifest failure.
        if p0_intent["state"] == "bound" or existing.get("host_id") is not None:
            raise WorkParallelError(
                f"Work item {existing['item_id']} already has bound lease {existing['id']} "
                f"({existing['state']}; agent {existing.get('host_id') or 'bound'})"
            )
        ident = existing["id"]
    elif p0_intent is not None:
        # Crash recovery precedes a new reserve: adopt only the one exact legacy
        # reservation carrying this durable intent's derived dispatch name.
        _, adopted = p0.adopt_reserved(
            p0_intent["intent_id"], store.read()["leases"],
            expected_version=p0.read()["version"])
        if adopted is not None:
            p0_intent = adopted
            ident = adopted["lease_id"]
            d = store.read()
    displaced = []
    if ident is None:
        d, ident = store.reserve(
            candidates, scope=identity, expected_version=version,
            dispatch_name=dispatch, report_hash=None if token is None else hash_worker_token(token),
            owner=_caller_attachment_owner(store, host, identity) or _owner_from_host(host, identity),
            admission_bypass="p0" if p0_intent is not None else None,
            p0_intent=p0_intent,
            preemptible=(host.get("preemptible") if p0_intent is None and role == "worker" else None),
            preempted=displaced, review_min=review_min,
        )
        for row in displaced:
            coord = coordination(store)
            if row["id"] in coord.read().get("runs", {}):
                cstate = coord.read()
                coord.cancel_reserved(row["id"], outcome="higher-priority Work item took the delayed slot before launch",
                                      expected_version=cstate["version"])
            from .work_fork_start_trace import record_release
            record_release(board_store, row["item_id"], row["id"], log=log)
        if p0_intent is not None:
            try:
                _, p0_intent = p0.adopt_reserved(
                    p0_intent["intent_id"], d["leases"],
                    expected_version=p0.read()["version"])
            except Exception as error:
                # The ledger reservation is durable but sidecar adoption is
                # ambiguous. Never guess native absence from host_id=None or
                # release it here; exact-dispatch replay/absence recovery owns it.
                raise WorkParallelError(
                    "P0 intent persistence outcome unknown; recovery required") from error
    lease = d["leases"][ident]
    item = _item_details(board).get(lease["item_id"], {})
    # Pin semantic approval independently of the board's global CAS version.
    # A known assignment write failure follows the accepted exact rollback:
    # release the still-unbound lease and cancel its intent.
    coord = coordination(store)
    try:
        root = _root_for(board, lease["item_id"])
        cstate = coord.read()
        existing_run = cstate["runs"].get(ident)
        if existing_run is not None and existing_run["state"] == "reserved" and existing_run.get("agent_id") is None:
            # A replay of this exact unbound reservation keeps the assignment it
            # was given; a scope edit since must not turn the replay into a
            # "different manifest" refusal that releases the reservation.
            require(existing_run["scope"] == identity and existing_run["item_id"] == lease["item_id"]
                    and existing_run["root_id"] == root["id"], "assignment belongs to another item")
        else:
            approval = _reconcile_root(coord, board, root["id"], identity)
            cstate = coord.read()
            created_at = (existing_run["reserved_at"] if existing_run is not None else time.time())
            coord.record_assignment(identity, ident, {
                "item_id": lease["item_id"], "root_id": root["id"],
                "priority": lease["priority"], "role": lease["role"], "generation": 1,
                "approval_generation": max(1, approval["generation"]),
                "assigned_todos": [lease["item_id"]],
                "fingerprint": approval["fingerprint"], "workspace": None,
                "created_at": created_at,
            }, expected_version=cstate["version"],
                dispatch_without_approval=p0_intent is not None, p0_intent=p0_intent)
    except Exception as error:
        current = store.read()
        if current["leases"].get(ident, {}).get("host_id") is None:
            store.release_unbound(ident, proof="coordination persistence failed: " + type(error).__name__,
                                  expected_version=current["version"])
        if p0_intent is not None:
            try:
                p0.transition_intent(p0_intent["intent_id"], "cancelled",
                                     expected_version=p0.read()["version"])
            except WorkParallelError:
                pass
        # The cause goes with the refusal (Andy and Celly 2026-11-19: the bare
        # message hid "assignment already exists with a different manifest").
        raise WorkParallelError("coordination persistence failed; reservation released: "
                                + _clip(type(error).__name__ + ": " + str(error), 300)) from error
    workspace = None
    from .work_parallel_workspace import assignment_repo
    workspace_repo = assignment_repo(d["leases"], lease, host.get("workspace_repo"))
    if workspace_repo:
        from .work_parallel_workspace import DUBIOUS_OWNERSHIP, WorkspaceError, prepare
        prepared = False
        try:
            workspace = prepare(workspace_repo, ident)
            prepared = True
            # Device-wide files: an unrelated write may move either version
            # between the reads; a conflict is retried, never a failure.
            def attach_lease():
                return store.attach_workspace(ident, workspace, expected_version=store.read()["version"])
            d, _ = _retry_conflict(attach_lease)
            binding = {key: workspace[key] for key in ("path", "branch", "head")}
            _retry_conflict(lambda: coord.attach_workspace(ident, binding,
                                                           expected_version=coord.read()["version"]))
        except Exception as error:
            detail = str(error) or type(error).__name__
            clean = isinstance(error, WorkspaceError) and error.clean and not prepared
            code = ("workspace_prepare_retained" if not clean
                    else "workspace_git_untrusted" if DUBIOUS_OWNERSHIP in detail
                    else "workspace_prepare_failed")
            if p0_intent is not None and prepared:
                # The worktree is complete and verified; only attaching it
                # failed. The next P0 pump replays this exact lease, and prepare
                # returns the same worktree from its manifest.
                _workspace_failure(store, identity, code, lease["item_id"], log, detail)
                raise WorkParallelError(
                    "P0 workspace preparation outcome unknown; recovery required") from error
            # Nothing has launched: the native spawn starts only after this
            # returns (P0: after p0_launch_spawning). The lease, its coordination
            # run and a P0 intent are released, so no slot stays held and the
            # item stays queued. A worktree written before the failure is kept
            # on disk, never reused or removed. Celly 2026-11-17: these halves
            # stayed reserved, and P0 retried the same failing lease forever.
            left = _release_failed_reservation(store, ident, p0_intent)
            _workspace_failure(store, identity, code, lease["item_id"], log,
                               detail + (" · not undone: " + ", ".join(left) if left else ""))
            raise WorkParallelError(
                code + ": workspace preparation failed; reservation released"
                + (" except " + ", ".join(left) + " (orphan reconciliation retries it)" if left else "")
                + ", item stays queued: " + detail[:300]) from error
    if p0_intent is None:
        _wait_lane_consume(store, identity, d["leases"][ident], kind="reserve", outcome="native_bound",
                           ledger_before=version, ledger_after=d["version"])
    from .work_sow_revision import reference_projection
    result = {"lease_id": ident, "version": d["version"], "plan_version": board["version"],
              "workspace": workspace, "priority": lease["priority"],
              "role": lease["role"], "generation": 1,
              "item_id": lease["item_id"], **item, **reference_projection(item.get("item_sow"))}
    if "review_min" in lease:
        result["review_min"] = lease["review_min"]
    if token is not None:
        result["worker_token"] = token
    if displaced:
        result["preempted"] = [{"lease_id": row["id"], "item_id": row["item_id"], "priority": row["priority"]}
                               for row in displaced]
    return result


def _unavailable_review_facts(store, identity, lease, reason):
    """Stranded-v1 facts for a completion whose workspace cannot be verified."""
    coord = coordination(store)
    run_row = coord.read().get("runs", {}).get(lease["id"])
    if run_row is None or (run_row.get("exit") or {}).get("kind") != "completion":
        raise WorkParallelError("durable completion receipt required before main review")
    detail = coord.detail(run_row["exit"]["digest"])
    binding = _stranded_binding(lease.get("workspace"))
    d = store.read()
    known = _known_execution_ids(d, d["leases"][lease["id"]])
    return {"lease_id": lease["id"], "scope": identity, "item_id": lease["item_id"],
            "known_lease_ids": known, "capture_ledger_version": d["version"],
            "root_id": run_row["root_id"], "priority": lease["priority"],
            "plan_version": lease["plan_version"], "generation": run_row["generation"],
            "kind": "workspace_unavailable", "reason": _clip(reason, 300),
            "artifact": lease["artifact"], "completion_receipt": run_row["exit"]["digest"],
            "fingerprint": run_row["fingerprint"], "summary": detail["summary"],
            "coverage": copy.deepcopy(detail["coverage"]), "verification": detail["verification"],
            "binding": binding}


UNCONFINED_CLEANUP_PROOF = "no workspace: the fork ran without a git worktree; nothing to retain or remove"
NO_REPORT_SUMMARY = "No worker report: the native fork ended without a durable exit receipt."
NO_REPORT_VERIFICATION = "Not verified: no worker report and the retained workspace is unavailable."


def _known_execution_ids(d, lease):
    """Every same-scope+item worker/resume lease id at one ledger version.

    Captured while the stranded lease is still active: the active-lease fence
    means no other execution of the item can be reserved after that version
    without this lease first leaving ACTIVE_STATES. A later id therefore proves
    a later reservation (lead ruling 2026-11-13; no timestamp or UUID order).
    """
    from .work_parallel import ACTIVE_STATES
    from .work_parallel_stranded import MAX_KNOWN_LEASE_IDS
    require(lease["state"] in ACTIVE_STATES, "stranded lease is no longer active; intent cannot be captured")
    ids = sorted(key for key, row in d["leases"].items()
                 if row["scope"] == lease["scope"] and row["item_id"] == lease["item_id"]
                 and row["role"] in ("worker", "resume"))
    if len(ids) > MAX_KNOWN_LEASE_IDS:
        raise WorkParallelError("stranded known-lease bound exceeded: " + str(len(ids)) + "/"
                                + str(MAX_KNOWN_LEASE_IDS) + "; lease kept active")
    return ids


def _stranded_binding(binding):
    required = ("repo", "path", "branch", "head")
    require(isinstance(binding, dict) and all(text(binding.get(key), 2_000) for key in required),
            "recorded workspace identity unavailable")
    return {key: binding[key] for key in required}


def _no_report_review_facts(store, identity, lease, reason, d):
    """Stranded-v1 intent facts for a still-active lease that ended without a report."""
    run_row = coordination(store).read().get("runs", {}).get(lease["id"])
    require(run_row is not None and (run_row.get("exit") or {}).get("kind") == "host_salvage",
            "durable host salvage receipt required before a stranded review")
    receipt = run_row["exit"]["digest"]
    return {"lease_id": lease["id"], "scope": identity, "item_id": lease["item_id"],
            "root_id": run_row["root_id"], "priority": lease["priority"],
            "plan_version": lease["plan_version"], "generation": run_row["generation"],
            "known_lease_ids": _known_execution_ids(d, d["leases"][lease["id"]]),
            "capture_ledger_version": d["version"],
            "kind": "no_report", "reason": _clip(reason, 300),
            "artifact": None, "completion_receipt": receipt,
            "fingerprint": run_row["fingerprint"], "summary": NO_REPORT_SUMMARY,
            "coverage": [], "verification": NO_REPORT_VERIFICATION,
            "binding": _stranded_binding(lease.get("workspace"))}

class ReceiptWorkspaceMismatch(WorkParallelError):
    """The final completion receipt names another worktree than the lease's idle one.

    Celly 2026-12-09 (n464): the fork worked in a nested worktree and reported
    its path. The receipt is final, so the result can never be approved; the
    reason lets review publication give main a stranded row to rework.
    """

    def __init__(self, receipt, observed):
        super().__init__("stale completion workspace snapshot; result retained")

        def label(workspace):
            workspace = workspace if isinstance(workspace, dict) else {}
            return " ".join(str(workspace.get(key) or "-")[:limit] for key, limit in
                            (("path", 160), ("branch", 80), ("head", 12)))
        self.reason = ("the completion report names another worktree (" + label(receipt)
                       + ") than the lease worktree (" + label(observed) + ")")


def _review_facts(store, identity, lease):
    """Require durable completion plus a fresh positive idle workspace snapshot.

    A lease reserved with no workspace has no snapshot: its review carries
    workspace None, and the positive idle proof on the ledger is the observation.
    """
    coord = coordination(store)
    cstate = coord.read()
    run_row = cstate.get("runs", {}).get(lease["id"])
    if run_row is None or (run_row.get("exit") or {}).get("kind") != "completion":
        raise WorkParallelError("durable completion receipt required before main review")
    if lease["state"] != "submitted" or lease["slot"] or lease.get("idle_proof") is None:
        raise WorkParallelError("positive idle observation required before main review")
    if lease.get("workspace") is not None and not lease["workspace"]:
        raise WorkParallelError("positive idle workspace observation required before main review")
    detail = coord.detail(run_row["exit"]["digest"])
    observed = None
    if lease.get("workspace") is not None:
        from .work_parallel_workspace import review_observe
        observed = review_observe(lease["workspace"]["repo"], lease["id"],
                                  generation=str(run_row["generation"]),
                                  artifact=lease["artifact"], completion_receipt=run_row["exit"]["digest"],
                                  host_id=lease["host_id"], idle_proof=lease["idle_proof"])
    receipt_workspace = detail.get("workspace")
    if lease.get("workspace") is not None and isinstance(receipt_workspace, dict):
        # An unconfined lease has no trusted worktree to compare against. A
        # legacy receipt may nevertheless carry a workspace claim; it is never
        # promoted into a binding or review fact. The review stays usable as an
        # unconfined result instead of being left without a main decision path.
        from .work_parallel_workspace import receipt_workspace_matches
        if not receipt_workspace_matches(receipt_workspace, observed):
            raise ReceiptWorkspaceMismatch(receipt_workspace, observed)
    return {"lease_id": lease["id"], "scope": identity, "item_id": lease["item_id"],
            "root_id": run_row["root_id"], "priority": lease["priority"],
            "plan_version": lease["plan_version"], "generation": run_row["generation"],
            "artifact": lease["artifact"], "completion_receipt": run_row["exit"]["digest"],
            "fingerprint": run_row["fingerprint"], "summary": detail["summary"],
            "coverage": copy.deepcopy(detail["coverage"]), "verification": detail["verification"],
            "workspace": observed}


def _replacement_p0_authorization(store, identity, replacement_id, item_id):
    """record_assignment arguments for a rework / stranded replacement lease.

    The initial P0 launch passes its pinned intent so an unapproved (planning)
    P0 goal still records its run. A replacement reserved under P0 adopted its
    own intent, so it carries the same authorization; without it the run was
    refused as "stale root approval" (Celly 2026-11-20, n1097 under P0 n1006).
    """
    intent = p0_state(store).approval_intent(replacement_id, scope=identity, item_id=item_id)
    if intent is None:
        return {}
    return {"dispatch_without_approval": True, "p0_intent": intent}


def _assignment_approval(coord, board_store, root_id, identity):
    """(generation, fingerprint) of the goal's current approval for a replacement run.

    A rework or stranded recovery copied the predecessor's approval, so after a
    goal scope edit the replacement was refused as "stale root approval" and
    the saga stayed blocked (Celly 2026-11-19: 4 stranded rows). An approved
    goal now gives its current approval; otherwise None keeps the old values
    (the exact-P0 path, unchanged).
    """
    try:
        approval = _reconcile_root(coord, board_store.read(), root_id, identity)
    except WorkParallelError:
        return None
    if not approval["approved"]:
        return None
    return max(1, approval["generation"]), approval["fingerprint"]


def _rework_needs_approved_goal(store, board_store, lease):
    """A rework runs again, so its goal must be approved now (or an exact P0 launch)."""
    if lease is not None and not _root_approved(store, board_store.read(), lease):
        raise WorkParallelError("Work item " + lease["item_id"] + "'s goal is not approved for execution: "
                                "approve the result, or approve the goal and then rework")


def _revalidate_review(store, board_store, row, decision=None):
    """Ordinary schema-5 review facts must remain verifiable.

    A goal scope edit since the assignment is not a refusal (user 2026-11-19):
    main decides the result, and the review shows ``approval_changed``.
    """
    lease = store.read()["leases"].get(row["lease_id"])
    if (lease is None or lease["state"] != "submitted" or lease["slot"]
            or lease["artifact"] != row["artifact"] or lease["plan_version"] != row["plan_version"]):
        raise WorkParallelError("stale artifact: reviewed result is no longer the submitted result")
    run_row = coordination(store).read().get("runs", {}).get(row["lease_id"])
    if (run_row is None or (run_row.get("exit") or {}).get("digest") != row["completion_receipt"]
            or run_row["fingerprint"] != row["fingerprint"]):
        raise WorkParallelError("stale completion receipt or approval fingerprint")
    if decision == "rework":
        _rework_needs_approved_goal(store, board_store, lease)
    if row["workspace"] is None or lease.get("workspace") is None:
        # A review without a snapshot stays valid only while the lease still
        # has no workspace; either side changing is a different result.
        if row["workspace"] is not None or lease.get("workspace") is not None:
            raise WorkParallelError("stale workspace: the reviewed result had a different workspace binding")
        return None
    from .work_parallel_workspace import WorkspaceError, review_observe
    try:
        observed = review_observe(lease["workspace"]["repo"], lease["id"],
                                  generation=str(row["generation"]), artifact=row["artifact"],
                                  completion_receipt=row["completion_receipt"],
                                  host_id=lease["host_id"], idle_proof=lease["idle_proof"])
    except WorkspaceError:
        reason = _workspace_unavailable_reason(lease)
        if reason is None:
            raise
        _record_unavailable_review(store, row["scope"], lease, reason, legacy_row=row)
        return "stranded"
    if observed["snapshot_digest"] != row["workspace"]["snapshot_digest"]:
        if row.get("decision") is None and row.get("state") == "pending":
            # A new snapshot requires main to reread; this never approves.
            from .work_parallel_finalization import review_pin
            reviews, facts = finalization(store), _review_facts(store, row["scope"], lease)
            _finalization_write(reviews, lambda version: reviews.refresh_workspace(
                facts, expected_pin=review_pin(row), expected_version=version))
            raise WorkParallelConflict("review changed; reread (workspace re-projected to the current tree)")
        raise WorkParallelError("stale workspace: HEAD or tree changed since review projection")


def _revalidate_stranded(store, board_store, row):
    lease = store.read()["leases"].get(row["lease_id"])
    run_row = coordination(store).read().get("runs", {}).get(row["lease_id"])
    if row["kind"] == "no_report":
        if (lease is None or lease["state"] != "unreported" or lease["slot"]
                or lease.get("report_hash") is not None or run_row is None
                or (run_row.get("exit") or {}).get("kind") != "host_salvage"
                or (run_row.get("exit") or {}).get("digest") != row["completion_receipt"]
                or run_row["fingerprint"] != row["fingerprint"]):
            raise WorkParallelError("stale stranded result: terminal salvage receipt changed")
    else:
        if (lease is None or lease["state"] != "submitted" or lease["slot"]
                or lease["artifact"] != row["artifact"] or lease["plan_version"] != row["plan_version"]
                or run_row is None or (run_row.get("exit") or {}).get("kind") != "completion"
                or (run_row.get("exit") or {}).get("digest") != row["completion_receipt"]
                or run_row["fingerprint"] != row["fingerprint"]):
            raise WorkParallelError("stale stranded completion receipt changed")
    # A stranded result is only ever reworked: its goal must be approved now.
    _rework_needs_approved_goal(store, board_store, lease)


def _stranded_admission(d, identity, row, total_limit=None, excluded_lease_ids=frozenset()):
    """(code, message) for fresh-workspace recovery; never rework_limit."""
    from .work_parallel import ACTIVE_STATES, lease_bound_reached
    from .work_parallel_total import refusal as total_refusal
    p = d["policy"]
    if not p["enabled"] or p["paused"]:
        return "paused", "disabled/paused; stranded recovery waits for admission"
    others = [lease for lease in d["leases"].values()
              if lease["scope"] == identity and lease["item_id"] == row["item_id"]
              and lease["id"] != row["lease_id"] and lease["role"] in ("worker", "resume")
              and lease["state"] in ACTIVE_STATES]
    if others:
        return "duplicate_assignment", "item already has an active execution; recovery waits for it"
    counts = active_by_priority(d["leases"], scope=identity)
    if counts[row["priority"]] >= p["priority_limits"][row["priority"]]:
        return "capacity", "active slot capacity reached; stranded recovery waits for admission"
    # P0 forks never count toward the P1–P5 total.
    total = total_refusal(active_by_priority(d["leases"], excluded_lease_ids=excluded_lease_ids, scope=identity),
                          total_limit)
    if total:
        return "capacity", total + "; stranded recovery waits for admission"
    if lease_bound_reached(d["leases"]):
        return "lease_bound", "lease bound reached; stranded recovery waits for admission"
    return "", ""


def _publish_stranded(store, facts):
    rows = stranded(store)
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        try:
            rows.pending(facts, expected_version=rows.read()["version"])
            return True
        except WorkParallelConflict:
            continue
    raise WorkParallelConflict("Work stranded state changed; reread")


def _salvage_unavailable_reason(store, lease_id):
    cstate = coordination(store).read()
    run_row = cstate.get("runs", {}).get(lease_id)
    exit_row = (run_row or {}).get("exit") or {}
    detail = cstate.get("details", {}).get(exit_row.get("digest"))
    if exit_row.get("kind") != "host_salvage" or detail is None or detail["body"]["workspace"] is None:
        return None
    diff = str(detail["body"]["workspace"]["diff_stat"])
    prefix = "workspace unavailable: "
    return diff[len(prefix):] if diff.startswith(prefix) else None


def _terminate_unreported_with_intent(store, identity, ident, proof):
    """Intent first, then the terminal ledger CAS at the captured version.

    Only a broken-worktree salvage writes an intent. A healthy salvage keeps
    today's behavior (no row; the item is dispatchable again).
    """
    rows = stranded(store)
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        d = store.read()
        lease = d["leases"][ident]
        side = rows.read()["rows"].get(ident)
        if lease["state"] == "unreported":
            # Another writer already made it terminal. Keep an intent that was
            # captured while active; never capture one now (no intent, no row).
            if side is not None and side["state"] == "intent":
                _finalization_write(rows, lambda version: rows.activate(ident, expected_version=version))
            return d, side is not None
        reason = _salvage_unavailable_reason(store, ident) if lease.get("workspace") else None
        if reason is not None:
            facts = _no_report_review_facts(store, identity, lease, reason, d)
            if side is None:
                _publish_stranded(store, facts)
            elif side["state"] == "intent" and side["capture_ledger_version"] != d["version"]:
                _finalization_write(rows, lambda version: rows.refresh_intent(
                    ident, facts["known_lease_ids"], d["version"], expected_version=version))
        try:
            d, _ = store.terminate_unreported(ident, proof=proof, expected_version=d["version"])
        except WorkParallelConflict:
            continue
        if reason is not None:
            _finalization_write(rows, lambda version: rows.activate(ident, expected_version=version))
        return d, reason is not None
    raise WorkParallelConflict("Work parallel state changed; reread")


def _stranded_item_pending(store, identity, item_id):
    return any(row["scope"] == identity and row["item_id"] == item_id and row["decision_id"] is None
               and row["state"] in ("intent", "pending") for row in stranded(store).read()["rows"].values())


def _repair_no_report_rows(store, identity):
    """Complete an intent whose terminal write landed; never capture after the fact."""
    rows = stranded(store)
    leases = store.read()["leases"]
    for row in list(rows.read()["rows"].values()):
        if row["scope"] == identity and row["state"] == "intent":
            lease = leases.get(row["lease_id"])
            if lease is not None and lease["state"] == "unreported":
                _finalization_write(rows, lambda version, key=row["lease_id"]: rows.activate(
                    key, expected_version=version))
    _observe_supersessions(store, identity)


def _superseding_lease(d, row):
    own = {row["lease_id"], row["replacement_lease_id"]}
    later = [lease for key, lease in d["leases"].items()
             if lease["scope"] == row["scope"] and lease["item_id"] == row["item_id"]
             and lease["role"] in ("worker", "resume") and key not in own
             and key not in row["known_lease_ids"]]
    return min(later, key=lambda lease: lease["id"]) if later else None


def _supersede_digest(row, lease):
    from .work_parallel_finalization import canonical_digest
    return canonical_digest(["work-parallel-stranded-superseded-v1", row["lease_id"], lease["id"],
                             lease["plan_version"]])


def _cancel_unbound_recovery(store, row, superseding_lease_id):
    """A decided recovery that never started is permanently cancelled before supersession."""
    replacement_id = row["replacement_lease_id"]
    if replacement_id is None:
        return
    current = store.read()
    recovery = current["leases"].get(replacement_id)
    if recovery is not None:
        if recovery["state"] != "reserved" or recovery["host_id"] is not None:
            # It already started: the existing active-lease fence makes this
            # execution authoritative. Never cancel a bound worker.
            return
        store.release_unbound(replacement_id,
                              proof="superseded before launch by lease " + superseding_lease_id,
                              expected_version=current["version"])
    coord = coordination(store)
    cstate = coord.read()
    run = cstate["runs"].get(replacement_id)
    if run is not None:
        require(run["state"] == "reserved" and run["agent_id"] is None,
                "superseded recovery coordination run already started")
        coord.cancel_reserved(replacement_id,
                              outcome="superseded before launch by lease " + superseding_lease_id,
                              expected_version=cstate["version"])


def _observe_supersessions(store, identity):
    """Persist read-time supersession by CAS; cancel an unbound recovery first."""
    rows = stranded(store)
    d = store.read()
    for row in list(rows.read()["rows"].values()):
        if row["scope"] != identity or row["state"] not in ("intent", "pending", "deciding"):
            continue
        other = _superseding_lease(d, row)
        if other is None:
            continue
        if row["state"] == "deciding":
            replacement = d["leases"].get(row["replacement_lease_id"])
            if replacement is not None and (replacement["state"] != "reserved" or replacement["host_id"] is not None):
                continue  # recovery already started and is authoritative
            _cancel_unbound_recovery(store, row, other["id"])
        _finalization_write(rows, lambda version, key=row["lease_id"], lease=other, source=row: rows.supersede(
            key, lease["id"], 1, _supersede_digest(source, lease), expected_version=version))


def _workspace_unavailable_reason(lease):
    """The ownership-verification failure of a lease's workspace, or None.

    None also when verification only ran out of time: a timeout is not a
    broken worktree, so the caller re-raises and retries instead of stranding.
    """
    from .work_parallel_workspace import WorkspaceError, observe
    try:
        observe(lease["workspace"]["repo"], lease["id"])
    except WorkspaceError as error:
        if error.transient:
            return None
        return str(error) or "workspace verification failed"
    return None


def _publish_pending_review(store, identity, lease):
    """Publish an ordinary schema-5 review, or a stranded-v1 row if unverifiable.

    A stranded row is never written to schema-5 finalization: builds through
    57dbfb3 would show it as an undecidable pending review and hold Stop on it.
    """
    from .work_parallel_workspace import WorkspaceError
    # An already-terminal stranded row on a still-submitted lease means the
    # stranded lifecycle ended; retire the orphan instead of republishing and
    # failing on changed immutable stranded facts (Andy 2026-12-14).
    try:
        if _retire_orphaned_stranded_lease(
                store, identity, lease["id"],
                reason="idle review publication found a terminal stranded row") is not None:
            return
    except (WorkParallelConflict, ValueError):
        pass
    try:
        facts = _review_facts(store, identity, lease)
    except ReceiptWorkspaceMismatch as error:
        # Without this, neither a review nor a stranded row existed and main had
        # no decision path (Celly 2026-12-09). Approve stays refused; rework
        # recovers in a fresh workspace and the reported one stays retained.
        if _active_stranded(store, identity, lease["id"]) is None:
            _publish_stranded(store, _unavailable_review_facts(store, identity, lease, error.reason))
        _converge_legacy_review(store, lease["id"])
        _close_recovered_predecessor(store, lease["id"])
        return
    except WorkspaceError:
        # Only a failed ownership verification becomes a stranded row. Any other
        # workspace refusal (an idle-proof race) is not a broken worktree.
        reason = _workspace_unavailable_reason(lease)
        if reason is None:
            raise
        _publish_stranded(store, _unavailable_review_facts(store, identity, lease, reason))
        _converge_legacy_review(store, lease["id"])
        _close_recovered_predecessor(store, lease["id"])
        return
    reviews = finalization(store)
    _finalization_write(reviews, lambda version: reviews.pending(facts, expected_version=version))
    # A real, verifiable review replaces an undecided stranded row for this lease.
    _close_stranded(store, lease["id"], undecided_only=True)
    _close_recovered_predecessor(store, lease["id"])


def _close_stranded(store, lease_id, *, undecided_only):
    rows = stranded(store)
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        row = rows.read()["rows"].get(lease_id)
        if row is None or row["state"] == "done" or (undecided_only and row["decision_id"] is not None):
            return
        try:
            rows.done(lease_id, expected_version=rows.read()["version"])
            return
        except WorkParallelConflict:
            continue
    raise WorkParallelConflict("Work stranded state changed; reread")


def _close_recovered_predecessor(store, replacement_lease_id):
    """The recovery generation published its own review: its stranded source is done."""
    for row in list(stranded(store).read()["rows"].values()):
        if row["replacement_lease_id"] == replacement_lease_id and row["state"] == "recovered":
            _close_stranded(store, row["lease_id"], undecided_only=False)


def _record_unavailable_review(store, identity, lease, reason, legacy_row=None):
    _publish_stranded(store, _unavailable_review_facts(store, identity, lease, reason))
    if legacy_row is not None:
        _terminalize_legacy_review(store, lease, legacy_row)


def _converge_legacy_review(store, lease_id):
    """Replay an interrupted legacy-review move from durable state alone."""
    side = stranded(store).read()["rows"].get(lease_id)
    if side is None or side["kind"] != "workspace_unavailable" or side["state"] == "superseded":
        return
    legacy = finalization(store).read()["reviews"].get(lease_id)
    tombstone = side["legacy_review_removed"]
    if legacy is None:
        if tombstone is not None and tombstone["state"] == "prepared":
            rows = stranded(store)
            # Exact absence plus the prepared tombstone: the delete committed.
            _finalization_write(rows, lambda version: rows.legacy_review(
                lease_id, "removed", row_digest=tombstone["row_digest"],
                source_digest=tombstone["source_digest"], old_version=tombstone["old_version"],
                expected_version=version))
        return
    if legacy["decision"] is not None:
        return  # An ordinary decision saga owns it; never removed.
    lease = store.read()["leases"].get(lease_id)
    if lease is not None:
        _terminalize_legacy_review(store, lease, legacy)


def _terminalize_legacy_review(store, lease, captured):
    """Move one exact broken ordinary review to the sidecar, crash-safe.

    The sidecar row is durable first. Its prepared tombstone binds the exact
    schema-5 row digest + immutable source digest + old finalization version.
    The schema-5 row is then deleted by CAS. Replay accepts only that exact
    absence+tombstone; any changed row conflicts and is never deleted.
    """
    require(lease["state"] == "submitted" and not lease["slot"] and lease.get("idle_proof") is not None,
            "legacy review lease is not terminal and slot-free")
    require(captured["decision"] is None and captured["state"] == "pending"
            and not any(captured["stages"].values()), "ordinary decision saga is in flight")
    from .work_parallel_finalization import canonical_digest
    reviews = finalization(store)
    rows = stranded(store)
    row_digest = canonical_digest(captured)
    side = rows.read()["rows"].get(lease["id"])
    require(side is not None and side["kind"] == "workspace_unavailable", "stranded source row not durable")
    # The sidecar row must describe exactly this schema-5 row: same completion,
    # approval and recorded workspace identity. Anything else is not this row.
    # HEAD is not identity: the sidecar binding is the lease's reservation HEAD,
    # the schema-5 row holds the snapshot HEAD after the fork's own commits
    # (Celly n1635 2026-11-27 was refused on every decision for that alone).
    same = all(side[key] == captured[key] for key in (
        "lease_id", "scope", "item_id", "root_id", "priority", "plan_version", "generation",
        "artifact", "completion_receipt", "fingerprint", "summary", "coverage", "verification"))
    same = same and all(side["binding"][key] == captured["workspace"][key]
                        for key in ("repo", "path", "branch"))
    require(same, "stranded source facts do not match the legacy review")
    source_digest = side["source_digest"]
    prior = side["legacy_review_removed"]
    old_version = reviews.read()["version"] if prior is None else prior["old_version"]
    if prior is None:
        _finalization_write(rows, lambda version: rows.legacy_review(
            lease["id"], "prepared", row_digest=row_digest, source_digest=source_digest,
            old_version=old_version, expected_version=version))
    # Exact row or exact absence only. remove_undecided checks the row digest,
    # its pending state and the finalization CAS version in one store call.
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        state = reviews.read()
        current = state["reviews"].get(lease["id"])
        if current is None:
            break
        if canonical_digest(current) != row_digest:
            raise WorkParallelConflict("legacy review changed since capture; reread")
        try:
            reviews.remove_undecided(lease["id"], row_digest=row_digest, expected_version=state["version"])
            break
        except WorkParallelConflict:
            continue
    else:
        raise WorkParallelConflict("Work finalization state changed; reread")
    _finalization_write(rows, lambda version: rows.legacy_review(
        lease["id"], "removed", row_digest=row_digest, source_digest=source_digest,
        old_version=old_version, expected_version=version))


def _settle_idle_rework_launch(store, lease):
    """Complete the launch half of a bind that never landed, before the review publishes.

    A bind whose ``launch_bound`` write was lost leaves the ledger bound and the
    predecessor's launch unresolved. Once the replacement's review row exists the
    predecessor is no longer projected, so the mod's bind resend never sees that
    launch again. The ledger's own host and name are the evidence, exactly as in
    a replayed bind, and ``launch_bound`` applies the same exact-match rule.

    A launch that does not match the ledger's agent is left as it is. A fresh
    bind refuses such an agent before the ledger commits, so the product cannot
    reach that state, and a completed result must stay reviewable either way.
    """
    from .work_parallel_finalization import UNRESOLVED_LAUNCH_STATES
    row = _rework_review_for(store, lease)
    if row is None or row["launch"]["state"] not in UNRESOLVED_LAUNCH_STATES:
        return
    try:
        _bind_rework_launch(store, lease, {"host_id": lease["host_id"],
                                           "agent_name": lease.get("agent_name")})
    except WorkParallelConflict:
        raise
    except WorkParallelError:
        # Review publication must not be blocked by a launch record that cannot
        # be reconciled, but the refusal must not disappear either. The frozen
        # coordination schema has a bounded diagnostic channel (code only, no
        # free-text payload); use its existing native_uncertain code.
        _native_diagnostic(coordination(store), lease["scope"], lease["priority"])
        return


def _restore_idle_proof(store, lease_id, *, expected_proof, prior_proof):
    """Best-effort rollback of ledger idle_proof when set_activity fails before updating the manifest."""
    if not text(prior_proof) or prior_proof == expected_proof:
        return
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        d = store.read()
        current = d["leases"].get(lease_id)
        if (current is None or current.get("slot") is not False
                or current.get("idle_proof") != expected_proof):
            return
        try:
            store.reconcile(lease_id, host_state="idle", proof=prior_proof,
                            expected_version=d["version"])
            return
        except WorkParallelConflict:
            continue
        except WorkParallelError:
            return


def _observe_idle_and_publish_review(store, identity, lease, proof, *, prior_idle_proof=None):
    """Converge ledger/workspace idle proof, then idempotently publish review.

    The ledger and workspace are separate CAS domains. Another host observation
    may change the ledger proof between their writes. Re-read after every
    workspace write and retry with the ledger's current proof until they match.
    This also repairs an already-published review whose proofs diverged; pending
    is idempotent and never creates a second row.

    A lease reserved with no workspace (the session folder is not a git
    repository) has no worktree to converge: the ledger idle proof alone is
    its positive observation.
    """
    require(lease["state"] == "submitted" and text(proof), "submitted idle review observation required")
    if lease.get("idle_proof") != proof:
        if prior_idle_proof is None and lease.get("slot") is False and text(lease.get("idle_proof")):
            prior_idle_proof = lease["idle_proof"]
        d, _ = store.reconcile(lease["id"], host_state="idle", proof=proof,
                               expected_version=store.read()["version"])
        lease = d["leases"][lease["id"]]
    unconfined = lease.get("workspace") is None
    from .work_parallel_workspace import WorkspaceError, set_activity
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        current = store.read()["leases"].get(lease["id"])
        require(current is not None and current["state"] == "submitted"
                and (current.get("workspace") is None) == unconfined and text(current.get("idle_proof")),
                "submitted idle review observation changed")
        observed_proof = current["idle_proof"]
        try:
            if not unconfined:
                set_activity(current["workspace"]["repo"], current["id"], current["host_id"],
                             idle=True, proof=observed_proof)
        except WorkspaceError:
            # A broken worktree cannot record idle, but the submitted result must
            # not be stranded silently: publish the frozen-schema stranded row.
            if _workspace_unavailable_reason(current) is None:
                if prior_idle_proof and prior_idle_proof != observed_proof:
                    _restore_idle_proof(store, current["id"],
                                        expected_proof=observed_proof, prior_proof=prior_idle_proof)
                raise
        latest = store.read()["leases"].get(current["id"])
        if latest is not None and latest.get("idle_proof") == observed_proof:
            _settle_idle_rework_launch(store, latest)
            _publish_pending_review(store, identity, latest)
            return latest
    raise WorkParallelConflict("parallel idle proof changed; reread")


def _archive_retry(coord, lease_id, summary, *, completion_receipt=None):
    for _ in range(4):
        state = coord.read()
        prior = next((row for row in reversed(state["archive"])
                      if row["run"]["lease_id"] == lease_id), None)
        if prior is not None:
            require(prior["summary"] == summary, "coordination archive outcome changed")
            return prior
        run = state["runs"].get(lease_id)
        try:
            if completion_receipt is not None and run is not None and run["state"] not in (
                    "terminal", "handed_off", "superseded"):
                # An older build could reopen a completed run. Only the exact
                # receipt the main review approved may restore it before archive.
                coord.restore_completion_terminal(lease_id, completion_receipt,
                                                  expected_version=state["version"])
                continue
            _, archived = coord.archive_terminal(lease_id, summary,
                                                 expected_version=state["version"])
            return archived
        except WorkParallelConflict:
            continue
    raise WorkParallelConflict("Work coordination changed; reread")


def _board_accept(board_store, item_id, artifact, evidence):
    """Idempotent board completion, independently CAS-protected by its store.

    A node already completed (by main or another result) or removed from the
    board needs no change: the decision still finalizes. Refusing it blocked
    the review forever (G:\\ciel-Walkie 2026-11-15, n1909 "board item completed
    by another result").
    """
    from . import work_plan_tree as plan_tree
    for _ in range(4):
        board = board_store.read()
        node = next((row for row in board["nodes"] if row["id"] == item_id), None)
        if node is None or node["status"] == "done":
            return board
        # Accepting a parent's artifact does not complete independently open
        # child assignments. Retire this reviewed result without forcing the
        # tree's unfinished-child guard; children keep their own completion
        # and automatic ancestor roll-up. The immutable review retains proof.
        if any(child.get("parent_id") == item_id and child["status"] != "done"
               for child in board["nodes"]):
            return board
        try:
            updated, _ = board_store.transaction(
                lambda doc: plan_tree.update_node(doc, item_id, status="done",
                    evidence=(evidence + " [artifact " + artifact + "]")[:plan_tree.MAX_TEXT_CHARS]),
                expected_version=board["version"])
            return updated
        except Exception as error:
            if "plan changed" not in str(error) and "version" not in str(error):
                raise
    raise WorkParallelConflict("Work plan changed; reread")


def request_rework_launch_manual(store, identity, lease_id, launch_ref, *, confirmed, expected_version,
                                 journal=None):
    """Record a user-confirmed request for one exact launch. It never asserts absence.

    ``lease_id`` is the reviewed worker lease (the review row key the person
    sees); ``launch_ref`` is that row's current opaque launch reference. The
    host mod executes the request at its next pump boundary: it checks its own
    agent list, then sends rework_launch_manual_resolve or rework_launch_present.
    """
    from .work_parallel_finalization import launch_ref_valid
    if not (isinstance(lease_id, str) and 0 < len(lease_id) <= 200):
        raise WorkParallelError("exact rework lease_id is required")
    if not launch_ref_valid(launch_ref):
        raise WorkParallelError("exact rework launch reference required")
    if confirmed is not True:
        raise WorkParallelError("manual launch request requires the person's explicit confirmation")
    if type(expected_version) is not int or expected_version < 0:
        raise WorkParallelError("expected_finalization_version must be a nonnegative integer")
    journal = journal or finalization(store)
    state, launch = journal.launch_manual_request(identity, lease_id, launch_ref, confirmed=True,
                                                  expected_version=expected_version)
    return {"lease_id": lease_id, "state": launch["state"], "attempt": launch["attempt"],
            "launch_ref": launch["launch_ref"], "finalization_version": state["version"]}


def review_launch_rows(store, identity):
    """(journal, review lease, launch) of every rework/recovery launch of this conversation.

    Schema-5 finalization owns ordinary rework launches; stranded-v1 owns
    fresh-workspace recovery launches. Host use only: the caller redacts.
    """
    rows = []
    for row in finalization(store).read()["reviews"].values():
        if (row.get("scope") == identity and row.get("decision") == "rework"
                and (row.get("launch") or {}).get("state") not in (None, "none")):
            rows.append(("finalization", row["lease_id"], row["launch"]))
    for row in stranded(store).read()["rows"].values():
        if (row["scope"] == identity and row["decision_id"] is not None
                and row["launch"]["state"] != "none"):
            rows.append(("stranded", row["lease_id"], row["launch"]))
    return rows


def request_review_launch_resolve(store, identity, lease_id, launch_ref, *,
                                  expected_finalization_version=None, expected_stranded_version=None):
    """Operator request for one exact launch, in the journal that owns its review row.

    The version the caller pins is that journal's own: a recovery launch of a
    stranded row is pinned by the stranded-v1 version, never the schema-5 one.
    """
    if _active_stranded(store, identity, lease_id) is not None:
        if type(expected_stranded_version) is not int or expected_stranded_version < 0:
            raise WorkParallelError("expected_stranded_version must be a nonnegative integer for a stranded review")
        result = request_rework_launch_manual(store, identity, lease_id, launch_ref, confirmed=True,
                                              expected_version=expected_stranded_version,
                                              journal=stranded(store))
        version = result.pop("finalization_version")
        return {**result, "review_journal": "stranded", "stranded_version": version}
    if type(expected_finalization_version) is not int or expected_finalization_version < 0:
        raise WorkParallelError("expected_finalization_version must be a nonnegative integer")
    result = request_rework_launch_manual(store, identity, lease_id, launch_ref, confirmed=True,
                                          expected_version=expected_finalization_version)
    return {**result, "review_journal": "finalization"}


def review_decision_id(lease_id, decision):
    """The decision id used when the caller sends none (host, REST and router agree)."""
    return "review:" + lease_id + ":" + decision


def _rework_advice(decision, addendum, details):
    """Advice on a rework that says only why, not what to do (user 2026-12-29); never a refusal."""
    if decision != "rework" or addendum is not None or details is not None:
        return {}
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .work_workflow_prompts import render
    return {"rework_advice": render(WORKSPACE_STATE_DIR, "work_rework_gaps")[0]}


def _main_review(store, board_store, identity, host, args):
    """Run or resume the cross-store main review saga without a spanning lock.

    A matching expected_review_pin lets unrelated review/wake writes move the
    file version without making this decision stale. On each CAS retry every
    semantic fact and every cross-row admission/approval/workspace invariant is
    re-read before decide; the durable write still pins the fresh file version.
    """
    decision_id = args.get("decision_id")
    if ((not isinstance(decision_id, str) or not decision_id)
            and isinstance(args.get("lease_id"), str) and isinstance(args.get("decision"), str)):
        args = {**args, "decision_id": review_decision_id(args["lease_id"], args["decision"])}
    if host.get("agent_id") is not None:
        raise WorkParallelError("main-session item review required")
    reviews = finalization(store)
    lease_id = args.get("lease_id")
    decision = args.get("decision")
    decision_id = args.get("decision_id")
    evidence = args.get("evidence")
    expected_version = args.get("expected_finalization_version")
    expected_pin = args.get("expected_review_pin")
    if expected_pin is not None:
        from .work_parallel_finalization import review_pin_valid
        if not review_pin_valid(expected_pin):
            raise WorkParallelError("expected_review_pin must be rp1: followed by 64 lowercase hex characters")

    if decision == "close":
        require(text(evidence, 2000) and evidence.strip(), "close evidence required")
        closed = _retire_unjournaled_submitted_lease(
            store, identity, lease_id, how="was explicitly closed unreviewed by main (" + evidence[:1200] + ")")
        if closed is None and _active_stranded(store, identity, lease_id) is not None:
            closed = _close_active_stranded(store, identity, lease_id, evidence)
        require(closed is not None, "close requires an idle submitted lease without a review or stranded row")
        return {**closed, "decision": "close"}

    # An existing stranded row owns the decision (including a schema-5 row a
    # host moved after main rendered it). Tombstone old_version is the exact
    # finalization version at which that captured row was removed.
    if _active_stranded(store, identity, lease_id) is not None:
        _converge_legacy_review(store, lease_id)
        return _stranded_review(store, board_store, identity, host, args, reviews.read()["version"])
    # A terminal stranded row (done/superseded) with no active completion review
    # means the stranded lifecycle already ended; retire the orphaned lease
    # instead of failing publication with "stranded facts changed".
    try:
        repaired = _retire_orphaned_stranded_lease(store, identity, lease_id,
                                                   reason="main review found a terminal stranded row")
    except (WorkParallelConflict, ValueError):
        repaired = None
    if repaired is not None:
        return {"decision": "close", "lease_id": lease_id, "item_id": repaired["item_id"],
                "state": "closed", "repaired": True, "stranded_state": repaired["stranded_state"],
                "reason": "stranded result was already closed; the orphaned submitted lease is now done"}

    # With a semantic pin, retry only the finalization CAS. Each attempt reads
    # and revalidates every fact again. Without one, the legacy version rule is
    # one-shot and unchanged.
    attempts = COORDINATION_BIND_ATTEMPTS if expected_pin is not None else 1
    for attempt in range(attempts):
        fstate = reviews.read()
        row = fstate["reviews"].get(lease_id)
        if row is None:
            lease = store.read()["leases"].get(lease_id)
            if not lease or lease["scope"] != identity:
                raise WorkParallelError("unknown conversation lease")
            _publish_pending_review(store, identity, lease)
            fstate = reviews.read()
            if _active_stranded(store, identity, lease_id) is not None:
                return _stranded_review(store, board_store, identity, host, args, fstate["version"])
            row = fstate["reviews"][lease_id]
        workflow_root = None
        if row["decision"] is None:
            from .work_parallel_finalization import review_pin
            if expected_pin is not None:
                if review_pin(row) != expected_pin:
                    raise WorkParallelConflict("review changed; reread")
            elif expected_version != fstate["version"]:
                raise WorkParallelConflict("Work finalization changed; reread")
            if decision not in ("approve", "rework"):
                raise WorkParallelError("decision must be approve or rework")
            # Fresh on every CAS attempt: lease scope/item/generation/artifact and
            # receipt, approval generation/root fingerprint, and workspace HEAD.
            moved = _revalidate_review(store, board_store, row, decision)
            if moved == "stranded":
                if decision == "approve":
                    side = _active_stranded(store, identity, lease_id) or {}
                    reason = str(side.get("reason") or "workspace unavailable")[:300]
                    raise WorkParallelError("workspace unavailable: " + reason
                                            + "; approve refused; rework creates a fresh workspace")
                # The pin matched the exact ordinary row just moved. Revalidate
                # the new stranded row fresh, then decide it under its own CAS.
                return _stranded_review(store, board_store, identity, host, args, reviews.read()["version"],
                                        pin_prevalidated=True)
            if decision in ("approve", "rework"):
                # Approval workflow (spec 4.7): per-QA verdicts, a structured
                # rework, repeated until main approves the evidence.
                from .work_workflow_parallel import review_apply, review_target
                lease_row = store.read()["leases"].get(lease_id)
                workflow_root = review_target(board_store, lease_row) if lease_row else None
                if workflow_root is not None:
                    try:
                        review_apply(board_store, workflow_root, lease_row, decision, args, dry_run=True)
                    except tree.WorkPlanError as error:
                        raise WorkParallelError(str(error)) from None
            if decision == "rework":
                # Fresh cross-row capacity/admission; rework has no count limit.
                from .work_parallel import REWORK_HARD_REFUSALS, rework_admission
                current = store.read()
                code, refusal = rework_admission(current, lease_id, now=time.time(), total_limit=store.total_limit)
                if code in REWORK_HARD_REFUSALS:
                    raise WorkParallelError(refusal)

        replacement_id = row.get("replacement_lease_id")
        if decision == "rework" and replacement_id is None:
            replacement_id = hashlib.sha256((lease_id + chr(0) + str(decision_id)).encode()).hexdigest()[:32]
        from .work_parallel_finalization import decision_digest, rework_sow_addendum
        from .work_sow_addenda import rework_details
        addendum = rework_sow_addendum(decision, args.get("sow_addendum"))
        details = rework_details(args) if decision == "rework" else None
        body_digest = decision_digest(lease_id, decision, evidence,
                                      args.get("findings"), args.get("rework_instructions"), addendum)
        try:
            # Read before the roll-forward archives the run.
            changed = _approval_changed(coordination(store).read(), board_store.read(), lease_id)
            fstate, row = reviews.decide(
                lease_id, decision, decision_id, evidence, decision_body_digest=body_digest,
                expected_version=fstate["version"], replacement_lease_id=replacement_id,
                expected_review_pin=expected_pin if row["decision"] is None else None,
                sow_addendum=addendum, rework_details=details)
            if workflow_root is not None:
                from .work_workflow_parallel import review_apply
                review_apply(board_store, workflow_root, store.read()["leases"][lease_id], decision, args)
            rolled = _roll_forward(store, board_store, identity, host, lease_id)
            if workflow_root is not None:
                from .work_workflow_parallel import step_approved_after_board
                step_approved_after_board(board_store, workflow_root)
            return {**rolled, "approval_changed": changed, **_rework_advice(decision, addendum, details)}
        except WorkParallelConflict:
            if expected_pin is None or attempt + 1 == attempts:
                raise
    raise WorkParallelConflict("Work finalization state changed; reread")


CLOSE_RESOLVED_LIMIT = 24


def close_resolved_reviews(store, board_store, identity, *, limit=CLOSE_RESOLVED_LIMIT):
    """End undecided reviews whose Work item is already resolved on the board.

    Main may complete an item itself, or remove it, while a fork result for it
    still waits in review; no review path could then close it, and "Awaiting
    main review" stayed forever (G:\\ciel-Walkie 2026-11-15: n1869/n1871/n1873
    done, n1536-n1538 removed). The result was not reviewed: the decision is
    ``close`` (never ``approve``), its evidence says so, the board is not
    changed and the workspace is retained. A stranded no-report row for such an
    item is closed too. Decided sagas of removed or done items close too
    (user decision 2026-11-21): the decision is never applied to the board.
    """
    from .work_parallel_finalization import decision_digest
    board = board_store.read()
    nodes = {node["id"]: node for node in board["nodes"]}
    closed = []
    reviews = finalization(store)
    for row in list(reviews.read()["reviews"].values()):
        if len(closed) >= limit:
            break
        if row["scope"] != identity or not (
                row["state"] == "pending" or row["decision"] == "rework"
                or (row["decision"] == "close" and row["state"] == "deciding")):
            continue
        node = nodes.get(row["item_id"])
        if node is not None and node.get("status") != "done":
            continue
        ledger_state = store.read()
        lease = ledger_state["leases"].get(row["lease_id"])
        if (lease is None or lease["state"] not in ("submitted", "accepted", "done")
                or lease["artifact"] != row["artifact"]):
            continue
        how = "removed from the board" if node is None else "completed on the board"
        ws = row["workspace"]
        kept = ("the fork ran with no workspace, so nothing is retained" if ws is None else
                f"the workspace is retained at {ws['path']} ({ws['head']})")
        evidence = (f"Closed unreviewed: Work item {row['item_id']} was {how}. "
                    f"The board was not changed; {kept}.")
        try:
            fstate = reviews.read()
            if fstate["reviews"].get(row["lease_id"]) != row:
                continue
            if row["decision"] == "rework":
                replacement = ledger_state["leases"].get(row["replacement_lease_id"])
                if replacement is not None and replacement["state"] not in ("done", "orphaned", "unreported"):
                    continue  # Do not cancel a possibly live replacement.
                evidence += (f" Prior rework decision {row['decision_id']} ({row['decision_digest']}); "
                             f"replacement {row['replacement_lease_id']}.")
                reviews.close_decided_rework(row["lease_id"], evidence[:2000], expected_version=fstate["version"])
            elif row["decision"] is None:
                reviews.decide(row["lease_id"], "close", "close-resolved:" + row["lease_id"], evidence[:2000],
                               decision_body_digest=decision_digest(row["lease_id"], "close", evidence[:2000]),
                               expected_version=fstate["version"])
            result = _roll_forward(store, board_store, identity, {"internal": True}, row["lease_id"])
        except (WorkParallelConflict, WorkParallelError):
            continue
        closed.append({"lease_id": row["lease_id"], "item_id": row["item_id"], "reason": how,
                       "state": result.get("state")})
    for row in list(stranded(store).read()["rows"].values()):
        if len(closed) >= limit:
            break
        if row["scope"] != identity or row["state"] in ("done", "superseded"):
            continue
        if row["state"] != "recovered" and row["decision_id"] is not None:
            continue
        node = nodes.get(row["item_id"])
        if node is not None and node.get("status") != "done":
            continue
        if row["state"] == "recovered":
            replacement = store.read()["leases"].get(row["replacement_lease_id"])
            if replacement is not None and replacement["state"] not in ("done", "orphaned", "unreported"):
                continue  # Do not cancel a possibly live replacement.
        try:
            _close_stranded(store, row["lease_id"], undecided_only=(row["state"] != "recovered"))
            retired = _retire_orphaned_stranded_lease(
                store, identity, row["lease_id"],
                reason="item resolved on board while review was stranded")
        except (WorkParallelConflict, WorkParallelError):
            continue
        closed.append({"lease_id": row["lease_id"], "item_id": row["item_id"],
                       "reason": "removed from the board" if node is None else "completed on the board",
                       "state": "done", **({"lease_retired": True} if retired else {})})
    # Older builds closed the stranded row but left its submitted lease parked
    # (Andy 2026-12-14 b247074b / n3622). Retire those orphans for resolved
    # board items so they stop fencing the item and blocking history archival.
    for lease in list(store.read()["leases"].values()):
        if len(closed) >= limit:
            break
        if (lease["scope"] != identity or lease["state"] != "submitted"
                or lease.get("slot") or not lease.get("artifact")):
            continue
        node = nodes.get(lease["item_id"])
        if node is not None and node.get("status") != "done":
            continue
        how = "was removed from the board" if node is None else "was completed on the board"
        try:
            retired = _retire_orphaned_stranded_lease(
                store, identity, lease["id"], reason="item resolved on board")
            if retired is None:
                retired = _retire_unjournaled_submitted_lease(store, identity, lease["id"], how=how)
        except (WorkParallelConflict, WorkParallelError):
            continue
        if retired is not None:
            closed.append({"lease_id": lease["id"], "item_id": lease["item_id"],
                           "reason": ("closed unreviewed lease for resolved item" if retired.get("unreviewed")
                                      else "retired orphaned lease for resolved item"),
                           "state": "done", "lease_retired": True})
    return closed


def _roll_forward(store, board_store, identity, host, lease_id):
    """Advance a durable decision from the journal alone.

    No caller argument reaches a stage: decision, evidence and replacement come
    from the stored row. A non-crash stage failure is recorded as ``blocked`` so
    the state is never silently stuck; the host pump calls this again.
    """
    reviews = finalization(store)
    fstate = reviews.read()
    row = fstate["reviews"].get(lease_id)
    require(row is not None and row["scope"] == identity and row["decision"] is not None,
            "no durable review decision to roll forward")
    initial_decision = row["decision_digest"]
    try:
        return _roll_forward_stages(store, board_store, identity, host, lease_id)
    except ValueError as error:
        fstate = reviews.read()
        row = fstate["reviews"][lease_id]
        if row["state"] in ("finalized", "rework_ready") or row["decision_digest"] != initial_decision:
            raise
        fstate, row = reviews.block(lease_id, "stage_failed", str(error)[:300] or type(error).__name__,
                                    expected_version=fstate["version"])
        return {"decision": row["decision"], "lease_id": lease_id, "item_id": row["item_id"],
                "state": row["state"], "finalization_version": fstate["version"],
                "retry": "host_pump", "reason": row["blocked"]["message"]}


def _closed_rework_already_archived(coord_state, lease, row):
    """Recognize an archived rework even after its archive entry was pruned."""
    lease_id = row["lease_id"]
    archived = next((entry for entry in reversed(coord_state["archive"])
                     if entry["run"]["lease_id"] == lease_id), None)
    if archived is not None:
        return bool(archived["run"].get("replaced_by"))
    if lease_id in coord_state["runs"] or not coord_state["archive_dropped"] or not lease:
        return False
    successor = re.fullmatch(r"(?:workspace rebound|reworked without a workspace) to resume lease ([0-9a-f]{32})",
                             lease.get("cleanup_proof") or "")
    if (lease["state"] != "done" or lease["slot"] or successor is None
            or any(lease[key] != row[key] for key in ("scope", "item_id", "plan_version", "artifact"))):
        return False
    receipt = coord_state["receipts"].get(row["completion_receipt"])
    if receipt is not None:
        return receipt["lease_id"] == lease_id and receipt["kind"] == "completion"
    # Byte retention can prune the old receipt as well as its archive row.
    # Require the recorded successor's exact lineage before closing unreviewed.
    run = coord_state["runs"].get(successor[1])
    return (run is not None and run["generation"] == row["generation"] + 1
            and all(run[key] == row[key] for key in ("scope", "item_id", "root_id")))


def _roll_forward_stages(store, board_store, identity, host, lease_id):
    reviews = finalization(store)
    fstate = reviews.read()
    row = fstate["reviews"][lease_id]
    decision = row["decision"]
    # Every replay uses the journaled immutable body, never retry arguments.
    evidence = row["evidence"]
    coord = coordination(store)

    decision_digest_at_start = row["decision_digest"]

    def mark(stage, state_value=None):
        # Retry only the checkpoint, and never mark a superseding decision.
        def write(version):
            snapshot = reviews.read()
            if snapshot["version"] != version:
                raise WorkParallelConflict("Work finalization changed; reread")
            current = snapshot["reviews"].get(lease_id)
            require(current is not None and current["decision_digest"] == decision_digest_at_start,
                    "review decision changed before checkpoint")
            return reviews.mark(lease_id, stage, state_value=state_value, expected_version=version)

        return _finalization_write(reviews, write)

    if decision in ("approve", "close"):
        if not row["stages"]["accepted"]:
            current = store.read()
            store.main_accept(lease_id, plan_version=row["plan_version"], artifact=row["artifact"],
                              evidence=evidence, expected_version=current["version"])
            fstate, row = mark("accepted")
        # The result is retained by default. Cleanup remains a separately
        # verified policy; retention is safe and is itself the proof.
        cleanup = (UNCONFINED_CLEANUP_PROOF if row["workspace"] is None else
                   "retained verified workspace " + row["workspace"]["path"] + " at " + row["workspace"]["head"])
        if not row["stages"]["workspace"]:
            fstate, row = mark("workspace")
        if not row["stages"]["board"]:
            if decision == "approve":
                _board_accept(board_store, row["item_id"], row["artifact"], evidence)
            fstate, row = mark("board")
        if not row["stages"]["lease"]:
            current = store.read()
            store.finalize_accepted(lease_id, plan_version=row["plan_version"], artifact=row["artifact"],
                                    evidence=evidence, cleanup_proof=cleanup,
                                    expected_version=current["version"])
            fstate, row = mark("lease")
        if not row["stages"]["archive"]:
            from .work_history_assets import preserve_approved_transcript

            preserve_approved_transcript(store, lease_id)
            archived_rework = decision == "close" and _closed_rework_already_archived(
                coord.read(), store.read()["leases"].get(lease_id), row)
            if not archived_rework:
                _archive_retry(coord, lease_id, {"state": "done",
                                             "outcome": ("main accepted" if decision == "approve" else
                                                         "closed unreviewed: Work item resolved on the board"),
                                             "receipt_digest": row["completion_receipt"],
                                             "artifact_digest": row["artifact"], "published": False},
                           completion_receipt=row["completion_receipt"])
            fstate, row = mark("archive", state_value="finalized")
        return {"decision": decision, "lease_id": lease_id, "item_id": row["item_id"],
                "state": "finalized", "version": store.read()["version"],
                "finalization_version": fstate["version"]}

    if decision != "rework":
        raise WorkParallelError("decision must be approve or rework")
    replacement_id = row["replacement_lease_id"]
    leases = store.read()["leases"]
    # Celly 2026-11-20 (n1108): a rework replacement lease can be released by
    # orphan sweep before its coordination run exists (stages.accepted=True,
    # stages.board=False), or left reserved without adopting its P0 intent.
    retryable_launch = row["launch"]["state"] in ("none", "spawn_denied")
    restoring = row["stages"]["board"] and retryable_launch
    replacement_run = coord.read()["runs"].get(replacement_id)
    released = (row["stages"]["accepted"] and replacement_id not in leases
                and (not row["stages"]["board"] and replacement_run is None
                     or restoring and (replacement_run is None or (
                         replacement_run["state"] == "reserved" and replacement_run["agent_id"] is None))))
    if restoring and released:
        predecessor = leases.get(lease_id)
        require(predecessor is not None, "rework predecessor lease unavailable")
        refusal = _resume_approval_error(store, board_store.read(), predecessor)
        require(not refusal, refusal)
    unadopted_p0 = (not row["stages"]["board"] and replacement_id in leases
                    and leases[replacement_id]["state"] == "reserved"
                    and p0_state(store).approval_intent(
                        replacement_id, scope=identity, item_id=row["item_id"]) is None)
    if not row["stages"]["accepted"] or released or unadopted_p0:
        from .work_parallel import rework_admission
        current = store.read()
        owner = None
        p0_intent = _p0_continuation_intent(
            store, board_store, identity, row["item_id"], "rework", lease_id)
        if replacement_id not in current["leases"]:
            code, refusal = rework_admission(
                current, lease_id, now=time.time(),
                excluded_lease_ids=p0_state(store).active_lease_ids(),
                allow_retired_rereserve=restoring and released, replacement_ident=replacement_id,
                total_limit=store.total_limit)
            if p0_intent is not None and code in ("paused", "capacity", "launch_rate"):
                code, refusal = "", ""
            if not code:
                # The replacement belongs to this conversation's launcher; with
                # no exact live proof (ctl or REST for another conversation, an
                # unbound router) it waits for that conversation's own host.
                owner = _proven_owner(host, identity)
                if owner is None:
                    code, refusal = OWNER_OFFLINE, OWNER_OFFLINE_TEXT
            if code:
                # Admission is not available after the durable decision. The
                # submitted predecessor stays the duplicate fence; the host pump
                # retries through review_roll_forward. Never silently stuck.
                if not any(row["stages"].values()):
                    fstate, row = reviews.await_capacity(lease_id, code, refusal,
                                                         expected_version=reviews.read()["version"])
                elif row["state"] == "deciding":
                    # A swept reservation can leave accepted checkpointed but
                    # no replacement run. Keep its admission failure durable
                    # too; otherwise status reports progress with no cause.
                    fstate, row = reviews.block(lease_id, code, refusal,
                                                expected_version=reviews.read()["version"])
                return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
                        "state": row["state"], "finalization_version": fstate["version"],
                        "retry": "host_pump", "reason": refusal[:300]}
        try:
            existing = current["leases"].get(replacement_id)
            if p0_intent is not None and existing is not None and p0_intent["lease_id"] is None:
                p0_state(store).adopt_reserved(
                    p0_intent["intent_id"], current["leases"],
                    expected_version=p0_state(store).read()["version"])
                p0_intent = p0_state(store).read()["intents"][p0_intent["intent_id"]]
            if existing is None:
                store.reserve_rework(
                    lease_id, replacement_id, owner=owner,
                    expected_version=current["version"],
                    admission_bypass="p0" if p0_intent is not None else None,
                    p0_intent=p0_intent, allow_retired_rereserve=restoring and released)
                if p0_intent is not None:
                    p0_state(store).adopt_reserved(
                        p0_intent["intent_id"], store.read()["leases"],
                        expected_version=p0_state(store).read()["version"])
        except WorkParallelConflict:
            # Another host's roll-forward reserved first under the same CAS:
            # the deterministic replacement id makes its lease this one.
            if replacement_id not in store.read()["leases"]:
                raise
        if not row["stages"]["accepted"] or released:
            fstate, row = mark("accepted")
    replacement = store.read()["leases"].get(replacement_id)
    restoring_reserved = restoring and replacement is not None and replacement["state"] == "reserved"
    missing_workspace = (row["workspace"] is not None and (not row["stages"]["board"] or restoring_reserved)
                         and (replacement or {}).get("workspace") is None)
    if not row["stages"]["workspace"] or released or missing_workspace:
        # A result with no workspace has nothing to rebind: the replacement
        # resumes unconfined, like its predecessor.
        if row["workspace"] is not None:
            old = store.read()["leases"][lease_id]
            from .work_parallel_workspace import handoff_rebind
            ws = row["workspace"]
            rebound = handoff_rebind(old["workspace"]["repo"], lease_id, replacement_id,
                                     prior_generation=str(row["generation"]),
                                     replacement_generation=str(row["replacement_generation"]),
                                     receipt_digest=ws["receipt_digest"], expected_path=ws["path"],
                                     expected_branch=ws["branch"], expected_head=ws["head"],
                                     expected_dirty=ws["dirty"], prior_terminal=True, prior_slot=False)
            current = store.read()
            replacement = current["leases"].get(replacement_id)
            require(replacement is not None, "rework replacement lease unavailable")
            if (replacement.get("workspace") or {}).get("path") != rebound["path"]:
                store.attach_workspace(replacement_id, rebound, expected_version=current["version"])
        if not row["stages"]["workspace"] or released or missing_workspace:
            fstate, row = mark("workspace")
    if not row["stages"]["board"] or (restoring_reserved and replacement_run is None):
        approval = _assignment_approval(coord, board_store, row["root_id"], identity)
        current = coord.read()
        replacement_workspace = store.read()["leases"][row["replacement_lease_id"]].get("workspace")
        if row["replacement_lease_id"] not in current["runs"]:
            old_run = current["runs"].get(lease_id) or next((
                entry["run"] for entry in reversed(current["archive"])
                if entry["run"]["lease_id"] == lease_id and entry["run"].get("replaced_by") == replacement_id
            ), None)
            require(old_run is not None and (old_run.get("exit") or {}).get("kind") == "completion",
                    "completion coordination record unavailable")
            coord.record_assignment(identity, row["replacement_lease_id"], {
                "item_id": row["item_id"], "root_id": row["root_id"],
                "priority": row["priority"], "role": "resume",
                "generation": row["replacement_generation"],
                "approval_generation": approval[0] if approval else old_run["approval_generation"],
                "assigned_todos": copy.deepcopy(old_run["assigned_todos"]),
                "fingerprint": approval[1] if approval else row["fingerprint"],
                "workspace": (None if replacement_workspace is None else
                              {key: replacement_workspace[key] for key in ("path", "branch", "head")}),
                "created_at": time.time(),
            }, expected_version=current["version"],
                **_replacement_p0_authorization(store, identity, row["replacement_lease_id"], row["item_id"]))
        fstate, row = mark("board")
    if not row["stages"]["lease"]:
        current = coord.read()
        if lease_id in current["runs"]:
            coord.supersede(lease_id, row["replacement_lease_id"], expected_version=current["version"])
        else:
            archived = next((entry for entry in reversed(current["archive"])
                             if entry["run"]["lease_id"] == lease_id), None)
            require(archived is not None and archived["run"].get("replaced_by") == row["replacement_lease_id"],
                    "replacement coordination outcome unknown")
        current_ledger = store.read()
        old_lease = current_ledger["leases"].get(lease_id)
        if old_lease is not None and old_lease["state"] != "done":
            proof = (("reworked without a workspace" if row["workspace"] is None else "workspace rebound")
                     + " to resume lease " + row["replacement_lease_id"])
            store.retire_reworked(lease_id, row["replacement_lease_id"], proof=proof,
                                  expected_version=current_ledger["version"])
        fstate, row = mark("lease")
    if not row["stages"]["archive"]:
        fstate, row = mark("archive", state_value="rework_ready")
    # Capability is minted only when authenticated host consumes dispatch intent.
    # Main receives neither token nor hash.
    return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
            "state": "rework_ready", "finalization_version": fstate["version"],
            "dispatch": {"kind": "native_resume", "lease_id": row["replacement_lease_id"],
                         "role": "resume", "generation": row["replacement_generation"],
                         "workspace": None if row["workspace"] is None else row["workspace"]["path"]}}


def _active_stranded(store, identity, lease_id):
    row = stranded(store).read()["rows"].get(lease_id)
    if row is None or row["scope"] != identity or row["state"] == "done":
        return None
    return row


def _close_active_stranded(store, identity, lease_id, evidence):
    """Main closes a stranded result it verified itself; nothing blocks the close.

    ciel-barcode 2026-12-18 n79/n80: each fork's report named another worktree,
    so approve was refused; the rework roll-forward then failed "stale root
    approval" once the goal returned to planning, its replacement stayed
    reserved, and main could neither approve, close nor take over (user: "리워크
    배포 실패하는경우도있어", "차단하지말라고"). Closing ends the stranded row,
    releases a replacement that never launched, and retires the submitted lease
    with main's evidence. The board is not changed and the worktree is kept.
    """
    _converge_legacy_review(store, lease_id)
    rows = stranded(store)
    row = rows.read()["rows"][lease_id]
    replacement_id = row.get("replacement_lease_id")
    replacement = store.read()["leases"].get(replacement_id) if replacement_id else None
    left = []
    if replacement is not None and replacement["state"] == "reserved" and replacement["host_id"] is None:
        with _p0_launch_lock(store):
            intent = p0_state(store).approval_intent(replacement_id, scope=identity,
                                                     item_id=replacement["item_id"])
            left = _release_failed_reservation(
                store, replacement_id, intent, reason=("main closed the stranded result: " + evidence)[:500])
    _finalization_write(rows, lambda version: rows.done(lease_id, expected_version=version))
    retired = _retire_orphaned_stranded_lease(store, identity, lease_id,
                                              reason="closed by main: " + evidence[:1200])
    lease = store.read()["leases"].get(lease_id)
    result = retired or {"lease_id": lease_id, "item_id": row["item_id"],
                         "state": lease["state"] if lease is not None else "absent", "stranded_state": "done"}
    if replacement_id:
        current = store.read()["leases"].get(replacement_id)
        result["replacement"] = {"lease_id": replacement_id,
                                 "state": current["state"] if current is not None else "released",
                                 **({"not_released": left} if left else {})}
    return result


def _retire_orphaned_stranded_lease(store, identity, lease_id, *, reason=None):
    """Retire a submitted lease whose stranded review already ended.

    A resolved board item closes its stranded row (``done``) or a newer execution
    supersedes it (``superseded``). The stranded row alone was closed in older
    builds, leaving the ledger lease ``submitted`` forever: review publication
    then compared changed immutable stranded facts against the terminal row
    ("stranded facts changed"), takeover refused artifact leases and archive
    kept the lease active (Andy 2026-12-14, b247074b / n3622). Retiring the
    lease here is the exact close-without-approval path the finalization close
    uses: the board is never changed and the workspace is retained.
    """
    # The stranded sidecar decides first: publication calls this for every
    # submitted lease, and only a terminal stranded row makes it an orphan.
    side = stranded(store).read()["rows"].get(lease_id)
    if side is None or side["scope"] != identity or side["state"] not in ("done", "superseded"):
        return None
    lease = store.read()["leases"].get(lease_id)
    if (lease is None or lease["scope"] != identity or lease["state"] != "submitted"
            or lease.get("slot") or not lease.get("artifact")):
        return None
    review = finalization(store).read()["reviews"].get(lease_id)
    if review is not None and review.get("state") != "finalized":
        return None  # An active completion review owns its own roll-forward.
    evidence = ("Closed orphaned stranded result: stranded review is %s (%s); no active completion "
                "review remains for lease %s; the board was not changed." % (
                    side["state"], reason or "already terminal", lease_id))[:2000]
    current = store.read()
    store.main_accept(lease_id, plan_version=lease["plan_version"], artifact=lease["artifact"],
                      evidence=evidence, expected_version=current["version"])
    current = store.read()
    binding = lease.get("workspace") if isinstance(lease.get("workspace"), dict) else None
    cleanup = ("retained workspace as recorded: " + str(binding.get("path")) if binding and binding.get("path")
               else "no workspace: retained result without worktree")
    store.finalize_accepted(lease_id, plan_version=lease["plan_version"], artifact=lease["artifact"],
                            evidence=evidence, cleanup_proof=cleanup[:500],
                            expected_version=current["version"])
    return {"lease_id": lease_id, "item_id": lease["item_id"], "state": "done",
            "stranded_state": side["state"]}


def _retire_unjournaled_submitted_lease(store, identity, lease_id, *, how):
    """Close a submitted result that never got a review or stranded record.

    Builds before the review/stranded journals (Walkie leases from 2026-11-10)
    left slot-free submitted leases with an artifact and no sidecar row at all.
    _retire_orphaned_stranded_lease needs a terminal stranded row, so these
    stayed submitted for 860 h. The automatic sweep passes only board items that
    are already done or gone; main closes others explicitly. The result is closed
    unreviewed in one ledger write, never accepted or approved, the board is not
    changed and the workspace stays as recorded.
    """
    if stranded(store).read()["rows"].get(lease_id) is not None:
        return None  # The stranded lifecycle owns it.
    if finalization(store).read()["reviews"].get(lease_id) is not None:
        return None  # A completion review owns it.
    current = store.read()
    lease = current["leases"].get(lease_id)
    if (lease is None or lease["scope"] != identity or lease["role"] not in ("worker", "resume")
            or lease["state"] != "submitted" or lease.get("slot") or not lease.get("artifact")
            or lease.get("idle_proof") is None):
        return None
    run_row = coordination(store).read()["runs"].get(lease_id)
    if run_row is not None and run_row["state"] not in ("terminal", "handed_off", "superseded"):
        # Coordination has no exit for this execution yet (a durable exit
        # receipt makes a run terminal); never close it here.
        return None
    evidence = ("Closed unreviewed: Work item %s %s; lease %s had no review or stranded record. "
                "The result was not approved; the board was not changed." % (
                    lease["item_id"], how, lease_id))[:2000]
    binding = lease.get("workspace") if isinstance(lease.get("workspace"), dict) else None
    cleanup = ("retained workspace as recorded: " + str(binding.get("path")) if binding and binding.get("path")
               else "no workspace: retained result without worktree")
    store.close_submitted_unreviewed(lease_id, scope=identity, plan_version=lease["plan_version"],
                                     artifact=lease["artifact"], evidence=evidence,
                                     cleanup_proof=cleanup[:500], expected_version=current["version"])
    # The ledger close is the decision. A terminal coordination run of the same
    # lease is archived when present; a missing or non-terminal one is left as is.
    coord = coordination(store)
    try:
        run_row = coord.read()["runs"].get(lease_id)
        if run_row is not None and run_row["state"] in ("terminal", "handed_off", "superseded"):
            _archive_retry(coord, lease_id, {"state": "done", "outcome": "closed unreviewed: no review was recorded",
                                             "artifact_digest": lease["artifact"], "published": False})
    except (WorkParallelConflict, WorkParallelError):
        pass
    return {"lease_id": lease_id, "item_id": lease["item_id"], "state": "done", "unreviewed": True,
            "workspace": binding.get("path") if binding else None}


def _stranded_review(store, board_store, identity, host, args, finalization_version, *,
                     pin_prevalidated=False):
    """Main's decision on a stranded-v1 row: approve refused; rework recovers fresh.

    A matching stranded pin replaces the finalization-version check. A decision
    made on the exact earlier schema-5 projection is also valid when its version
    equals the tombstone old_version. A host restart drops its pin mapping and
    therefore uses this explicit version fallback.
    """
    rows = stranded(store)
    lease_id = args.get("lease_id")
    decision = args.get("decision")
    decision_id = args.get("decision_id")
    evidence = args.get("evidence")
    expected_pin = args.get("expected_review_pin")
    _observe_supersessions(store, identity)
    state = rows.read()
    row = state["rows"][lease_id]
    if row["state"] == "superseded":
        raise WorkParallelError("stranded result superseded by lease " + row["superseded"]["lease_id"]
                                + "; reread")
    if row["state"] == "intent":
        raise WorkParallelError("stranded result is not yet published; reread")
    pin_for_store = None
    if row["decision_id"] is None:
        if decision not in ("approve", "rework"):
            raise WorkParallelError("decision must be approve or rework")
        if decision == "approve":
            if row["kind"] == "no_report":
                raise WorkParallelError("no worker report: approve refused; rework creates a fresh workspace")
            raise WorkParallelError("workspace unavailable: " + row["reason"]
                                    + "; approve refused; rework creates a fresh workspace")
        if not pin_prevalidated:
            tombstone = row.get("legacy_review_removed") or {}
            if expected_pin is not None:
                from .work_parallel_finalization import review_pin_valid
                from .work_parallel_stranded import review_pin
                if not review_pin_valid(expected_pin):
                    raise WorkParallelError("expected_review_pin must be rp1: followed by 64 lowercase hex characters")
                if review_pin(row) == expected_pin:
                    pin_for_store = expected_pin
                elif args.get("expected_finalization_version") != tombstone.get("old_version"):
                    # An exact earlier schema-5 projection is carried across the
                    # frozen-schema tombstone by its old version. The pin itself
                    # is never persisted (R1); every stranded fact is rechecked.
                    raise WorkParallelConflict("review changed; reread")
            elif args.get("expected_finalization_version") not in (
                    finalization_version, tombstone.get("old_version")):
                raise WorkParallelConflict("Work finalization changed; reread")
        # Fresh terminal receipt, approval and supersession checks.
        _revalidate_stranded(store, board_store, row)
    elif decision != "rework":
        raise WorkParallelError("stranded review already decided differently")
    from .work_parallel_finalization import decision_digest, rework_sow_addendum
    from .work_sow_addenda import rework_details
    addendum = rework_sow_addendum("rework", args.get("sow_addendum"))
    details = rework_details(args)
    body_digest = decision_digest(lease_id, "rework", evidence,
                                  args.get("findings"), args.get("rework_instructions"), addendum)
    replacement_id = row["replacement_lease_id"] or hashlib.sha256(
        (lease_id + chr(0) + str(decision_id)).encode()).hexdigest()[:32]
    _finalization_write(rows, lambda version: rows.decide(
        lease_id, decision_id, body_digest, evidence, replacement_id, expected_version=version,
        expected_review_pin=pin_for_store, sow_addendum=addendum, rework_details=details))
    return {**_stranded_roll_forward(store, board_store, identity, host, lease_id),
            **_rework_advice("rework", addendum, details)}


def _stranded_roll_forward(store, board_store, identity, host, lease_id):
    """Advance a durable stranded decision from the sidecar alone; never silently stuck."""
    rows = stranded(store)
    try:
        return _stranded_roll_forward_stages(store, board_store, identity, host, lease_id)
    except WorkParallelConflict:
        raise
    except ValueError as error:
        row = rows.read()["rows"][lease_id]
        if row["state"] in ("recovered", "done", "superseded"):
            raise
        message = str(error)[:300] or type(error).__name__
        _finalization_write(rows, lambda version: rows.block(
            lease_id, "stage_failed", message, expected_version=version))
        return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
                "state": "deciding", "retry": "host_pump", "reason": message,
                "stranded_version": rows.read()["version"]}


def _stranded_roll_forward_stages(store, board_store, identity, host, lease_id):
    rows = stranded(store)
    # Supersession is checked before every replay: a recovery waiting for
    # admission must never start once another execution of the item exists.
    _observe_supersessions(store, identity)
    row = rows.read()["rows"][lease_id]
    if row["state"] == "superseded":
        return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
                "state": "superseded", "superseding_lease_id": row["superseded"]["lease_id"],
                "stranded_version": rows.read()["version"]}
    require(row["scope"] == identity and row["decision_id"] is not None,
            "no durable stranded decision to roll forward")
    replacement_id = row["replacement_lease_id"]
    coord = coordination(store)

    def mark(stage, state_value=None):
        _finalization_write(rows, lambda version: rows.mark(
            lease_id, stage, state_value=state_value, expected_version=version))
        return rows.read()["rows"][lease_id]

    # Celly 2026-11-19/20: recovery leases can be released before their
    # coordination run exists, or left reserved without adopting their P0 intent
    # / attaching their workspace after a mid-stage failure. Recover all three.
    leases = store.read()["leases"]
    restoring = row["stages"]["coordination"] and row["launch"]["state"] in ("none", "spawn_denied")
    replacement_run = coord.read()["runs"].get(replacement_id)
    released = (row["stages"]["reserved"] and replacement_id not in leases
                and (not row["stages"]["coordination"] and replacement_run is None
                     or restoring and (replacement_run is None or (
                         replacement_run["state"] == "reserved" and replacement_run["agent_id"] is None))))
    if restoring and released:
        predecessor = leases.get(lease_id)
        require(predecessor is not None, "stranded predecessor lease unavailable")
        refusal = _resume_approval_error(store, board_store.read(), predecessor)
        require(not refusal, refusal)
    unadopted_p0 = (not row["stages"]["coordination"] and replacement_id in leases
                    and leases[replacement_id]["state"] == "reserved"
                    and p0_state(store).approval_intent(
                        replacement_id, scope=identity, item_id=row["item_id"]) is None)
    if not row["stages"]["reserved"] or released or unadopted_p0:
        current = store.read()
        p0_intent = _p0_continuation_intent(
            store, board_store, identity, row["item_id"],
            "stranded_recovery", lease_id)
        existing = current["leases"].get(replacement_id)
        if existing is None:
            code, refusal = _stranded_admission(current, identity, row, store.total_limit,
                                                p0_state(store).active_lease_ids())
            if p0_intent is not None and code in ("paused", "capacity", "launch_rate"):
                code, refusal = "", ""
            owner = None
            if not code:
                owner = _proven_owner(host, identity)
                if owner is None:
                    code, refusal = OWNER_OFFLINE, OWNER_OFFLINE_TEXT
            if code:
                if row["state"] != "recovered":
                    _finalization_write(rows, lambda version: rows.block(
                        lease_id, code, refusal, expected_version=version))
                return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
                        "state": "awaiting_capacity", "retry": "host_pump", "reason": refusal[:300],
                        "stranded_version": rows.read()["version"]}
            # Recovery, not a rework attempt: the predecessor's counter is kept.
            try:
                store.reserve_stranded_recovery(
                    lease_id, replacement_id, owner=owner,
                    expected_version=current["version"],
                    admission_bypass="p0" if p0_intent is not None else None,
                    p0_intent=p0_intent, allow_retired_rereserve=restoring and released)
                if p0_intent is not None:
                    p0_state(store).adopt_reserved(
                        p0_intent["intent_id"], store.read()["leases"],
                        expected_version=p0_state(store).read()["version"])
            except WorkParallelConflict:
                if replacement_id not in store.read()["leases"]:
                    raise
        elif p0_intent is not None and p0_intent["lease_id"] is None:
            p0_state(store).adopt_reserved(
                p0_intent["intent_id"], current["leases"],
                expected_version=p0_state(store).read()["version"])
        if not row["stages"]["reserved"] or released:
            row = mark("reserved")
    if replacement_id not in store.read()["leases"]:
        # The recovery lease was reserved and later released without starting
        # (its P0 intent was cancelled). Celly 2026-11-19: the lookups below then
        # raised KeyError on every pump, an uncaught router error each 16 s.
        # Nothing can roll forward from here; main decides the result again.
        return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"],
                "state": "recovery_lease_released", "retry": "main_review",
                "reason": "the recovery lease of this stranded result was released before it started; "
                          "decide the result again with work_parallel_item_review",
                "stranded_version": rows.read()["version"]}
    replacement = store.read()["leases"].get(replacement_id)
    restoring_reserved = restoring and replacement is not None and replacement["state"] == "reserved"
    missing_workspace = ((not row["stages"]["coordination"] or restoring_reserved)
                         and (replacement or {}).get("workspace") is None)
    if not row["stages"]["workspace"] or released or missing_workspace:
        # The retained worktree cannot be verified: a fresh owned worktree.
        # The broken one stays retained, never reused or removed. A re-reserved
        # recovery gets the worktree its id already owns (prepare verifies it).
        from .work_parallel_workspace import prepare
        fresh = prepare(row["binding"]["repo"], replacement_id)
        current = store.read()
        if (current["leases"][replacement_id].get("workspace") or {}).get("path") != fresh["path"]:
            store.attach_workspace(replacement_id, fresh, expected_version=current["version"])
        if not row["stages"]["workspace"] or released or missing_workspace:
            row = mark("workspace")
    if not row["stages"]["coordination"] or (restoring_reserved and replacement_run is None):
        approval = _assignment_approval(coord, board_store, row["root_id"], identity)
        cstate = coord.read()
        replacement_ws = (store.read()["leases"].get(replacement_id) or {}).get("workspace")
        require(replacement_ws is not None, "stranded replacement workspace unavailable")
        old_run = cstate["runs"].get(lease_id)
        if old_run is None:
            old_run = next((entry["run"] for entry in reversed(cstate["archive"])
                            if entry["run"]["lease_id"] == lease_id), None)
        require(old_run is not None and (old_run.get("exit") or {}).get("digest") == row["completion_receipt"],
                "stranded coordination record unavailable")
        if replacement_id not in cstate["runs"] and (restoring_reserved or old_run.get("replaced_by") != replacement_id):
            coord.record_assignment(identity, replacement_id, {
                "item_id": row["item_id"], "root_id": row["root_id"], "priority": row["priority"],
                "role": "resume", "generation": row["replacement_generation"],
                "approval_generation": approval[0] if approval else old_run["approval_generation"],
                "assigned_todos": copy.deepcopy(old_run["assigned_todos"]),
                "fingerprint": approval[1] if approval else row["fingerprint"],
                "workspace": {key: replacement_ws[key] for key in ("path", "branch", "head")},
                "created_at": time.time()}, expected_version=cstate["version"],
                **_replacement_p0_authorization(store, identity, replacement_id, row["item_id"]))
        cstate = coord.read()
        if lease_id in cstate["runs"]:
            coord.supersede(lease_id, replacement_id, expected_version=cstate["version"])
        else:
            archived = next((entry for entry in reversed(cstate["archive"])
                             if entry["run"]["lease_id"] == lease_id), None)
            require(archived is not None and archived["run"].get("replaced_by") == replacement_id,
                    "replacement coordination outcome unknown")
        row = mark("coordination")
    if not row["stages"]["retired"]:
        current = store.read()
        old = current["leases"].get(lease_id)
        if old is not None and old["state"] == "submitted":
            store.retire_stranded(lease_id, replacement_id,
                                  proof="stranded result recovered in a fresh workspace by lease " + replacement_id,
                                  expected_version=current["version"])
        row = mark("retired", state_value="recovered")
    workspace = (store.read()["leases"].get(replacement_id) or {}).get("workspace") or {}
    return {"decision": "rework", "lease_id": lease_id, "item_id": row["item_id"], "state": "rework_ready",
            "stranded_version": rows.read()["version"],
            "dispatch": {"kind": "native_resume", "lease_id": replacement_id, "role": "resume",
                         "generation": row["replacement_generation"], "workspace": workspace.get("path"),
                         "recovery": row["kind"]}}


COORDINATION_BIND_ATTEMPTS = 8


def _finalization_write(reviews, write):
    """Run one host-observed finalization write from a version read just before it.

    Finalization is one device-wide CAS domain: an unrelated review, wake or
    launch write can move its version between a handler's read and its write.
    The handler supplies no version of its own and the store re-checks every
    precondition on the state it then reads, so the write is repeated from a
    fresh read. Only that version race is repeated; any other refusal is final.
    When the race persists, the wording is the one parallelEvent retries.
    """
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        try:
            return write(reviews.read()["version"])
        except WorkParallelConflict:
            continue
    raise WorkParallelConflict("Work finalization state changed; reread")


def _run_bind_refusal(cstate, ident, agent):
    """True when an existing coordination run cannot take this agent."""
    run_row = cstate.get("runs", {}).get(ident)
    if run_row is None:
        return False
    bindable = run_row["state"] == "reserved" and run_row["agent_id"] is None
    taken = any(other["agent_id"] == agent and key != ident
                and other["state"] not in ("terminal", "superseded", "handed_off")
                for key, other in cstate["runs"].items())
    return not (bindable or run_row["agent_id"] == agent) or taken


def _bind_coordination_run(store, ident, agent, agent_name):
    """Bind the coordination half of a ledger-bound lease.

    The coordination file is device-wide, so any unrelated write (a native
    observation, receipt or diagnostic from any session) can move its version
    between our read and the CAS. Bindability is re-read on every attempt. An
    already-bound run for this agent and a missing (legacy) run are success.
    """
    coord = coordination(store)
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        cstate = coord.read()
        run_row = cstate.get("runs", {}).get(ident)
        if run_row is None or run_row["agent_id"] == agent:
            return
        if _run_bind_refusal(cstate, ident, agent):
            raise WorkParallelError("run is not bindable")
        try:
            coord.bind_run(ident, agent, agent_name or agent, expected_version=cstate["version"])
            return
        except WorkParallelConflict:
            continue
    # The ledger half is durable. A host retry of this bind takes the
    # idempotent branch, which completes the run; the mod retries this wording.
    raise WorkParallelConflict("Work coordination state changed; reread")


MAX_NATIVE_SKIPPED = 64
NATIVE_ROW_FIELDS = frozenset(("lease_id", "agent_id", "agent_name", "status"))


def _partition_native_rows(rows, leases):
    """Split host rows into ones naming this conversation's bound fork and the rest."""
    from .work_parallel_native import MAX_ROWS_PER_OBSERVATION, NATIVE_STATUSES
    if len(rows) > MAX_ROWS_PER_OBSERVATION:
        raise WorkParallelError("native rows")
    valid, skipped, seen = [], [], set()
    for row in rows:
        lease_id = row.get("lease_id") if type(row) is dict else None
        if type(row) is not dict or not set(row) <= NATIVE_ROW_FIELDS or not (
                {"lease_id", "agent_id", "status"} <= set(row)):
            reason = "native row fields"
        elif lease_id not in leases:
            reason = "native row names no lease of this conversation"
        elif leases[lease_id]["host_id"] is None or row["agent_id"] != leases[lease_id]["host_id"]:
            reason = "native row is not this lease's bound fork"
        elif row["status"] not in NATIVE_STATUSES:
            reason = "native status"
        elif row.get("agent_name") is not None and not (
                isinstance(row["agent_name"], str) and 0 < len(row["agent_name"]) <= 200
                and chr(0) not in row["agent_name"]):
            reason = "native agent name"
        elif lease_id in seen:
            reason = "duplicate native row"
        else:
            seen.add(lease_id)
            valid.append(row)
            continue
        skipped.append({"lease_id": lease_id[:200] if isinstance(lease_id, str) else None,
                        "reason": reason})
    return valid, skipped


def _observe_coordination_row(store, identity, lease, row):
    """Apply one observed row to coordination; never raise for one bad row.

    Returns "" when applied, "observed_terminal" for a run that already ended
    without its bind recorded, or a bounded reason for a skipped row.
    """
    coord = coordination(store)
    try:
        run_row = coord.read().get("runs", {}).get(lease["id"])
        if run_row is None:
            return ""
        if run_row["agent_id"] is None and run_row["state"] != "reserved":
            # The run left "reserved" (a receipt landed) before its bind was
            # recorded, so it can no longer be bound. The ledger and native list
            # agree on the agent; the run's own exit receipt is authoritative.
            return "observed_terminal"
        # A ledger bind whose coordination half was lost is completed from this
        # positive observation of the same durable agent.
        _bind_coordination_run(store, lease["id"], lease["host_id"],
                               lease.get("agent_name") or row.get("agent_name"))
        parked = lease.get("state") == "waiting_input" and not lease.get("slot")
        for attempt in range(3):
            try:
                coord.update_native(lease["id"], row["status"], expected_version=coord.read()["version"],
                                    parked=parked)
                return ""
            except WorkParallelConflict:
                if attempt == 2:
                    raise
    except WorkParallelError as error:
        _native_diagnostic(coord, identity, lease["priority"])
        return (str(error) or type(error).__name__)[:200]
    return ""


NATIVE_IDLE_STATUSES = frozenset(("idle", "completed", "failed", "killed"))


def _settle_observed_question_slot(store, identity, observed_lease, row, host):
    """A fresh owned idle observation can finish a missed question-slot release."""
    if (observed_lease["state"] != "waiting_input" or not observed_lease["slot"]
            or row["status"] not in NATIVE_IDLE_STATUSES):
        return
    ident = observed_lease["id"]
    current = store.read()
    if (current["leases"].get(ident) != observed_lease
            or _restart_owner_class(store, ident, host.get("launch_nonce")) != "own"):
        return
    coord = coordination(store).read()
    run = coord["runs"].get(ident) or {}
    exit_row = run.get("exit") or {}
    receipt = coord["receipts"].get(exit_row.get("digest")) or {}
    if (run.get("agent_id") != row["agent_id"] or exit_row.get("kind") != "question"
            or receipt.get("kind") != "question" or receipt.get("lease_id") != ident):
        return
    native = native_evidence(store).read()["records"].get(ident) or {}
    if (native.get("status") != row["status"] or native.get("agent_id") != row["agent_id"]
            or native.get("missing_since") is not None
            or native.get("last_seen_at", 0) < receipt["created_at"]
            or p0_state(store).open_send_for_lease(ident) is not None):
        return
    journal = recovery_state(store)
    recovery = journal.open_for_lease(identity, ident)
    if recovery is not None:
        # A prepared attempt has not crossed the one-shot native-send boundary.
        # Only cancel the exact, aged attempt; CAS refuses a concurrent advance.
        if (recovery["state"] != "prepared" or recovery["agent_id"] != row["agent_id"]
                or recovery["generation"] != run["generation"]
                or recovery["question_digest"] != exit_row["digest"]
                or native.get("last_seen_at", 0) < recovery["updated_at"]
                or time.time() - recovery["updated_at"] < STALE_PREPARED_RECOVERY_SECONDS):
            return
        journal.cancel_prepared(recovery["attempt_id"], expected_version=journal.read()["version"])
    # No retry against a newer ledger: the observation predates that change.
    store.wait(ident, proof="host: question receipt and native " + row["status"],
               expected_version=current["version"])


def _settle_split_handoffs(store, identity):
    """Finish handoffs whose receipt landed but whose ledger half did not.

    An older build wrote the coordination receipt before the ledger checked the
    proof, so a refused handoff left the run handed_off and the lease running
    with its slot (Prody 2026-11-22 n1076). The host counts the receipt as the
    exit and stops the fork, so nothing else releases the slot. The durable
    receipt is the fork's own structured handoff; it is committed once the
    fork's native turn is observed ended (an idle-class status that changed
    after the receipt was stored), so the fork's own report call has returned.
    """
    coord = coordination(store)
    cstate = coord.read()
    records = native_evidence(store).read().get("records", {})
    settled = []
    for lease_id, lease in store.read()["leases"].items():
        if lease["scope"] != identity or lease["state"] != "running" or not lease["slot"] or not lease["host_id"]:
            continue
        run = cstate["runs"].get(lease_id) or {}
        exit_row = run.get("exit") or {}
        receipt = cstate["receipts"].get(exit_row.get("digest") or "")
        record = records.get(lease_id) or {}
        if (exit_row.get("kind") != "handoff" or receipt is None or receipt["lease_id"] != lease_id
                or receipt["kind"] != "handoff" or record.get("agent_id") != lease["host_id"]
                or record.get("status") not in NATIVE_IDLE_STATUSES
                or not record.get("status_changed_at", 0) >= receipt["created_at"]):
            continue
        try:
            def settle(lease_id=lease_id, digest_value=receipt["digest"], status=record["status"]):
                current = store.read()
                row = current["leases"].get(lease_id)
                if row is None or row["state"] != "running" or not row["slot"]:
                    return
                store.report_handoff(lease_id, plan_version=row["plan_version"], receipt_digest=digest_value,
                                     proof="host: fork's durable handoff receipt; native " + status
                                           + " after it; ledger half was refused before this fix",
                                     expected_version=current["version"])
            _retry_conflict(settle)
            side = p0_state(store)
            side.close_lease_intents(lease_id, expected_version=side.read()["version"])
            settled.append(lease_id)
        except WorkParallelError:
            continue
    return settled


def _settle_split_completions(store, identity):
    """Finish completions whose durable receipt landed while the ledger half failed.

    Celly 2026-12-01 (n181/n192/n182): before ledger retention (9b9dfd4), a
    2 MiB byte-limit failure on work-parallel.json left three runs with a final
    completion receipt in coordination while their ledger leases stayed
    ``running`` with ``slot=True`` and held 2 P1 + 1 P3 slots after the forks
    ended. Once the fork's native turn is observed ended after the receipt (or
    coordination already recorded a terminal native status after the receipt),
    commit the ledger half as ``submitted`` (releasing the slot) using the
    durable receipt digest and publish its main review row.
    """
    coord = coordination(store)
    cstate = coord.read()
    records = native_evidence(store).read().get("records", {})
    settled, published = [], []
    for lease_id, lease in store.read()["leases"].items():
        if lease["scope"] != identity or lease["state"] != "running" or not lease["slot"] or not lease["host_id"]:
            continue
        run = cstate["runs"].get(lease_id) or {}
        exit_row = run.get("exit") or {}
        receipt = cstate["receipts"].get(exit_row.get("digest") or "")
        if (exit_row.get("kind") != "completion" or receipt is None
                or receipt["lease_id"] != lease_id or receipt["kind"] != "completion"):
            continue
        record = records.get(lease_id) or {}
        native_ended = (record.get("agent_id") == lease["host_id"]
                        and record.get("status") in NATIVE_IDLE_STATUSES
                        and record.get("status_changed_at", 0) >= receipt["created_at"])
        coord_terminal = (run.get("agent_id") == lease["host_id"]
                          and run.get("native_status") in ("completed", "failed", "killed")
                          and (run.get("native_seen_at") or 0) >= receipt["created_at"])
        if not (native_ended or coord_terminal):
            continue
        status = (record.get("status") if native_ended else run.get("native_status")) or "idle"
        try:
            summary_body = coord.detail(receipt["digest"]).get("summary") or ""
        except WorkParallelError:
            summary_body = ""
        proof = _clip(
            f"host: settled split completion receipt {receipt['digest']}; native {status} after it"
            + (f"; {summary_body}" if summary_body else ""),
            2000,
        )
        try:
            def settle(lease_id=lease_id, digest_value=receipt["digest"], evidence=proof):
                current = store.read()
                row = current["leases"].get(lease_id)
                if row is None or row["state"] != "running" or not row["slot"]:
                    return
                store.report_completion(lease_id, plan_version=row["plan_version"],
                                        artifact=digest_value, evidence=evidence,
                                        expected_version=current["version"])
            _retry_conflict(settle)
            side = p0_state(store)
            side.close_lease_intents(lease_id, expected_version=side.read()["version"])
            settled.append(lease_id)
        except WorkParallelError:
            continue
        updated = store.read()["leases"].get(lease_id)
        if updated is not None and updated["state"] == "submitted" and not _has_review_row(store, lease_id):
            try:
                _observe_idle_and_publish_review(store, identity, updated, "Native status: " + status)
                if _has_review_row(store, lease_id):
                    published.append(lease_id)
            except ValueError:
                pass
    return settled, published


STALE_UNBOUND_RESERVATION_SECONDS = 900.0


def _release_stale_unbound_reservations(store, identity, *, host=None, observed_names=frozenset()):
    """Release worker reservations left unbound and workspace-less past the grace window.

    Andy 2026-12-01 (n3281 a44832cd): a mid-worktree-prepare router crash
    (0xc0000005 during git subprocess) left a reserved+slot=True worker lease
    with host_id=None and workspace=None while the owning session stayed alive.
    The mod's releaseLostReserves ignored workspace_path===null, so the P3 slot
    stayed wedged permanently. Only reservations with host_id=None,
    workspace=None, no matching live native agent name, and age >= 15 minutes
    (measured from the newer of lease.created_at and coordination.reserved_at,
    ignoring small synthetic test timestamps < 1e9) are released.
    """
    now = time.time()
    coord = coordination(store)
    cstate = coord.read()
    released = []
    leases_doc = store.read()
    candidates = [
        lease for lease in leases_doc["leases"].values()
        if (lease["scope"] == identity and lease["state"] == "reserved"
            and lease.get("host_id") is None and lease.get("slot") is True
            and lease.get("role") == "worker" and lease.get("workspace") is None)
    ]
    if not candidates:
        return released
    owner_classes = _owner_classes(store, [lease["id"] for lease in candidates],
                                   (host or {}).get("launch_nonce"))
    for lease in candidates:
        lease_id = lease["id"]
        # Absence from a local agent list is not proof that another launcher
        # has no in-flight spawn. This is evidence for automatic cleanup, not
        # an authorization rule for a main session requesting an explicit action.
        if lease.get("owner") is not None and owner_classes.get(lease_id) in ("other_live", "unknown"):
            continue
        dispatch_name = lease.get("dispatch_name")
        if dispatch_name and dispatch_name in observed_names:
            continue
        run = cstate.get("runs", {}).get(lease_id) or {}
        if run.get("agent_id") is not None:
            continue
        stamps = [t for t in (lease.get("created_at"), run.get("reserved_at"), run.get("state_changed_at"))
                  if isinstance(t, (int, float)) and t >= 1_000_000_000]
        if not stamps:
            continue
        if now - max(stamps) < STALE_UNBOUND_RESERVATION_SECONDS:
            continue
        try:
            def release(lease_id=lease_id):
                current = store.read()
                row = current["leases"].get(lease_id)
                if (row is None or row["state"] != "reserved" or row.get("host_id") is not None
                        or row.get("workspace") is not None):
                    return False
                store.release_unbound(
                    lease_id,
                    proof="host: stale unbound workspace-less reservation never completed preparation or bound a fork",
                    expected_version=current["version"],
                )
                return True
            did = _retry_conflict(release)
            if not did:
                continue
        except WorkParallelError:
            continue
        if lease_id in coord.read().get("runs", {}):
            try:
                _retry_conflict(lambda lid=lease_id: coord.cancel_reserved(
                    lid, outcome="stale unbound workspace-less reservation released",
                    expected_version=coord.read()["version"]))
            except WorkParallelError:
                pass
        try:
            side = p0_state(store)
            side.close_lease_intents(lease_id, expected_version=side.read()["version"])
        except WorkParallelError:
            pass
        released.append(lease_id)
    return released


def _publish_native_idle_review(store, identity, row):
    """Publish a submitted result's review from a listed idle fork row.

    The row is the same positive host evidence a turn-end ``reconcile
    state=idle`` carries (the mod's own $.agent.list), so the review no longer
    waits for main's next turn end (Andy n2505, 2026-11-20). Only a submitted,
    slot-free lease whose run holds this agent's completion receipt qualifies;
    an absent row is never death and publishes nothing. Returns "published",
    "" when nothing applied, or a bounded reason for one row that failed.
    """
    if row["status"] not in NATIVE_IDLE_STATUSES or _has_review_row(store, row["lease_id"]):
        return ""
    lease = store.read()["leases"].get(row["lease_id"])
    run = coordination(store).read().get("runs", {}).get(row["lease_id"])
    if (lease is None or lease["state"] != "submitted" or lease["slot"]
            or lease["host_id"] != row["agent_id"] or run is None
            or run["agent_id"] != row["agent_id"] or (run.get("exit") or {}).get("kind") != "completion"):
        return ""
    try:
        _observe_idle_and_publish_review(store, identity, lease,
                                         "Native agent.list status: " + row["status"])
    except ValueError as error:
        return (str(error) or type(error).__name__)[:200]
    return "published" if _has_review_row(store, row["lease_id"]) else ""


def _native_diagnostic(coord, identity, priority):
    """Best effort, bounded (capped list, consecutive repeats collapse)."""
    for _ in range(3):
        try:
            coord.diagnostic(identity, priority, "native_uncertain", expected_version=coord.read()["version"])
            return
        except WorkParallelConflict:
            continue
        except WorkParallelError:
            return


def _repair_lost_coordination_bind(store, lease):
    """Bind a still-reserved coordination run to the lease's ledger agent."""
    if lease.get("host_id") is None:
        return
    run_row = coordination(store).read().get("runs", {}).get(lease["id"])
    if run_row is not None and run_row["state"] == "reserved" and run_row["agent_id"] is None:
        _bind_coordination_run(store, lease["id"], lease["host_id"], lease.get("agent_name"))


RESTART_TERMINAL_PROOF = "Submitted completion fork absent from agent.list after restart"


def _restart_submitted_terminal(store, identity, lease_id, generation, receipt_digest,
                                absent_agent_id, absent_from_complete_list, *, caller_nonce=None):
    """Publish a review after the current host proves this exact fork absent."""
    lease = store.read()["leases"].get(lease_id)
    # A lease with no workspace (session folder not a git repository) is
    # published the same way; its review carries no snapshot.
    require(lease is not None and lease["scope"] == identity and lease["state"] == "submitted"
            and lease["slot"] is False and lease.get("host_id") is not None,
            "submitted restart lease required")
    require(absent_from_complete_list is True,
            "host must assert absence from its complete current agent list")
    require(absent_agent_id == lease["host_id"], "host must assert this exact submitted fork absent")
    require(integer(generation, 1) and digest(receipt_digest),
            "exact generation and completion receipt required")
    coord = coordination(store)

    def exact_run():
        run_row = coord.read().get("runs", {}).get(lease_id)
        require(run_row is not None and run_row["agent_id"] == absent_agent_id
                and run_row["generation"] == generation
                and (run_row["exit"] or {}) == {"kind": "completion", "digest": receipt_digest},
                "exact durable completion receipt required before a restart terminal observation")
        return run_row

    result = {"lease_id": lease_id, "generation": generation,
              "completion_receipt": receipt_digest, "observed_terminal": True}
    # A review with a recorded decision is no longer "pending" (validated
    # invariant: pending <=> decision is None). Its saga owns every later write:
    # approve restores a reopened run before archive, and rework may already
    # have rebound this workspace, which the old manifest then refuses. The
    # exact receipt is still checked; nothing is written.
    review = finalization(store).read()["reviews"].get(lease_id)
    side = stranded(store).read()["rows"].get(lease_id)
    if ((review is not None and review["decision"] is not None)
            or (side is not None and (side["decision_id"] is not None or side["state"] == "done"))):
        exact_run()
        return {**result, "review_pending": False}
    exact_run()
    # A process-local list cannot prove that a fork on another live process
    # has stopped, even when both processes control the same Work scope.
    from .work_parallel_attachments import OTHER_LIVE
    if _restart_owner_class(store, lease_id, caller_nonce) == OTHER_LIVE:
        _record_owner_wait(store, identity, lease_id, "owner_live", caller_nonce)
        from .work_parallel_failures import OWNER_LIVE_TEXT
        raise WorkParallelError(OWNER_LIVE_TEXT)
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        if exact_run()["state"] == "terminal":
            break
        try:
            coord.update_native(lease_id, "missing", expected_version=coord.read()["version"])
        except WorkParallelConflict:
            continue
    else:
        raise WorkParallelConflict("Work coordination changed; reread")
    # Enter the converging helper. With no review, this restart is the idle
    # observation. With a pending review, the ledger proof is kept and only the
    # workspace is converged to it: pending is idempotent, so a proof mismatch
    # is repaired without a second row or wake, and matched proofs write nothing.
    current = store.read()["leases"][lease_id]
    reviewed = _has_review_row(store, lease_id)
    proof = current.get("idle_proof") if reviewed and text(current.get("idle_proof")) else RESTART_TERMINAL_PROOF
    _observe_idle_and_publish_review(store, identity, current, proof)
    return {**result, "review_pending": _has_review_row(store, lease_id)}


def _has_review_row(store, lease_id):
    return (lease_id in finalization(store).read()["reviews"]
            or lease_id in stranded(store).read()["rows"])


def _launch_handoff_drift(launch):
    match = re.search(r"(?:^|; )handoff_drift=(true|false|unknown|not_applicable)(?:;|$)",
                      str(launch.get("proof") or ""))
    if match is None or match.group(1) == "unknown":
        return "unknown"
    if match.group(1) == "not_applicable":
        return "not_applicable"
    return match.group(1) == "true"


def _launch_view(launch):
    """Host-facing launch result: the nonce is echoed only as a match flag."""
    view = {key: launch[key] for key in ("state", "dispatch_name", "attempt", "generation", "agent_id",
                                         "proof", "launch_ref", "updated_at")}
    view["audit"] = [{key: row[key] for key in ("kind", "dispatch_name", "attempt", "at", "detail")}
                     for row in launch["audit"][-5:]]
    return view


def _rework_review_for(store, lease):
    if lease["role"] != "resume":
        return None
    row = next((row for row in finalization(store).read()["reviews"].values()
                if row.get("replacement_lease_id") == lease["id"]), None)
    if row is None:
        row = next((row for row in stranded(store).read()["rows"].values()
                    if row["replacement_lease_id"] == lease["id"]), None)
    return row


def _owner_classes(store, lease_ids, caller_nonce, *, identity_now=None):
    """{lease_id: owner class} relative to the caller, reading each store once.

    A Work scope identifies the conversation; this classification describes
    native process evidence. In particular, a process-local agent list cannot
    establish the absence of a fork hosted by another live process.
    """
    leases = store.read()["leases"]
    side = attachments(store)
    try:
        doc = side.read()
    except Exception:
        return {lease_id: "unknown" for lease_id in lease_ids}
    launch_nonce = {}
    try:
        for journal, key in ((finalization(store), "reviews"), (stranded(store), "rows")):
            for row in journal.read()[key].values():
                launch = row.get("launch") or {}
                if row.get("replacement_lease_id") and launch.get("host_nonce") and launch.get("agent_id"):
                    launch_nonce[row["replacement_lease_id"]] = (launch["host_nonce"], launch["agent_id"])
    except Exception:
        # An unreadable launch journal hides which process spawned a
        # replacement: nothing is proven, so every owner reads unknown.
        return {lease_id: "unknown" for lease_id in lease_ids}
    result = {}
    for lease_id in lease_ids:
        lease = leases.get(lease_id) or {}
        nonce, agent = launch_nonce.get(lease_id, (None, None))
        if nonce is not None and agent == lease.get("host_id"):
            result[lease_id] = side.owner_class(nonce, caller_nonce, doc=doc, identity_now=identity_now)
        else:
            result[lease_id] = side.lease_owner_class(lease.get("owner"), caller_nonce, doc=doc,
                                                     identity_now=identity_now)
    return result


def _restart_owner_class(store, lease_id, caller_nonce):
    """The owner class of one lease's fork relative to the caller (see _owner_classes)."""
    return _owner_classes(store, [lease_id], caller_nonce)[lease_id]


def _owner_unknown_text():
    from .work_parallel_failures import OWNER_UNKNOWN_TEXT
    return OWNER_UNKNOWN_TEXT


def _record_owner_wait(store, identity, lease_id, code, owner_nonce):
    from .work_parallel_failures import WorkParallelFailureLog
    # The failure sidecar hashes this bounded dedup key again; this digest keeps
    # a full lease id + nonce below that API's 64-character input limit.
    key = "r2:" + hashlib.sha256((str(lease_id or "-") + "\0" + str(owner_nonce or "unknown"))
                                  .encode("utf-8")).hexdigest()[:32]
    WorkParallelFailureLog.beside(store.path).record(identity, code, lease_id=lease_id, dedup_key=key)


def _launch_journal(store, replacement_lease_id):
    """The journal that owns a replacement's launch record: finalization unless stranded-v1."""
    if any(row["replacement_lease_id"] == replacement_lease_id
           for row in stranded(store).read()["rows"].values()):
        return stranded(store)
    return finalization(store)


def _check_rework_launch(store, lease, host):
    """Refuse a ledger bind before it commits unless the exact launch was observed."""
    row = _rework_review_for(store, lease)
    if row is None:
        return
    launch = row["launch"]
    agent = host.get("host_id")
    if not ((launch["state"] in ("spawn_observed", "bound") and launch["agent_id"] == agent)
            or (launch["state"] == "launch_intent" and host.get("agent_name") is not None
                and launch["dispatch_name"] == host.get("agent_name"))):
        raise WorkParallelError("rework launch intent was not observed for this agent")


def _merge_handoff_drift(before, after):
    first, second = before.get("changed_before_bind"), after.get("changed_before_bind")
    if True in (first, second):
        return True
    if first is False and second is False and before.get("current_digest") == after.get("current_digest"):
        return False
    if first == "not_applicable" and second == "not_applicable":
        return "not_applicable"
    return "unknown"


def _bind_rework_launch(store, lease, host, handoff_drift="unknown"):
    """Mark a main-review rework launch bound; legacy resume leases are untouched.

    Finalization is a separate CAS domain. Any unrelated review/wake write can
    move its version after the read, so re-read on every bounded attempt. An
    identical replay for an already-bound launch is idempotent.
    """
    if lease["role"] != "resume":
        return
    reviews = _launch_journal(store, lease["id"])
    for _ in range(COORDINATION_BIND_ATTEMPTS):
        fstate = reviews.read()
        if not any(row.get("replacement_lease_id") == lease["id"]
                   for row in (fstate.get("reviews") or fstate.get("rows") or {}).values()):
            return
        try:
            reviews.launch_bound(lease["id"], host.get("host_id"), host.get("agent_name"),
                                 handoff_drift=handoff_drift, expected_version=fstate["version"])
            return
        except WorkParallelConflict:
            continue
    # The ledger and coordination halves may already be durable. This exact
    # wording is retried by parallelEvent; a later idempotent bind repairs the
    # finalization and workspace halves too.
    raise WorkParallelConflict("Work finalization state changed; reread")


def _orphan_preview(store, *, include_dead_parked=False):
    d = store.read()
    rows = []
    parked_ids = [lease["id"] for lease in d["leases"].values()
                  if not lease["slot"] and lease["state"] == "waiting_input" and lease.get("owner")]
    parked_owners = (_owner_classes(store, parked_ids, None, identity_now=process_identity)
                     if include_dead_parked and parked_ids else {})
    for lease in d.get("leases", {}).values():
        if not lease["slot"]:
            if parked_owners.get(lease["id"]) == "gone":
                rows.append({"lease_id": lease["id"], "scope": lease["scope"], "item_id": lease["item_id"],
                             "priority": lease["priority"], "state": lease["state"],
                             "owner_state": "dead", "observed_identity": ""})
            continue
        owner = lease.get("owner")
        if owner is None:
            state, observed = "legacy_no_owner", None
        elif owner.get("identity") is None:
            # A PID without its birth identity cannot prove either liveness or
            # death: the PID may have been reused or identity observation failed.
            state, observed = "unknown", process_identity(owner["session_pid"])
        else:
            observed = process_identity(owner["session_pid"])
            state = "unknown" if observed is None else ("dead" if observed == "" else
                    "live" if observed == owner["identity"] else "dead")
        rows.append({"lease_id": lease["id"], "scope": lease["scope"], "item_id": lease["item_id"],
                     "priority": lease["priority"], "state": lease["state"],
                     "owner_state": state, "observed_identity": observed})
    body = {"version": d.get("version", 0), "leases": rows}
    body["digest"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    # Never-launched coordination runs and P0 intents. Outside the lease digest:
    # those device-wide files change on every Work write, and a lease release
    # pinned to this preview must not be refused for that.
    try:
        from .work_parallel_reconcile import preview, public
        body["reconcile"] = public(preview(store))
    except (OSError, ValueError, KeyError, TypeError):
        # Unreadable sidecars never hide the lease preview itself.
        body["reconcile"] = None
    return body


def _frame(*values):
    pieces = []
    for value in values:
        raw = str(value).encode("utf-8")
        pieces.append(len(raw).to_bytes(8, "big") + raw)
    return b"".join(pieces)


def _p0_assignment_token(key, intent, lease, run):
    """Stable 256-bit capability from a dedicated private derivation key."""
    require(type(key) is bytes and len(key) == 32, "P0 assignment key")
    root = intent["root_id"] + "@" + str(intent["root_created_at"])
    payload = _frame(
        "ciel-runtime", "p0-assignment", "1", intent["scope"], root,
        intent["item_id"], intent["intent_id"], lease["id"], run["generation"],
        "worker-report-capability")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _gate_project(store, identity, board, *, host_id=None, models_only=False, for_model=False, config=None):
    """Minimal authenticated host projection for ciel-work-gate.

    Avoids loading coordination/finalization/stranded archives and stays well
    under host_result_pages.PAGE_CHARS so gate checks never trigger paging.
    """
    view = {"projection": "gate"}
    leases = {}
    if not models_only:
        d = store.read()
        view["version"] = d["version"]
        open_states = ("reserved", "running", "waiting_input", "submitted",
                       "verifying", "reviewing", "accepted", "cleanup_pending")
        p0_doc = None
        if board is not None:
            try:
                p0_doc = p0_state(store).read()
            except Exception:
                p0_doc = None
        target_host = host_id if isinstance(host_id, str) and host_id else None
        allow = ("id", "item_id", "priority", "role", "state", "host_id", "agent_name", "dispatch_name")
        for ident, source in d["leases"].items():
            if source["scope"] != identity or source["state"] not in open_states:
                continue
            if target_host is not None and not for_model and source.get("host_id") != target_host:
                continue
            row = {key: source.get(key) for key in allow if source.get(key) is not None}
            if not for_model:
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
                                       planning_write_authorized=True)
                    except WorkParallelError:
                        pass
            leases[ident] = row
        view["leases"] = leases
        if target_host is not None and not for_model and len(leases) == 1 and next(iter(leases.values()))["state"] == "running":
            from .work_texts import FORK_EXIT_REQUIRED
            view["fork_exit_required"] = FORK_EXIT_REQUIRED
    if (models_only or for_model) and isinstance(config, dict):
        try:
            from .work_fork_models import projection as fork_model_projection
            view["fork_models"] = fork_model_projection(config)
        except Exception:
            view["fork_models"] = {"provider": "", "models": {}, "status": {}, "unavailable": True}
        if for_model and isinstance(board, dict) and board.get("workflows"):
            try:
                from .work_workflow_parallel import model_overrides
                view["fork_models"]["overrides"] = model_overrides(board, leases, config)
            except Exception:
                pass
    return view


def _sow_for_fork(config, board_store, item_id):
    """The SOW text a fork is given: sow_document, plus sow_candidates when nothing is attached."""
    try:
        from .work_sow import candidate_documents, fork_document
        settings = config if isinstance(config, dict) else {}
        board = board_store.read()
        item_id = str(item_id or "")
        attached = (_item_details(board).get(item_id, {}).get("item_sow") or {}).get("path")
        found = [] if attached else candidate_documents(settings, board, item_id)
        paths = [attached] if attached else found
        document = fork_document(settings, paths[0]) if paths else None
    except Exception:  # noqa: BLE001 - a reference for the fork never stops a dispatch
        return {}
    result = {"sow_candidates": found} if found else {}
    if document:
        result["sow_document"] = {**document, "attached": bool(attached)}
    return result


def _with_start_delay(config, assignment):
    """Name the priority's start delay in a reservation (work_fork_start_delay).

    The Work host holds the reserved slot and starts the native fork once this
    many seconds have passed (user requirement 2026-12-10).
    """
    from .work_fork_start_delay import assignment_delay
    return {**assignment, "start_delay_seconds": assignment_delay(config if isinstance(config, dict) else None,
                                                                    assignment)}


def _review_count(config, lease, p0=False):
    from .work_fork_reviews import minimum
    return minimum(config if isinstance(config, dict) else None, lease, p0=p0)


def _dispatched(config, board_store, assignment, log=None, p0=False):
    """A reservation result with its start delay, recorded on the item's board node.

    User requirement 2026-12-10: the board keeps when the fork was dispatched,
    when its start delay ends and (at bind) when it really started
    (work_fork_start_trace). The record never blocks the dispatch. ``p0`` names a
    P0 lease whose assignment carries only its stored P1 (a rework), so the fork
    is told the same review count its completion report is checked against.
    """
    result = _with_start_delay(config, assignment)
    result["fork_review_min"] = _review_count(config, assignment, p0)
    result.update(_sow_for_fork(config, board_store, result.get("item_id")))
    from .work_fork_start_trace import record_dispatch
    record_dispatch(board_store, result, log=log)
    return result


def run(name, args, board_store, identity, config, save_config, log=None):
    """``log(level, message)`` is the router log, when the caller has one."""
    store = ledger(config if isinstance(config, dict) else {})
    if name == "work_parallel_status":
        # A model tool call carries no host token. Only the authenticated mod's
        # own read, with no worker identity, gets the host lease fields.
        host_read = _authenticated_host_read(args, config)
        if host_read and args.get("projection") == "version":
            # KOBE hotfix 2026-11-18: an event's expected_version needs the
            # ledger version alone, not the whole (paged) host projection.
            return json.dumps({"version": store.read()["version"], "projection": "version"})
        if host_read and args.get("projection") == "gate":
            models_only = args.get("models_only") is True
            for_model = args.get("for_model") is True
            board = None if models_only else _board_or_none(board_store)
            return json.dumps(_gate_project(
                store, identity, board,
                host_id=args.get("host_id"),
                models_only=models_only,
                for_model=for_model,
                config=config if isinstance(config, dict) else None,
            ), ensure_ascii=False)
        caller = (args.get("_host") or {}).get("launch_nonce") if host_read else None
        if host_read:
            _adopt_lineage_p0(store, board_store, identity, log)
        board = _board_or_none(board_store)
        view = project(store, identity, board, host_view=host_read, caller_nonce=caller,
                       config=config if isinstance(config, dict) else None)
        _add_lineage_leases(view, store, board_store, identity, board, log)
        return json.dumps(view, ensure_ascii=False)
    host, ready = host_context(args, config)
    if not identity.startswith("claude:"):
        raise WorkParallelError("native adapter unsupported")
    actor = host.get("agent_id")
    version = args.get("expected_version")
    if name == "work_parallel_item_review":
        return json.dumps(_main_review(store, board_store, identity, host, args), ensure_ascii=False)
    if name == "work_parallel_configure":
        if actor is not None:
            raise WorkParallelError("workers cannot configure parallel policy")
        d, _ = store.configure(args.get("changes"), capability_ready=ready, expected_version=version)
        if save_config is not None:
            updated = dict(config)
            updated["work_parallel"] = d["policy"]
            save_config(updated)
        return json.dumps(project(store, identity, _board_or_none(board_store), host_view=_internal_host(host)),
                          ensure_ascii=False)
    if name == "work_discovery_pickup":
        if actor is not None:
            raise WorkParallelError("coordinator pickup required")
        from dataclasses import asdict
        from .work_discovery import discovery_hint
        from .work_discovery_pickup import ExternalSearchItem, ingest_external_search_results
        if not discovery_hint(config, tree.snapshot(board_store.read(), approval_ask=False)).get("enabled"):
            raise WorkParallelError("discovery disabled/paused")
        raw = args.get("results")
        if not isinstance(raw, list) or len(raw) > 100:
            raise WorkParallelError("bounded search results required")
        expected_keys = ("source", "item_id", "priority", "created_at", "title", "link", "status", "scope")
        expected_set = set(expected_keys)
        items = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise WorkParallelError(f"invalid external search result schema at results[{index}]: object required")
            missing = [k for k in expected_keys if k not in item]
            extra = sorted(k for k in item if k not in expected_set)
            if missing or extra:
                parts = []
                if missing:
                    parts.append("missing " + ", ".join(missing))
                if extra:
                    parts.append("unexpected " + ", ".join(extra))
                raise WorkParallelError(
                    f"invalid external search result schema at results[{index}]: {'; '.join(parts)} "
                    f"(required keys: {', '.join(expected_keys)})"
                )
            try:
                items.append(ExternalSearchItem(**item))
            except (TypeError, ValueError) as error:
                raise WorkParallelError(f"invalid external search result schema at results[{index}]: {error}") from error
        return json.dumps(asdict(ingest_external_search_results(board_store, source=args.get("source"),
                           scope=args.get("scope"), results=items)), ensure_ascii=False)
    if name != "work_parallel_event":
        raise WorkParallelError("dispatch requires packaged host interception")
    event = args.get("event")
    if event in ("recovery_prepare", "recovery_slot_failed", "recovery_slot_acquired",
                 "recovery_spawn_consume", "recovery_spawn_rollback",
                 "recovery_complete", "recovery_status"):
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal Work recovery host required")
        journal = recovery_state(store)
        lease_id = args.get("lease_id")
        if event == "recovery_status":
            return json.dumps(journal.status(identity), ensure_ascii=False)
        if event == "recovery_prepare":
            row = _prepare_recovery_attempt(store, identity, board_store, host, args)
            return json.dumps(_recovery_attempt_view(row, include_receipt=True), ensure_ascii=False)
        # A lost router reply can lose the in-memory private receipt. The
        # exact request is rediscoverable from the one-open-per-lease journal.
        row = journal.open_for_lease(identity, lease_id)
        if row is None:
            raise WorkParallelError("no open durable Work recovery attempt")
        request_id = args.get("recovery_request_id")
        if request_id is not None and row["request_id"] != request_id:
            raise WorkParallelError("Work recovery request changed")
        attempt_receipt = args.get("attempt_receipt")
        require(isinstance(attempt_receipt, str) and hmac.compare_digest(attempt_receipt, row["attempt_receipt"]),
                "exact private Work recovery receipt required")
        # Ownership is the conversation; a resumed process repairs its own
        # conversation's parked worker without a process-identity gate.
        require(lease_now["scope"] == identity if (lease_now := store.read()["leases"].get(lease_id)) else False,
                "worker lease does not belong to this conversation")
        if event == "recovery_slot_acquired":
            ledger_after = args.get("recovery_ledger_after_version")
            current = store.read()
            lease_now = current["leases"].get(lease_id)
            if not integer(ledger_after):
                raise WorkParallelError("recovery slot ledger version required")
            require(current["version"] >= ledger_after and lease_now is not None
                    and lease_now["scope"] == identity and lease_now["state"] == "waiting_input"
                    and lease_now["slot"] is True and lease_now["host_id"] == row["agent_id"]
                    and lease_now.get("idle_proof") == f"recovery-slot:{row['attempt_id']}:{ledger_after}",
                    "exact recovery slot acquisition must be observed; attempt retained")

            def mark():
                return journal.mark_slot_acquired(row["attempt_id"], ledger_after,
                                                  expected_version=journal.read()["version"])
            _, prepared = _retry_recovery_conflict(mark)
            return json.dumps(_recovery_attempt_view(prepared), ensure_ascii=False)
        if event == "recovery_slot_failed":
            current_lease = store.read()["leases"].get(lease_id)
            require(current_lease is not None and current_lease["scope"] == identity
                    and current_lease["host_id"] == row["agent_id"]
                    and current_lease["state"] == "waiting_input" and current_lease["slot"] is False
                    and row["state"] == "prepared", "Work recovery slot outcome changed; attempt retained")
            _, cancelled = _retry_recovery_conflict(lambda: journal.cancel_prepared(
                row["attempt_id"], expected_version=journal.read()["version"]))
            return json.dumps(_recovery_attempt_view(cancelled), ensure_ascii=False)
        if event in ("recovery_spawn_consume", "recovery_spawn_rollback"):
            # Spawn consumption first asks whether this exact recovery row is
            # still eligible. Missing/abnormal rows stay denied, and a failed
            # queue write can roll back only the same one-shot attempt.
            expected_after = args.get("recovery_ledger_after_version")
            require((row["state"] == "slot_acquired" if event == "recovery_spawn_consume"
                     else row["state"] in ("slot_acquired", "sending"))
                    and expected_after == row["ledger_after_version"]
                    and row["attempt_receipt"] == attempt_receipt
                    and row["request_id"] == request_id,
                    "exact durable Work recovery authorization required")
            facts = {"lease_id": lease_id, "generation": args.get("generation"),
                     "detail_digest": args.get("detail_digest"), "evidence": args.get("evidence")}
            supplied_answer = args.get("message_text") or args.get("evidence")
            if supplied_answer is not None:
                supplied_digest = hashlib.sha256(supplied_answer.encode("utf-8")).hexdigest()
                require(supplied_digest == row["answer_digest"],
                        "durable Work recovery answer changed")
            require(row["generation"] == facts["generation"]
                    and row["question_digest"] == facts["detail_digest"]
                    and row["agent_id"] == (args.get("agent_id") or args.get("host_id"))
                    and row["native_name"] == args.get("native_name"),
                    "durable Work recovery authorization does not match this spawn")
            current = store.read()
            current_lease = current["leases"].get(lease_id)
            board_now = _board_or_none(board_store)
            run_now = coordination(store).read()["runs"].get(lease_id)
            require(board_now is not None and current_lease is not None
                    and parked_wait_cleared(board_now, current_lease["item_id"])
                    and run_now is not None and run_now["generation"] == row["generation"]
                    and run_now["exit"] == {"kind": "question", "digest": row["question_digest"]}
                    and current["policy"]["enabled"] and not current["policy"]["paused"],
                    "Work recovery approval, wait or question changed before spawn")
            require(current_lease is not None and current_lease["scope"] == identity
                    and current_lease["state"] in ("running", "waiting_input")
                    and current_lease["host_id"] == row["agent_id"]
                    and current_lease["item_id"] == row["item_id"]
                    and (current_lease.get("agent_name") or current_lease.get("dispatch_name")) == row["native_name"]
                    and current_lease["slot"] is True
                    and current_lease.get("idle_proof") == f"recovery-slot:{row['attempt_id']}:{expected_after}",
                    "durable Work recovery lease changed before spawn")
            if event == "recovery_spawn_consume":
                _, claimed = _retry_recovery_conflict(lambda: journal.consume(
                    row["attempt_id"], expected_version=journal.read()["version"]))
                return json.dumps({"authorized": True,
                                   "phase": "after_durable_claim_before_native_queue",
                                   **_recovery_attempt_view(claimed)}, ensure_ascii=False)
            operation_digest = hashlib.sha256((row["attempt_id"] + "\0recovery-spawn-rolled-back").encode()).hexdigest()
            rollback_receipt = hashlib.sha256(("recovery-spawn-rolled-back\0" + attempt_receipt).encode()).hexdigest()
            # A failed queue launch must not mark the native resume delivered:
            # release the exact reacquired slot first, then finalize the journal.
            current = store.read()
            current_lease = current["leases"].get(lease_id)
            if (current_lease is not None and current_lease["state"] == "waiting_input"
                    and current_lease["slot"] is True and current_lease["host_id"] == row["agent_id"]
                    and (current_lease.get("agent_name") or current_lease.get("dispatch_name")) == row["native_name"]):
                d, _ = store.wait(lease_id, proof="Durable recovery spawn queue failed; same lease released",
                                  expected_version=current["version"])
            else:
                raise WorkParallelError("recovery already advanced; retain uncertain attempt and slot")

            def roll():
                return journal.complete(
                    row["attempt_id"], outcome="failed",
                    ledger_after_version=row["ledger_after_version"],
                    rollback_receipt_digest=rollback_receipt,
                    operation_digest=operation_digest,
                    expected_version=journal.read()["version"],
                    attempt_receipt=attempt_receipt)
            _, ended = _retry_recovery_conflict(roll)
            return json.dumps(_recovery_attempt_view(ended), ensure_ascii=False)
        return json.dumps(_complete_recovery_attempt(journal, row, args, attempt_receipt), ensure_ascii=False)
    if isinstance(event, str) and event.startswith("wait_boost_"):
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal wait host required")
        from .work_wait_product_adapter import dispatch_wait_event
        return json.dumps(
            dispatch_wait_event(store, board_store, identity, host, args),
            ensure_ascii=False,
        )
    if event == "p0_launch_assignment":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 launch host required")
        intent_id, lease_id = args.get("intent_id"), args.get("lease_id")
        side = p0_state(store)
        intent = side.read()["intents"].get(intent_id)
        lease = store.read()["leases"].get(lease_id)
        require(intent is not None and lease is not None and intent["lease_id"] == lease_id
                and intent["state"] == "reserved" and lease["scope"] == identity
                and lease["state"] == "reserved" and lease["host_id"] is None
                and intent["dispatch_name"] == args.get("dispatch_name")
                and lease.get("dispatch_name") == intent["dispatch_name"],
                "unknown P0 assignment")
        run_row = coordination(store).read()["runs"].get(lease_id)
        require(run_row is not None and run_row["state"] == "reserved", "P0 coordination missing")
        from .work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable
        try:
            key = P0AssignmentKeyStore.beside_ledger(store.path).read()
        except P0AssignmentKeyUnavailable as error:
            raise WorkParallelError(
                "P0 assignment key recovery required; spawn blocked (" + error.reason + ")") from error
        token = _p0_assignment_token(key, intent, lease, run_row)
        token_hash = hash_worker_token(token)
        for attempt in range(3):
            current = store.read()
            if current["leases"][lease_id].get("report_hash") == token_hash:
                break
            try:
                store.set_p0_reserved_capability(
                    lease_id, token_hash, intent["dispatch_name"], p0_intent=intent,
                    expected_version=current["version"])
                break
            except WorkParallelConflict:
                if attempt == 2:
                    raise
        # What the fork is to do (Andy 2026-11-19: the P0 packet carried no
        # title, note or path, so every P0 fork stopped at once asking for its
        # scope and its leaf stayed fenced by that waiting lease).
        try:
            item = _item_details(board_store.read()).get(lease["item_id"], {})
        except Exception:  # noqa: BLE001 - an unreadable board leaves the packet without the text
            item = {}
        from .work_sow_revision import reference_projection
        return json.dumps({"intent_id": intent_id, "lease_id": lease_id,
                           "dispatch_name": intent["dispatch_name"], "item_id": lease["item_id"],
                           "priority": "P1", "effective_priority": "P0", "role": lease["role"],
                           "generation": run_row["generation"], "plan_version": lease["plan_version"],
                           "workspace": lease.get("workspace"), "worker_token": token,
                           "item_title": _clip(item.get("item_title"), 300), "item_ref": _clip(item.get("item_ref"), 100),
                           "item_note": _clip(item.get("item_note"), 8000), "goal_title": _clip(item.get("goal_title"), 300),
                           "item_path": [_clip(t, 120) for t in (item.get("item_path") or [])[:8]],
                           **reference_projection(item.get("item_sow")),
                           **_sow_for_fork(config, board_store, lease["item_id"]),
                           "fork_review_min": _review_count(config, {**lease, "effective_priority": "P0"}),
                           "dispatch_without_approval": True}, ensure_ascii=False)
    if event == "p0_launch_spawning":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 launch host required")
        # Spawn is key-dependent even after assignment issuance: recovery status
        # and the actual state transition must share the same readiness fence.
        _p0_key_ready(store, "spawn")
        side = p0_state(store)
        with _p0_launch_lock(store):
            state = side.read()
            intent = state["intents"].get(args.get("intent_id"))
            lease_id = args.get("lease_id")
            lease = store.read()["leases"].get(lease_id)
            require(intent is not None and lease is not None and intent["lease_id"] == lease_id
                    and intent["scope"] == lease["scope"] == identity
                    and intent["item_id"] == lease["item_id"]
                    and intent["dispatch_name"] == args.get("dispatch_name") == lease.get("dispatch_name")
                    and lease["state"] == "reserved" and lease["host_id"] is None and lease["slot"],
                    "P0 launch identity")
            state, intent = side.transition_intent(
                intent["intent_id"], "spawning", expected_version=state["version"])
        return json.dumps({"intent_id": intent["intent_id"], "lease_id": intent["lease_id"],
                           "dispatch_name": intent["dispatch_name"], "state": intent["state"]},
                          ensure_ascii=False)
    if event in ("p0_launch_denied", "p0_launch_absent"):
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 launch host required")
        intent_id, lease_id, name = (args.get("intent_id"), args.get("lease_id"),
                                     args.get("dispatch_name"))
        side = p0_state(store)
        side_doc = side.read()
        intent = side_doc["intents"].get(intent_id)
        lease = store.read()["leases"].get(lease_id)
        if intent is not None and intent["state"] == "cancelled" and lease is None:
            return json.dumps({"state": "cancelled", "released": True}, ensure_ascii=False)
        require(intent is not None and lease is not None and intent["lease_id"] == lease_id
                and intent["dispatch_name"] == name and lease.get("dispatch_name") == name
                and intent["state"] == "spawning" and lease["state"] == "reserved"
                and lease["host_id"] is None and lease["scope"] == identity,
                "P0 launch cancellation identity")
        if event == "p0_launch_denied":
            require(text(host.get("proof"), 500), "P0 launch deny proof")
            _p0_note_refusal(store, board_store.read(), identity, lease["item_id"], "spawn_denied", host["proof"])
        else:
            require(host.get("absent_dispatch_name") == name
                    and host.get("absent_from_complete_list") is True,
                    "complete P0 absence proof required")
            owner = lease.get("owner")
            require(type(owner) is dict and type(owner.get("session_pid")) is int,
                    "P0 launch owner unavailable")
            observed = process_identity(owner["session_pid"])
            same_host = (host.get("session_pid") == owner["session_pid"]
                         and (host.get("session_process_identity") is None
                              or host.get("session_process_identity") == owner.get("identity")))
            require(not same_host, "same-process P0 launch absence is not terminal proof")
            require(observed != owner.get("identity"),
                    "another live Work host owns this P0 launch")
        current = store.read()
        store.release_unbound(lease_id, proof="P0 native launch absent",
                              expected_version=current["version"])
        coord = coordination(store)
        if lease_id in coord.read()["runs"]:
            coord.cancel_reserved(lease_id, outcome="P0 native launch absent",
                                  expected_version=coord.read()["version"])
        side.transition_intent(intent_id, "cancelled", expected_version=side_doc["version"])
        return json.dumps({"state": "cancelled", "released": True}, ensure_ascii=False)
    if event == "p0_launch_status":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 launch host required")
        side = p0_state(store)
        side_document = side.read()
        open_rows = [intent for intent in side_document["intents"].values()
                     if intent["scope"] == identity
                     and intent["state"] in ("intent", "reserved", "spawning", "bound")]
        from .work_p0_assignment_key import P0AssignmentKeyStore, P0AssignmentKeyUnavailable
        dependent = _p0_key_required(side_document)
        key_status, key_reason = "not_required", None
        if dependent:
            key_store = P0AssignmentKeyStore.beside_ledger(store.path)
            try:
                key_store.read()  # read-only: status never creates or rotates the key
                key_status = "ready"
            except P0AssignmentKeyUnavailable as error:
                key_status = "recovery_required"
                key_reason = error.reason
        intents = [{key: intent[key] for key in (
            "intent_id", "continuation", "state", "lease_id", "dispatch_name", "item_id",
            "predecessor_lease_id")} for intent in open_rows]
        return json.dumps({"intents": intents,
                           "assignment_key": key_status,
                           "assignment_key_reason": key_reason,
                           "scheduling_blocked": key_status == "recovery_required",
                           "spawn_allowed": key_status != "recovery_required"}, ensure_ascii=False)
    if event == "review_close_resolved":
        # Host pump: end reviews whose Work item main already completed or
        # removed on the board (user decision 2026-11-15).
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal review host required")
        return json.dumps({"closed": close_resolved_reviews(store, board_store, identity)}, ensure_ascii=False)
    if event == "review_roll_forward":
        # Host pump retries a durable decision (awaiting_capacity or a blocked
        # stage) from the journal alone. Main never needs to resend its body.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal review host required")
        if _active_stranded(store, identity, args.get("lease_id")) is not None:
            return json.dumps(_stranded_roll_forward(
                store, board_store, identity, host, args.get("lease_id")), ensure_ascii=False)
        return json.dumps(_roll_forward(store, board_store, identity, host, args.get("lease_id")),
                          ensure_ascii=False)
    if event == "review_wake":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal review host required")
        reviews = (stranded(store) if _active_stranded(store, identity, args.get("lease_id")) is not None
                   else finalization(store))
        operation = args.get("operation")
        if operation == "prepare":
            state, wake = _finalization_write(reviews, lambda version: reviews.wake_prepare(
                args.get("lease_id"), expected_version=version))
        elif operation == "record":
            state, wake = _finalization_write(reviews, lambda version: reviews.wake_record(
                args.get("lease_id"), args.get("attempt_id"), args.get("state"),
                expected_version=version))
        else:
            raise WorkParallelError("review wake operation must be prepare or record")
        return json.dumps({"lease_id": args.get("lease_id"), **wake,
                           "finalization_version": state["version"]}, ensure_ascii=False)
    if event == "parked_notice_claim":
        # Host-only: main is told once that a cleared parked worker needs its resume.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal parked notice host required")
        return json.dumps({"claimed": _parked_notice_claim(store, args.get("lease_id"),
                                                           release=args.get("release") is True)})
    if event == "p0_outcome_claim":
        # Host-only: the one notice to main per outcome of one P0 activation.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 outcome host required")
        from .work_parallel_p0_outcomes import P0Outcomes
        require(text(args.get("root_id"), 200) and text(args.get("outcome"), 80), "P0 outcome")
        found = _p0_outcome_key(store, board_store.read(), identity, args["root_id"])
        if found is None:
            return json.dumps({"claimed": False, "reason": "not_effective_p0"})
        claimed = P0Outcomes(store.path).claim(found[0], args["outcome"], release=args.get("release") is True)
        return json.dumps({"claimed": claimed})
    if event == "failure_record":
        # Host-only durable failure log: fixed codes, short ids and times only.
        # The model's forwarded events never carry _host.internal.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal failure host required")
        from .work_parallel_failures import WorkParallelFailureLog
        return json.dumps(WorkParallelFailureLog.beside(store.path).record(
            identity, args.get("code"), lease_id=args.get("lease_id"), dedup_key=args.get("dedup_key")),
            ensure_ascii=False)
    if event == "gate_presence":
        # G5: the mod's live probe result, reported on process start and on a
        # change of (state, version). Display only: it never authorizes or
        # refuses a reservation.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal gate presence host required")
        from .work_parallel_gate_presence import WorkParallelGatePresence
        return json.dumps(WorkParallelGatePresence.beside(store.path).record(
            identity, args.get("state"), gate_version=args.get("gate_version"), probe_ref=args.get("probe_ref")),
            ensure_ascii=False)
    if event == "host_attach":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal Work host attach required")
        result = attachments(store).attach(identity, host.get("launcher_pid"), host.get("launch_nonce"))
        # Make this caller available to this response's host projection without
        # changing the persisted ledger. A fresh status call sends launch_nonce.
        return json.dumps({**result, "session_attachments": attachments(store).summary(identity)}, ensure_ascii=False)
    if event in ("rework_launch_status", "rework_launch_manual_request", "rework_fork_attribution",
                 "fork_identity"):
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal launch host required")
        if event == "rework_fork_attribution":
            return json.dumps(_fork_attribution(store, identity, args.get("names")), ensure_ascii=False)
        if event == "fork_identity":
            return json.dumps(_fork_identity(store, identity, args.get("ids"), args.get("names")),
                              ensure_ascii=False)
        if event == "rework_launch_status":
            status = finalization(store).launch_status(identity, host.get("launch_nonce"))
            recovery = stranded(store).launch_status(identity, host.get("launch_nonce"))
            merged = sorted(status["launches"] + recovery["launches"],
                            key=lambda value: (value["updated_at"], value["lease_id"]))
            return json.dumps({**status, "launches": merged[:64],
                               "truncated": status["truncated"] or recovery["truncated"] or len(merged) > 64,
                               "stranded_version": recovery["stranded_version"]}, ensure_ascii=False)
        # The launch reference pins the exact attempt the person saw; the
        # version here is only this handler's own read.
        journal = (stranded(store) if _active_stranded(store, identity, args.get("lease_id")) is not None
                   else finalization(store))
        return json.dumps(_finalization_write(
            journal, lambda version: request_rework_launch_manual(
                store, identity, args.get("lease_id"), args.get("launch_ref"),
                confirmed=host.get("user_confirmed") is True, expected_version=version,
                journal=journal)),
            ensure_ascii=False)
    if event in ("rework_launch_intent", "rework_launch_denied", "rework_spawn_observed",
                 "rework_launch_absent", "rework_launch_manual_resolve", "rework_launch_present"):
        # The mod forwards a main-model work_parallel_event with only
        # _host.agent_id=null, which is also actor None. Launch facts change
        # whether a fresh worker capability may be minted, so they are accepted
        # only from the mod's own internal calls, which carry _host.internal.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal launch host required")
        reviews = _launch_journal(store, args.get("lease_id"))
        replacement = store.read()["leases"].get(args.get("lease_id"))
        if replacement is None or replacement["scope"] != identity:
            raise WorkParallelError("unknown rework replacement")
        lease_id = args.get("lease_id")
        if event in ("rework_launch_absent", "rework_launch_manual_resolve"):
            asserted = host.get("absent_dispatch_name")
            if asserted is None or asserted != args.get("dispatch_name"):
                raise WorkParallelError("host must assert this exact launch name absent from its agent list")
            journal_state = reviews.read()
            owner_nonce = next((row["launch"]["host_nonce"] for row in
                                journal_state.get("reviews", journal_state.get("rows", {})).values()
                                if row.get("replacement_lease_id") == lease_id), None)
            from .work_parallel_attachments import OTHER_LIVE, UNKNOWN
            owner_class = attachments(store).owner_class(owner_nonce, host.get("launch_nonce"))
            if owner_class == OTHER_LIVE:
                _record_owner_wait(store, identity, lease_id, "owner_live", owner_nonce)
                raise WorkParallelError("Another live Work host owns this launch attempt; waiting for that host.")
            if event == "rework_launch_absent":
                if owner_class == UNKNOWN:
                    _record_owner_wait(store, identity, lease_id, "owner_unknown", owner_nonce)
                    raise WorkParallelError(_owner_unknown_text())
                def write(version):
                    return reviews.launch_absent(lease_id, asserted, host.get("launch_nonce"),
                                                 absent_agent_id=host.get("absent_agent_id"),
                                                 expected_version=version)
            else:
                # Lead ruling: a person-confirmed manual resolution is allowed
                # for unknown owners; only a different live host refuses it.
                def write(version):
                    return reviews.launch_manual(lease_id, asserted, host.get("launch_nonce"),
                                                 absent_agent_id=host.get("absent_agent_id"),
                                                 launch_ref=args.get("launch_ref"),
                                                 expected_version=version)
        elif event == "rework_launch_present":
            asserted = host.get("present_dispatch_name")
            if asserted is None or asserted != args.get("dispatch_name"):
                raise WorkParallelError("host must assert this exact launch name present in its agent list")
            if host.get("present_agent_id") is None:
                raise WorkParallelError("present launch agent required")

            def write(version):
                return reviews.launch_present(lease_id, asserted, host.get("present_agent_id"),
                                              launch_ref=args.get("launch_ref"), expected_version=version)
        elif event == "rework_launch_intent":
            def write(version):
                return reviews.launch_intent(lease_id, args.get("dispatch_name"), args.get("generation"),
                                             host_nonce=host.get("launch_nonce"), expected_version=version)
        elif event == "rework_launch_denied":
            def write(version):
                return reviews.launch_denied(lease_id, args.get("dispatch_name"),
                                             host.get("proof") or args.get("proof"),
                                             expected_version=version)
        else:
            def write(version):
                return reviews.spawn_observed(lease_id, args.get("dispatch_name"), args.get("agent_id"),
                                              expected_version=version)
        # Each of these reads the finalization version and writes with it. An
        # unrelated write in between is not a refusal of this launch fact.
        state, launch = _finalization_write(reviews, write)
        if event == "rework_launch_intent":
            # The exact name is durable on the reserved lease before any spawn.
            ledger_now = store.read()
            if ledger_now["leases"][lease_id].get("dispatch_name") != launch["dispatch_name"]:
                store.name_reserved_resume(lease_id, launch["dispatch_name"],
                                           expected_version=ledger_now["version"])
        return json.dumps({"lease_id": lease_id, **_launch_view(launch),
                           "finalization_version": state["version"]}, ensure_ascii=False)
    if event == "rework_dispatch":
        # Host consumes a previously committed rework intent. Main never sees
        # this response: register.js intercepts it and injects the capability
        # only into the native resume assignment.
        if actor is not None or host.get("fork") is not True or not ready:
            raise WorkParallelError("verified coordinator fork capability required")
        replacement_id = args.get("lease_id")
        current = store.read()
        replacement = current["leases"].get(replacement_id)
        require(replacement is not None and replacement["scope"] == identity
                and replacement["role"] == "resume" and replacement["state"] == "reserved"
                and replacement["host_id"] is None, "unknown rework dispatch intent")
        review_state = finalization(store).read()
        source = next((row for row in review_state["reviews"].values()
                       if row.get("replacement_lease_id") == replacement_id
                       and row["state"] == "rework_ready"), None)
        if source is None:
            source = next((row for row in stranded(store).read()["rows"].values()
                           if row["replacement_lease_id"] == replacement_id
                           and row["state"] == "recovered"), None)
        require(source is not None, "rework finalization is not dispatch-ready")
        require(source["launch"]["state"] in ("none", "spawn_denied"),
                "rework launch intent outcome is unresolved; reconcile its dispatch name first")
        from .work_parallel import _p0_active_lease_ids
        token = secrets.token_hex(32)
        d, _ = store.rotate_reserved_capability(replacement_id, hash_worker_token(token),
                                                expected_version=version)
        return json.dumps(_dispatched(config, board_store, {
            "lease_id": replacement_id, "worker_token": token,
            **({"review_min": replacement["review_min"]} if "review_min" in replacement else {}),
            "plan_version": replacement["plan_version"], "item_id": replacement["item_id"],
            "priority": replacement["priority"], "role": "resume",
            "generation": source["replacement_generation"],
            "workspace": replacement.get("workspace")}, log,
            p0=replacement_id in _p0_active_lease_ids(store.path)), ensure_ascii=False)
    if event in ("reserve", "reserve_next", "p0_reserve", "p0_reserve_next"):
        if actor is not None or host.get("fork") is not True or not ready:
            raise WorkParallelError("verified coordinator fork capability required")
        p0_only = event.startswith("p0_")
        explicit = event in ("reserve", "p0_reserve")
        if "review_min" in args:
            from .work_fork_reviews import valid
            require(explicit and args.get("item_id") and valid(args["review_min"]),
                    "review_min requires an exact item_id and an integer from 0 to 10")
        p0_board = board_store.read()
        p0_next = (args.get("item_id") if explicit else
                   next((row["item_id"] for row in _p0_next_rows(store, p0_board, identity,
                                                                 include_refused=p0_only)), None))
        try:
            assignment = _reserve_assignment(
                store, board_store, identity, host, version,
                item_id=args.get("item_id") if explicit else None,
                role=args.get("role", "worker"), p0_only=p0_only, log=log, review_min=args.get("review_min"),
            )
        except WorkParallelError as error:
            message = str(error)
            if p0_next is not None and not re.search(r"no eligible candidate|lease bound|state changed", message):
                from .work_parallel_p0_outcomes import refusal_code
                _p0_note_refusal(store, p0_board, identity, p0_next, refusal_code(message), message)
            raise
        lease = store.read()["leases"].get(assignment["lease_id"])
        if lease is None:
            raise WorkParallelError("reserved lease is no longer open; retry dispatch")
        intent = p0_state(store).approval_intent(
            lease["id"], scope=identity, item_id=lease["item_id"])
        if p0_only:
            require(intent is not None, "P0 assignment intent missing")
        if intent is not None:
            _p0_clear_refusal(store, p0_board, identity, lease["item_id"])
            # An ordinary reserve that picked an effective-P0 root returns the
            # same P0 launch shape, so the host launches it under the exact
            # deterministic dispatch name with its P0 assignment capability.
            return json.dumps(_dispatched(config, board_store, {
                "dispatch": "ready", "intent_id": intent["intent_id"],
                **({"review_min": lease["review_min"]} if "review_min" in lease else {}),
                "continuation": "initial", "intent_state": intent["state"],
                "dispatch_name": intent["dispatch_name"],
                "effective_priority": "P0", "dispatch_without_approval": True,
                **{key: assignment.get(key) for key in (
                    "lease_id", "item_id", "priority", "role", "generation",
                    "plan_version", "workspace")}}, log), ensure_ascii=False)
        return json.dumps(_dispatched(config, board_store, assignment, log), ensure_ascii=False)
    if event == "restart_submitted_terminal":
        # Host-only. After a process restart, a submitted lease whose worker
        # already committed its completion receipt, and whose exact bound fork
        # the new process cannot list, is observed terminal: forks live in the
        # process that spawned them. No slot is released (submission did that).
        # The idle workspace fact the review projection requires is recorded
        # and the review is published, so the result is never left unreviewable.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal restart host required")
        return json.dumps(_restart_submitted_terminal(
            store, identity, args.get("lease_id"), args.get("generation"), args.get("receipt_digest"),
            host.get("absent_agent_id"), host.get("absent_from_complete_list"),
            caller_nonce=host.get("launch_nonce")), ensure_ascii=False)
    if event == "native_observation":
        # Host-only: the mod reports what $.agent.list() showed, outside any
        # model turn. Rows are checked against this conversation's own bound
        # leases, so neither main nor a side actor can be recorded as a fork.
        if actor is not None:
            raise WorkParallelError("coordinator host observation required")
        leases = {k: v for k, v in store.read()["leases"].items() if v["scope"] == identity}
        evidence = native_evidence(store)
        expected = args.get("expected_evidence_version")
        if type(expected) is not int:
            raise WorkParallelError("expected_evidence_version required")
        observed_rows = args.get("rows") or []
        if type(observed_rows) is not list:
            raise WorkParallelError("native rows")
        # Each row is judged alone. A row that does not name this
        # conversation's bound fork is never recorded, but it no longer
        # discards the healthy rows observed with it. A batch with no valid
        # row at all is still refused and writes nothing.
        valid, skipped = _partition_native_rows(observed_rows, leases)
        if "generation" in args or "receipt_digest" in args:
            generation, receipt = args.get("generation"), args.get("receipt_digest")
            require(host.get("internal") is True and args.get("complete") is False
                    and len(valid) == 1 and not skipped and integer(generation, 1) and digest(receipt),
                    "exact host recovery observation required")
            row = valid[0]
            lease = leases[row["lease_id"]]
            run = coordination(store).read().get("runs", {}).get(lease["id"])
            require(lease["state"] == "submitted" and lease["slot"] is False
                    and row["status"] in NATIVE_IDLE_STATUSES and run is not None
                    and run["generation"] == generation and run["agent_id"] == row["agent_id"]
                    and run["exit"] == {"kind": "completion", "digest": receipt},
                    "exact durable completion receipt required for review recovery")
            require(_restart_owner_class(store, lease["id"], host.get("launch_nonce"))
                    in ("own", "earlier_child", "gone"), "current Work host ownership required")
        if skipped and not valid:
            raise WorkParallelError("native observation names no bound fork of this conversation: "
                                    + skipped[0]["reason"])
        # A skipped row hides its lease from this list, so it is not complete.
        complete = args.get("complete") is True and not skipped
        if complete:
            from .work_parallel import ACTIVE_STATES
            bound = [key for key, lease in leases.items() if lease["state"] in ACTIVE_STATES and lease.get("host_id")]
            if any(value in ("other_live", "unknown")
                   for value in _owner_classes(store, bound, host.get("launch_nonce")).values()):
                # This list cannot prove another live/unknown process's forks
                # absent. Healthy rows are still recorded, but completeness is
                # downgraded and no other process's record gets missing_since.
                complete = False
        state, changed = evidence.observe(identity, leases, valid, complete=complete,
                                          expected_version=expected)
        observed_terminal, published = [], []
        for row in valid:
            outcome = _observe_coordination_row(store, identity, leases[row["lease_id"]], row)
            if outcome == "observed_terminal":
                observed_terminal.append(row["lease_id"])
                continue
            if outcome:
                skipped.append({"lease_id": row["lease_id"], "reason": outcome})
            # A refused native update (KOBE n878: "idle" after a recorded
            # "failed" is immutable) does not void the listed idle row: the
            # publication checks the lease, run, agent and receipt itself.
            outcome = _publish_native_idle_review(store, identity, row)
            if outcome == "published":
                published.append(row["lease_id"])
            elif outcome:
                skipped.append({"lease_id": row["lease_id"], "reason": outcome})
        for row in valid:
            try:
                _settle_observed_question_slot(store, identity, leases[row["lease_id"]], row, host)
            except (WorkParallelError, OSError) as error:
                skipped.append({"lease_id": row["lease_id"], "reason": str(error)[:200]})
        _settle_split_handoffs(store, identity)
        _, split_published = _settle_split_completions(store, identity)
        published.extend(split_published)
        if complete:
            observed_names = {row.get("agent_name") for row in valid if row.get("agent_name")}
            _release_stale_unbound_reservations(store, identity, host=host, observed_names=observed_names)
        return json.dumps({"evidence_version": state["version"], "changed": changed,
                           "skipped": skipped[:MAX_NATIVE_SKIPPED],
                           "observed_terminal": observed_terminal[:MAX_NATIVE_SKIPPED],
                           "reviews_published": published[:MAX_NATIVE_SKIPPED]}, ensure_ascii=False)
    if event == "host_salvage":
        if actor is not None:
            raise WorkParallelError("coordinator host salvage required")
        d = store.read()
        lease = d["leases"].get(args.get("lease_id"))
        # A lease reserved with no workspace (the session folder is not a git
        # repository) has nothing to observe: its salvage receipt records
        # workspace None. Refusing it kept the slot of a fork that ended without
        # a report forever (KOBE 2026-11-20 n964).
        if not lease or lease["scope"] != identity or (lease.get("workspace") is not None
                                                       and not lease["workspace"]):
            raise WorkParallelError("unknown salvage workspace")
        # Only a running lease may be salvaged (or an already-unreported lease
        # replaying its idempotent host_salvage receipt). Allowing host_salvage
        # on a parked waiting_input lease poisoned run.exit while unreported
        # failed, so resuming the worker later triggered an immediate kill and
        # leaked the slot (Andy 2026-11-26 n2728).
        if lease["state"] not in ("running", "unreported"):
            raise WorkParallelError("worker is not running")
        from .work_parallel_workspace import salvage_observe
        coord = coordination(store)
        _repair_lost_coordination_bind(store, lease)
        run_row = coord.read().get("runs", {}).get(lease["id"])
        if run_row is None:
            raise WorkParallelError("missing salvage coordination record")
        # Native terminal status is positive exit evidence; the lease may still
        # hold its slot until this salvage receipt is committed.
        prior_exit = run_row.get("exit") or {}
        if prior_exit.get("kind") == "host_salvage":
            # Idempotent: a repeated boundary returns the same durable receipt.
            detail = coord.detail(prior_exit["digest"])
            return json.dumps({"lease_id": lease["id"], "receipt_digest": prior_exit["digest"],
                               "salvaged": True,
                               **({"workspace_unavailable": True}
                                  if detail["workspace"] is not None
                                  and str(detail["workspace"]["diff_stat"]).startswith("workspace unavailable: ")
                                  else {})}, ensure_ascii=False)
        if lease["state"] != "running":
            raise WorkParallelError("worker is not running")
        if lease.get("workspace") is None:
            # Receipts are keyed by the body digest. Without a workspace nothing
            # else in the body names the lease, so a later lease of the same item
            # salvaged for the same reason got the earlier lease's digest and was
            # refused on every retry, keeping its slot (Test1 2026-12-19 n427).
            detail = {"done": [], "remaining": list(run_row.get("assigned_todos") or [lease["item_id"]]),
                      "blockers": [str(args.get("reason") or "native fork ended without report")[:2000]],
                      "workspace": None,
                      "next_step": ("Resume the recorded assignment of lease " + lease["id"][:200]
                                    + "; the fork ran without a workspace.")}
            cstate = coord.read()
            _, receipt = coord.persist_receipt(lease["id"], "host_salvage", detail,
                                               expected_version=cstate["version"])
            return json.dumps({"lease_id": lease["id"], "receipt_digest": receipt, "salvaged": True},
                              ensure_ascii=False)
        from .work_parallel_workspace import WorkspaceError
        unavailable = None
        try:
            observed = salvage_observe(lease["workspace"]["repo"], lease["id"],
                                       generation=str(run_row["generation"]), terminal=True,
                                       slot=False, config_dir=None)
        except WorkspaceError as error:
            # A broken worktree must not hold the slot forever (the mod retries
            # salvage at every boundary). Record what is known: the recorded
            # binding, explicitly marked unavailable. No observed fact is invented.
            unavailable = _workspace_unavailable_reason(lease)
            if unavailable is None:
                raise
            binding = lease["workspace"]
            observed = {"path": binding["path"], "branch": binding["branch"], "head": binding["head"],
                        "dirty": False, "changed_files": [],
                        "diff_stat": "workspace unavailable: " + unavailable[:300]}
            del error
        workspace = {"path": observed["path"], "branch": observed["branch"],
                     "head": observed["head"], "dirty": observed["dirty"],
                     "changed_files": observed["changed_files"], "diff_stat": observed["diff_stat"] or "no tracked diff"}
        detail = {"done": [], "remaining": list(run_row.get("assigned_todos") or [lease["item_id"]]),
                  "blockers": [str(args.get("reason") or "native fork ended without report")[:2000]],
                  "workspace": workspace,
                  "next_step": (("Recover lease " + lease["id"][:200]
                                 + " in a fresh workspace; the retained workspace is unavailable.")
                                if unavailable else
                                ("Resume the recorded assignment of lease " + lease["id"][:200]
                                 + " from this verified workspace."))}
        cstate = coord.read()
        _, receipt = coord.persist_receipt(lease["id"], "host_salvage", detail,
                                           expected_version=cstate["version"])
        return json.dumps({"lease_id": lease["id"], "receipt_digest": receipt, "salvaged": True,
                           **({"workspace_unavailable": True} if unavailable else {})}, ensure_ascii=False)
    if event == "worktree_refs_update":
        from .work_ledger_runtime import worktree_refs

        require(actor is None and _internal_host(host), "main session worktree references required")
        require(integer(args.get("expected_version")), "expected worktree references version required")
        return json.dumps(worktree_refs(store, identity, args.get("lease_id"),
                                        expected_version=args["expected_version"],
                                        add=args.get("add_refs", []), remove=args.get("remove_refs", [])),
                          ensure_ascii=False)
    if event == "prepare_parked_workspace":
        require(_internal_host(host), "main session workspace recovery required")
        from .work_lease_takeover import prepare_parked_workspace
        return json.dumps(prepare_parked_workspace(store, coordination(store), identity,
                                                    args.get("lease_id"), args.get("expected_version")), ensure_ascii=False)
    if event == "recovery_reconcile":
        require(actor is None and _internal_host(host), "main session recovery reconciliation required")
        lease_id = args.get("lease_id")
        require(text(lease_id, 200), "exact lease_id required")
        return json.dumps(_reconcile_recovery_outcome(store, identity, lease_id), ensure_ascii=False)
    if event == "fork_diagnose":
        require(actor is None and _internal_host(host), "main session fork diagnosis required")
        lease_id = args.get("lease_id")
        require(text(lease_id, 200), "exact lease_id required")
        document = store.read()
        lease = document["leases"].get(lease_id)
        require(lease is not None and lease["scope"] == identity, "unknown fork in this conversation")
        from .work_fork_api_retry import inspect_running_forks

        run = coordination(store).read()["runs"].get(lease_id, {})
        error = inspect_running_forks({lease_id: lease}, identity, include_ended=True).get(lease_id)
        from .work_lease_takeover import parked_workspace_recovery, recorded_workspace, recovery_action
        recovery = recovery_action(document, lease, run)
        if lease["state"] == "waiting_input" and (run.get("exit") or {}).get("kind") == "question":
            board = board_store.read()
            wait = _parked_chain_wait(board, lease["item_id"])
            recovery = {"state": "waiting" if wait else "available", "event": "recover_parked_worker",
                        "lease_id": lease_id, "generation": run["generation"], "detail_digest": run["exit"]["digest"],
                        "board_version": board["version"], "recorded_wait": wait}
            open_attempt = recovery_state(store).open_for_lease(identity, lease_id)
            if open_attempt is not None:
                # A recovery whose native send outcome is uncertain must not be
                # retried blindly. Main can take over the exact lease/worktree.
                recovery = {"state": "open_attempt", "attempt_state": open_attempt["state"],
                            "attempt_id": open_attempt["attempt_id"],
                            "reconcile": {"tool": "work_parallel_event", "event": "recovery_reconcile",
                                          "lease_id": lease_id},
                            "alternative": {"tool": "work_parallel_event", "event": "main_takeover",
                                            "lease_id": lease_id, "expected_version": document["version"],
                                            "reason": "<why main takes over after uncertain recovery>"}}
            workspace_recovery = parked_workspace_recovery(document, lease, run)
            if workspace_recovery is not None:
                recovery["workspace_recovery"] = workspace_recovery
            if wait and wait["node"] == lease["item_id"]:
                node = next(n for n in board["nodes"] if n["id"] == lease["item_id"])
                if node.get("waiting_on") and node["status"] != "blocked":
                    recovery["clear_verified_wait"] = {
                        "tool": "work_node_update", "id": node["id"],
                        "clear_wait": True, "expected_version": board["version"],
                    }
        # Betty 2026-12-15: main read native_status "running" last observed 20
        # minutes earlier as live and told the user the fork was running; the
        # fork ended 5 minutes later. The stored status is a past observation:
        # only a recent one is reported as current, and its age is explicit.
        from .work_parallel_native import FRESH_SECONDS
        seen_at = run.get("native_seen_at")
        seen_age = (round(max(0.0, time.time() - seen_at), 1)
                    if isinstance(seen_at, (int, float)) and not isinstance(seen_at, bool) else None)
        observed = run.get("native_status")
        live_states = ("pending", "running")
        current = (observed if observed not in live_states
                   or (seen_age is not None and seen_age <= FRESH_SECONDS) else "unknown_stale")
        result = {"recovery": recovery, "lease_id": lease_id, "item_id": lease["item_id"], "agent_id": lease.get("host_id"),
                  "state": lease["state"], "native_status": current,
                  "native_status_observed": observed, "native_seen_age_seconds": seen_age,
                  "native_seen_at": seen_at,
                  # False: native_status is an old observation (an ended one
                  # too: the same fork id can have been resumed since).
                  "native_observation_fresh": seen_age is not None and seen_age <= FRESH_SECONDS,
                  "workspace": recorded_workspace(lease),
                  "read_item": {"tool": "work_status", "item_id": lease["item_id"]},
                  "exit_kind": (run.get("exit") or {}).get("kind"),
                  "terminal_reason": (lease.get("terminal") or {}).get("reason"),
                  "api_error": None}
        if error is not None:
            result["api_error"] = {key: error.get(key) for key in (
                "kind", "status_code", "reason", "last_progress_at", "record_at", "retryable", "alternatives")}
        return json.dumps(result, ensure_ascii=False)
    if event == "launch_preflight":
        # Walkie 2026-12-15 n3524: a fork reserved against board v17006 waited
        # its start delay while main completed the item (v17007) and started
        # 78 s later. The host asks right before spawn; the board decides.
        require(actor is None and _internal_host(host), "coordinator host launch preflight required")
        require(text(args.get("lease_id"), 200), "exact lease_id required")
        current = store.read()
        lease = current["leases"].get(args.get("lease_id"))
        if lease is None:
            # Released meanwhile (orphan sweep, preemption): nothing to start.
            return json.dumps({"launchable": False, "released": True, "pending": [],
                               "lease_id": args["lease_id"], "reason": "reservation is no longer open"},
                              ensure_ascii=False)
        require(lease["scope"] == identity, "unknown conversation lease")
        if not (lease["state"] == "reserved" and lease["host_id"] is None and lease["slot"]):
            return json.dumps({"launchable": False, "released": False, "pending": [],
                               "lease_id": lease["id"], "item_id": lease["item_id"],
                               "reason": "lease is no longer an unbound reservation (" + lease["state"] + ")"},
                              ensure_ascii=False)
        refusal = _launch_refusal(store, board_store.read(), lease)
        if not refusal:
            return json.dumps({"launchable": True, "lease_id": lease["id"], "item_id": lease["item_id"]},
                              ensure_ascii=False)
        with _p0_launch_lock(store):
            intent = p0_state(store).approval_intent(lease["id"], scope=identity, item_id=lease["item_id"])
            require(intent is None or intent["state"] == "reserved",
                    "reservation already has a P0 launch in progress or on record")
            pending = _release_failed_reservation(store, lease["id"], intent,
                                                  reason="launch preflight: " + refusal[:400],
                                                  preserve_on_lease_failure=True)
        released = lease["id"] not in store.read()["leases"]
        if released:
            from .work_fork_start_trace import record_release
            record_release(board_store, lease["item_id"], lease["id"], log=log)
        return json.dumps({"launchable": False, "released": released, "pending": pending,
                           "lease_id": lease["id"], "item_id": lease["item_id"], "reason": refusal},
                          ensure_ascii=False)
    unbound_takeover = False
    if event == "main_takeover" and actor is None and _internal_host(host):
        # ciel-barcode 2026-12-18 n79/n80: main_takeover of a rework reservation
        # that never launched failed "unknown run" (no coordination run to
        # carry a receipt). An unbound reservation is taken over the way
        # ledger_takeover does it, so main is never stuck behind it.
        pending_lease = store.read()["leases"].get(args.get("lease_id"))
        unbound_takeover = (pending_lease is not None and pending_lease["scope"] == identity
                            and pending_lease["state"] == "reserved" and pending_lease["host_id"] is None)
    if event == "ledger_takeover" or unbound_takeover:
        require(actor is None and _internal_host(host), "main session ledger takeover required")
        require(text(args.get("reason"), 2000) and args["reason"].strip(), "takeover reason required")
        current = store.read()
        lease = current["leases"].get(args.get("lease_id"))
        require(lease is not None and lease["scope"] == identity, "takeover lease is not this conversation's")
        require(lease["state"] == "reserved" and lease["host_id"] is None,
                "only an unbound reservation can be released here; use main_takeover for a fork")
        with _p0_launch_lock(store):
            intent = p0_state(store).approval_intent(lease["id"], scope=identity, item_id=lease["item_id"])
            require(intent is None or intent["state"] == "reserved",
                    "reservation already has a P0 launch in progress or on record")
            # Releasing by deletion opens a race: the pump reserves the item
            # again before main's following status=done commits (n3524). Keep
            # the existing slot-free main-takeover fence instead. Main may
            # finish the item or explicitly return it through takeover_release.
            taken, _ = store.main_takeover(lease["id"], proof=("main ledger recovery: " + args["reason"])[:500],
                                           expected_version=current["version"])
            pending = []
            coord = coordination(store)
            cstate = coord.read()
            run_row = cstate["runs"].get(lease["id"])
            if run_row is not None and run_row["state"] == "reserved" and run_row["agent_id"] is None:
                coord.cancel_reserved(lease["id"], outcome="main took over before native launch",
                                      expected_version=cstate["version"])
            if intent is not None:
                side = p0_state(store)
                side.release_reservation(intent["intent_id"], lease["id"],
                                         expected_version=side.read()["version"])
        from .work_lease_takeover import recorded_workspace, takeover_context
        # A reservation can already have a prepared worktree; nothing observed it.
        recorded = recorded_workspace(lease)
        return json.dumps({"lease_id": lease["id"], "item_id": lease["item_id"], "released": True,
                           "pending": pending, "takeover": "active", "state": "main_takeover",
                           "version": taken["version"], "host_id": None,
                           **({"workspace_recorded": {**recorded, "observed": False}} if recorded else {}),
                           **takeover_context(lease["item_id"], recorded)}, ensure_ascii=False)
    if event in ("main_takeover", "main_takeover_done", "main_takeover_release", "recover_ended_fork"):
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("main session takeover request required")
        d = store.read()
        lease = d["leases"].get(args.get("lease_id"))
        require(lease is not None and lease["scope"] == identity, "takeover lease is not this conversation's")
        reason = str(args.get("reason") or "")[:2000]
        require(reason.strip(), "takeover reason required")
        coord = coordination(store)
        if event == "main_takeover_release":
            from .work_lease_takeover import release_to_dispatch
            return json.dumps(release_to_dispatch(store, lease, reason, version))
        if event != "main_takeover_done":
            from .work_lease_takeover import take_over
            return json.dumps(take_over(store, coord, identity, lease["id"], reason,
                                        expected_version=args.get("expected_version"), recovery=event == "recover_ended_fork"), ensure_ascii=False)
        d, _ = store.main_takeover_finish(lease["id"], proof=f"main takeover finished: {reason}"[:500],
                                         expected_version=d["version"])
        return json.dumps({"lease_id": lease["id"], "takeover": "done"}, ensure_ascii=False)
    if event == "reconcile_orphans":
        if actor is not None:
            raise WorkParallelError("coordinator required")
        preview = _orphan_preview(store)
        if args.get("operation") in (None, "preview"):
            return json.dumps(preview, ensure_ascii=False)
        if args.get("operation") != "apply" or args.get("preview_digest") != preview["digest"]:
            raise WorkParallelError("stale or invalid orphan preview")
        row = next((item for item in preview["leases"] if item["lease_id"] == args.get("lease_id")), None)
        if row is None:
            raise WorkParallelError("unknown preview lease")
        observation = dict(args.get("observation") or {})
        observation.setdefault("owner_state", row["owner_state"])
        observation.setdefault("observed_identity", row["observed_identity"])
        d, _ = store.orphan_release(row["lease_id"], proof=host.get("proof"), observation=observation,
                                    expected_version=version)
        current = d["leases"].get(row["lease_id"])
        return json.dumps({"lease_id": row["lease_id"], "version": d["version"],
                           "state": current["state"] if current else "released",
                           "released": current is None}, ensure_ascii=False)
    d = store.read()
    lease = d["leases"].get(args.get("lease_id"))
    if not lease or lease["scope"] != identity:
        raise WorkParallelError("unknown conversation lease")
    ident = lease["id"]
    if event in ("revive_orphaned", "revive_end"):
        # A running fork a sweep released while its conversation had no router
        # (work_parallel.restart_revivable): this conversation's host resumes it
        # on the same lease, or ends the revival when it cannot reach the fork.
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal Work host required")
        if event == "revive_end":
            reason = args.get("reason")
            require(text(reason, 300), "revival end reason")
            d, _ = store.end_revival(ident, proof=("restart revival ended: " + reason)[:500],
                                     expected_version=d["version"])
            return json.dumps({"lease_id": ident, "version": d["version"],
                               "state": d["leases"][ident]["state"]}, ensure_ascii=False)
        # An item finished or removed on the board meanwhile needs no fork.
        node = next((row for row in board_store.read().get("nodes", []) if row.get("id") == lease["item_id"]), None)
        if node is None or node.get("status") in ("done", "cancelled"):
            finished = "item " + lease["item_id"] + (" is " + node["status"] if node else " is no longer on the board")
            d, _ = store.end_revival(ident, proof="restart revival ended: " + finished, expected_version=d["version"])
            return json.dumps({"lease_id": ident, "version": d["version"], "state": d["leases"][ident]["state"],
                               "revived": False, "reason": finished}, ensure_ascii=False)
        token = secrets.token_hex(32)
        owner = _caller_attachment_owner(store, host, identity) or _proven_owner(host, identity)
        d, _ = store.revive_orphaned(ident, owner=owner, report_hash=hash_worker_token(token),
                                     expected_version=d["version"])
        revived = d["leases"][ident]
        return json.dumps({"lease_id": ident, "version": d["version"], "state": revived["state"], "revived": True,
                           "item_id": revived["item_id"], "host_id": revived["host_id"],
                           "agent_name": revived["agent_name"], "plan_version": revived["plan_version"],
                           "worker_token": token}, ensure_ascii=False)
    if event == "p0_reacquire_complete":
        if actor is not None or host.get("internal") is not True:
            raise WorkParallelError("verified mod-internal P0 reacquire host required")
        side = p0_state(store)
        side_doc = side.read()
        send = side_doc["sends"].get(args.get("send_id"))
        require(send is not None and send["parent_intent_id"] == args.get("parent_intent_id")
                and send["lease_id"] == ident
                and send["child_generation"] == args.get("child_generation")
                and send["send_receipt"] == args.get("send_receipt")
                and send["host_id"] == lease.get("host_id")
                and send["native_name"] == (lease.get("agent_name") or lease.get("dispatch_name")),
                "unknown P0 reacquire completion")
        outcome = args.get("outcome")
        terminal_requested = {"sent": "delivered", "failed": "rolled_back"}.get(outcome)
        if send["state"] in ("delivered", "rolled_back"):
            require(send["state"] == terminal_requested,
                    "P0 reacquire completion outcome changed")
            return json.dumps({"state": send["state"], "outcome": outcome, "terminal": True,
                               "slot_rolled_back": send["state"] == "rolled_back",
                               "recovery_required": False,
                               **({"retry": "new_child"} if send["state"] == "rolled_back" else {})},
                              ensure_ascii=False)
        if outcome == "sent":
            _, row = side.complete_reacquire_send(
                send["send_id"], outcome="sent", expected_version=side_doc["version"])
            return json.dumps({"state": row["state"], "outcome": "sent", "terminal": True,
                               "recovery_required": False}, ensure_ascii=False)
        if outcome == "uncertain":
            _, row = side.complete_reacquire_send(
                send["send_id"], outcome="uncertain", expected_version=side_doc["version"])
            return json.dumps({"state": row["state"], "outcome": None, "terminal": False,
                               "recovery_required": True, "retry": "same_child"}, ensure_ascii=False)
        require(outcome == "failed", "invalid P0 reacquire completion outcome")
        try:
            d, _ = store.rollback_p0_reacquire(
                ident, p0_send=send, expected_version=store.read()["version"])
        except (WorkParallelError, WorkParallelConflict):
            current = side.read()
            _, row = side.complete_reacquire_send(
                send["send_id"], outcome="uncertain", expected_version=current["version"])
            return json.dumps({"state": row["state"], "outcome": None, "terminal": False,
                               "slot_rolled_back": False, "recovery_required": True,
                               "retry": "same_child"}, ensure_ascii=False)
        receipt_digest = hashlib.sha256((send["send_receipt"] + "\0" + str(d["version"])).encode()).hexdigest()
        operation_digest = hashlib.sha256((send["send_id"] + "\0" + receipt_digest).encode()).hexdigest()
        current = side.read()
        _, row = side.complete_reacquire_send(
            send["send_id"], outcome="failed", rollback_receipt_digest=receipt_digest,
            operation_digest=operation_digest, expected_version=current["version"])
        return json.dumps({"state": row["state"], "outcome": "failed", "terminal": True,
                           "slot_rolled_back": True, "recovery_required": False,
                           "retry": "new_child"}, ensure_ascii=False)
    prior_idle_proof = None
    if event in ("bind", "reconcile", "release", "wait", "reacquire", "p0_reacquire", "unreported"):
        if actor is not None:
            raise WorkParallelError("coordinator host observation required")
        if event == "unreported":
            if d["version"] != version:
                raise WorkParallelConflict("Work parallel state changed; reread")
            d, published = _terminate_unreported_with_intent(store, identity, ident, host.get("proof"))
            return json.dumps({"lease_id": ident, "version": d["version"], "state": "unreported",
                               "slot_released": True, "item_kept": True,
                               **({"stranded_review": True} if published else {})}, ensure_ascii=False)
        if event == "wait":
            d, _ = store.wait(ident, proof=host.get("proof"), expected_version=version)
            return json.dumps({"lease_id": ident, "version": d["version"], "waiting": True,
                               "slot_released": True, "item_id": lease["item_id"], "item_kept": True}, ensure_ascii=False)
        if event in ("reacquire", "p0_reacquire"):
            refusal = _resume_approval_error(store, board_store.read(), lease,
                                             native_delivered=_native_resume_delivered(host, lease))
            require(not refusal, refusal)
            side = p0_state(store)
            if event == "p0_reacquire":
                _p0_key_ready(store, "reacquire")
            open_send = side.open_send_for_lease(ident)
            if open_send is not None and _p0_send_reported_after(store, open_send):
                # The worker's own authenticated report after this child proves
                # the send was delivered (design 6a: definite success). Builds
                # before the host recorded completions left such children open,
                # and every later resume returned the old child with no slot.
                side.complete_reacquire_send(open_send["send_id"], outcome="sent",
                                             expected_version=side.read()["version"])
                side = p0_state(store)
                open_send = None
            if open_send is not None:
                return json.dumps({"lease_id": ident,
                                   "parent_intent_id": open_send["parent_intent_id"],
                                   "send_id": open_send["send_id"],
                                   "child_generation": open_send["child_generation"],
                                   "state": open_send["state"],
                                   "send_receipt": open_send["send_receipt"],
                                   "ledger_before_version": open_send["slot_before_version"],
                                   "ledger_after_version": open_send["slot_after_version"],
                                   "host_id": open_send["host_id"],
                                   "native_name": open_send["native_name"],
                                   "recovery_required": open_send["state"] == "uncertain"},
                                  ensure_ascii=False)
            parent = side.approval_intent(
                ident, scope=identity, item_id=lease["item_id"])
            if event == "p0_reacquire":
                require(parent is not None and parent["state"] == "bound",
                        "lease is not effective bound P0")
            send = None
            if parent is not None and parent["state"] == "bound":
                # Design 8a: key recovery_required blocks P0 reacquire
                # continuations before any child or ledger write.
                _p0_key_ready(store, "reacquire")
                side = p0_state(store)
                _, send = side.prepare_reacquire_send(
                    parent["intent_id"], lease, ledger_before_version=version,
                    expected_version=side.read()["version"])
            adopted_owner = None
            prior_owner = lease.get("owner")
            if prior_owner is None:
                adopted_owner = _proven_owner(host, identity)
            else:
                observed_prior = process_identity(prior_owner.get("session_pid"))
                if not observed_prior or (prior_owner.get("identity") and observed_prior != prior_owner.get("identity")):
                    adopted_owner = _proven_owner(host, identity)
            recovery_id = None
            attempt_receipt = args.get("attempt_receipt")
            if attempt_receipt is not None:
                require(host.get("internal") is True and send is None and isinstance(attempt_receipt, str),
                        "verified Work recovery slot host required")
                recovery = recovery_state(store).open_for_lease(identity, ident)
                run = coordination(store).read()["runs"].get(ident) or {}
                require(recovery is not None and recovery["state"] == "prepared"
                        and hmac.compare_digest(recovery["attempt_receipt"], attempt_receipt)
                        and recovery["agent_id"] == lease["host_id"]
                        and recovery["generation"] == run.get("generation")
                        and run.get("exit") == {"kind": "question", "digest": recovery["question_digest"]},
                        "exact prepared Work recovery required")
                recovery_id = recovery["attempt_id"]
            d, _ = store.reacquire(
                ident, expected_version=version,
                admission_bypass="p0" if send is not None else None,
                p0_send=send, owner=adopted_owner, recovery_attempt_id=recovery_id)
            result = {"lease_id": ident, "version": d["version"], "slot_reacquired": True,
                      "item_id": lease["item_id"]}
            if send is None and _wait_lane_consume(
                    store, identity, d["leases"][ident], kind="reacquire", outcome="reacquired",
                    ledger_before=version, ledger_after=d["version"]):
                result["wait_boost"] = "reacquired"
            if send is not None:
                side = p0_state(store)
                _, send = side.mark_reacquire_slot(
                    send["send_id"], d["version"], expected_version=side.read()["version"])
                result.update(parent_intent_id=send["parent_intent_id"],
                              send_id=send["send_id"], child_generation=send["child_generation"],
                              state=send["state"], send_receipt=send["send_receipt"],
                              ledger_before_version=send["slot_before_version"],
                              ledger_after_version=send["slot_after_version"],
                              host_id=send["host_id"], native_name=send["native_name"],
                              recovery_required=False)
            return json.dumps(result, ensure_ascii=False)
        if event == "release":
            d, _ = store.release_unbound(ident, proof=host.get("proof"), expected_version=version)
            coord = coordination(store)
            if ident in coord.read().get("runs", {}):
                cstate = coord.read()
                coord.cancel_reserved(ident, outcome="native launch never started",
                                      expected_version=cstate["version"])
            from .work_fork_start_trace import record_release
            record_release(board_store, lease["item_id"], ident, log=log)
            return json.dumps({"lease_id": ident, "version": d["version"], "released": True,
                               "item_id": lease["item_id"], "item_kept": True}, ensure_ascii=False)
        if event == "bind" and lease["host_id"] is not None and lease["host_id"] == host.get("host_id"):
            # Idempotent replay after a lost response. It also completes a
            # coordination run left reserved by an interrupted earlier bind.
            _bind_coordination_run(store, ident, lease["host_id"],
                                   host.get("agent_name") or lease.get("agent_name"))
            # launch_bound is write-once for drift: a bound replay ignores this.
            _bind_rework_launch(store, lease, host)
        elif event == "bind":
            _check_rework_launch(store, lease, host)
            from .work_parallel_workspace import WorkspaceError, handoff_drift
            # Preflight before any ledger/coordination write: an incomplete
            # new-build baseline refuses here and leaves every store untouched.
            preflight = handoff_drift(lease["workspace"]["repo"], ident) if lease.get("workspace") else {
                "changed_before_bind": "not_applicable"}
            agent = host.get("host_id")
            # Check the coordination run before the ledger commit, so a conflict
            # never leaves the ledger bound and the run unbound. A lease minted by
            # an older build has no run at all; like release, it binds ledger-only.
            if _run_bind_refusal(coordination(store).read(), ident, agent):
                raise WorkParallelError("run is not bindable")
            d, _ = store.bind(ident, agent, expected_version=version,
                              agent_name=host.get("agent_name"))
            # The ledger bind committed: the native fork's real start time. It is
            # recorded here, once, so a bind whose later steps fail still has it
            # and a bind replay writes nothing (work_fork_start_trace).
            from .work_fork_start_trace import record_start
            record_start(board_store, lease["item_id"], ident, log=log)
            _bind_coordination_run(store, ident, agent, host.get("agent_name"))
            try:
                after = handoff_drift(lease["workspace"]["repo"], ident) if lease.get("workspace") else {
                    "changed_before_bind": "not_applicable"}
            except WorkspaceError:
                # Ledger and coordination are already committed: never leak the
                # error into a split bind. Record unknown (never false) and leave
                # the bounded diagnostic the frozen coordination schema allows.
                _native_diagnostic(coordination(store), lease["scope"], lease["priority"])
                after = {"changed_before_bind": "unknown"}
            _bind_rework_launch(store, lease, host, _merge_handoff_drift(preflight, after))
        if event == "bind":
            side = p0_state(store)
            intent = side.approval_intent(ident, scope=identity, item_id=lease["item_id"])
            if (intent is not None and intent["continuation"] != "reacquire"
                    and intent["state"] in ("reserved", "spawning")):
                if intent["state"] == "reserved":
                    _, intent = side.transition_intent(
                        intent["intent_id"], "spawning", expected_version=side.read()["version"])
                side.transition_intent(intent["intent_id"], "bound",
                                       expected_version=side.read()["version"])
        else:
            prior_idle_proof = lease.get("idle_proof") if (
                host.get("state") == "idle" and lease["slot"] is False and text(lease.get("idle_proof"))
            ) else None
            d, _ = store.reconcile(ident, host_state=host.get("state", "unknown"),
                                   proof=host.get("proof"), expected_version=version)
    else:
        targets = {"question": "waiting_input", "result": "submitted", "resume": "running",
                   "verify": "verifying", "review": "reviewing", "accept": "accepted",
                   "cleanup": "cleanup_pending", "done": "done", "rework": "running"}
        if event not in targets:
            raise WorkParallelError("unsupported parallel event")
        if actor is not None:
            if actor != lease["host_id"] or event not in ("question", "result"):
                raise WorkParallelError("worker may only report its own question/result")
            if lease["role"] == "reviewer":
                raise WorkParallelError("reviewer reports are retired; main reviews completed results")
        elif event in ("question", "result"):
            raise WorkParallelError("worker host identity required")
        board = board_store.read()
        if event == "resume":
            # Record an already-delivered native resume without pretending it
            # was a new automatic dispatch authorized by the board's phase.
            refusal = _resume_approval_error(store, board, lease,
                                             native_delivered=_native_resume_delivered(host, lease))
            require(not refusal, refusal)
        elif not _approval_current(store, board, lease):
            raise WorkParallelError("Work approval scope changed; reconcile before continuing")
        if event == "accept" and lease["role"] != "reviewer":
            # Retired reviewer contract: the host selects the one legacy
            # reviewer result; a caller-named id must be exactly that row.
            reviewer = select_legacy_reviewer(d, lease, identity, args.get("reviewer_lease_id"))
            d, _ = store.accept_with_reviewer(ident, reviewer["id"], plan_version=args.get("plan_version"),
                                               artifact=args.get("artifact"), evidence=args.get("evidence"),
                                               expected_version=version)
            return json.dumps(project(store, identity, _board_or_none(board_store),
                                      host_view=_internal_host(host)), ensure_ascii=False)
        if event == "done" and not isinstance(args.get("cleanup_proof"), str) and not str(lease.get("evidence") or "").startswith('{"status": "removed"'):
            raise WorkParallelError("verified cleanup or explicit retained-workspace proof required")
        evidence = args.get("evidence")
        cleanup_action = None
        if event == "cleanup" and args.get("workspace"):
            # Removal needs a verified remote push of HEAD or the user's explicit approval of
            # this exact path; approval comes only from the host's own prompt, never model args.
            def cleanup_action():
                from .work_ledger_location import device_dir
                return _remove_workspace(args["workspace"], lease, host, args.get("remote_ref", ""),
                                         config_dir=device_dir(store.path))
        cleanup_proof = args.get("cleanup_proof")
        if event == "done" and cleanup_proof is None and str(lease.get("evidence") or "").startswith('{"status": "removed"'):
            cleanup_proof = lease["evidence"]
        d, _ = store.transition(ident, targets[event], plan_version=args.get("plan_version"),
                                 expected_version=version, artifact=args.get("artifact"),
                                 evidence=evidence, cleanup_proof=cleanup_proof, cleanup_action=cleanup_action)
    current = d["leases"].get(ident, {})
    if current and current.get("state") in ("unreported", "orphaned", "done"):
        side = p0_state(store)
        side.close_lease_intents(ident, expected_version=side.read()["version"])
    workspace = current.get("workspace")
    if workspace and event in ("bind", "reconcile"):
        from .work_parallel_workspace import WorkspaceError, bind, set_activity
        if event == "bind":
            bind(workspace["repo"], ident, current["host_id"])
        elif host.get("state") == "idle" and current.get("state") != "submitted":
            try:
                set_activity(workspace["repo"], ident, current["host_id"], idle=True,
                             proof=current["idle_proof"])
            except WorkspaceError:
                if prior_idle_proof and prior_idle_proof != current.get("idle_proof"):
                    _restore_idle_proof(store, ident, expected_proof=current["idle_proof"],
                                        prior_proof=prior_idle_proof)
                raise
    projected = None
    if event == "reconcile" and host.get("state") == "idle" and current.get("state") == "submitted":
        # Converge the workspace idle proof once inside _observe_idle_and_publish_review
        # (avoiding a duplicate set_activity git verification pass) and restore any
        # prior ledger proof if a transient WorkspaceError prevents the manifest write.
        from .work_parallel_workspace import WorkspaceError
        try:
            _observe_idle_and_publish_review(store, identity, current, current["idle_proof"],
                                             prior_idle_proof=prior_idle_proof)
        except WorkspaceError:
            if _workspace_unavailable_reason(current) is None:
                raise
            projected = project(store, identity, _board_or_none(board_store), host_view=_internal_host(host))
            projected["review_publication_error"] = "workspace unavailable"
        except ValueError as error:
            projected = project(store, identity, _board_or_none(board_store), host_view=_internal_host(host))
            projected["review_publication_error"] = str(error)[:300]
    if projected is None:
        projected = project(store, identity, _board_or_none(board_store), host_view=_internal_host(host))
    return json.dumps(projected, ensure_ascii=False)


LEGACY_REVIEWER_NONE = "independent reviewer result required before acceptance"
LEGACY_REVIEWER_MULTIPLE = "multiple legacy reviewer results; resolve in the web dashboard or menu"
LEGACY_REVIEWER_MISMATCH = "reviewer_lease_id does not name the single eligible legacy reviewer result"


def _legacy_reviewer_candidates(d, worker, identity):
    """Submitted reviewer rows an older build minted for exactly this worker result."""
    return [row for row in d["leases"].values()
            if row["role"] == "reviewer" and row["scope"] == identity and worker["scope"] == identity
            and row["item_id"] == worker["item_id"] and row["plan_version"] == worker["plan_version"]
            and row["host_id"] != worker["host_id"] and row["state"] == "submitted"]


def select_legacy_reviewer(d, worker, identity, named=None):
    """Host selection of the legacy reviewer a ``reviewing`` worker consumes.

    Reviewer forks are retired and no caller is told reviewer ids. Exactly one
    eligible row is used; none or several are refused before any write.
    """
    candidates = _legacy_reviewer_candidates(d, worker, identity)
    if not candidates:
        raise WorkParallelError(LEGACY_REVIEWER_NONE)
    if len(candidates) > 1:
        raise WorkParallelError(LEGACY_REVIEWER_MULTIPLE)
    if named is not None and named != candidates[0]["id"]:
        raise WorkParallelError(LEGACY_REVIEWER_MISMATCH)
    return candidates[0]


def _legacy_reviews(d, identity, details):
    """Workers an older build left in ``reviewing``: bounded, no reviewer identity."""
    rows = []
    for lease in sorted(d["leases"].values(), key=lambda row: (row["priority"], row["created_at"], row["id"])):
        if lease["scope"] != identity or lease["role"] == "reviewer" or lease["state"] != "reviewing":
            continue
        count = len(_legacy_reviewer_candidates(d, lease, identity))
        rows.append({"lease_id": lease["id"], "item_id": lease["item_id"], "priority": lease["priority"],
                     "reviewers": "none" if count == 0 else "one" if count == 1 else "multiple",
                     "item_title": _clip((details.get(lease["item_id"]) or {}).get("item_title"),
                                         MODEL_TEXT_LIMIT)})
    return rows[:MODEL_LEASE_LIMIT]


def legacy_accept(store, board_store, identity, lease_id, *, expected_version, evidence):
    """Operator drain of one legacy ``reviewing`` worker with the host-selected reviewer."""
    d = store.read()
    lease = d["leases"].get(lease_id)
    if lease is None or lease["scope"] != identity or lease["role"] == "reviewer":
        raise WorkParallelError("unknown conversation lease")
    if lease["state"] != "reviewing":
        raise WorkParallelError("lease is not a legacy reviewed result")
    if not _approval_current(store, board_store.read(), lease):
        raise WorkParallelError("Work approval scope changed; reconcile before continuing")
    reviewer = select_legacy_reviewer(d, lease, identity)
    d, _ = store.accept_with_reviewer(lease_id, reviewer["id"], plan_version=lease["plan_version"],
                                       artifact=lease["artifact"], evidence=evidence,
                                       expected_version=expected_version)
    return {"lease_id": lease_id, "state": d["leases"][lease_id]["state"], "version": d["version"]}


def _launch_refusal(store, board, lease):
    """Why a reserved lease must not start now, from the current board; "" when it may.

    An exact P0 reservation is dispatched without goal approval, so only the
    gates the P0 lane itself honours apply to it (_p0_runnable_leaves): the item
    exists, no node on its path is done, blocked or waiting, no workflow gate.
    """
    item_id = lease["item_id"]
    nodes = {node["id"]: node for node in board["nodes"]}
    if item_id not in nodes:
        return f"Work item {item_id} was removed from the board"
    if lease["role"] == "resume":
        return _resume_approval_error(store, board, lease)
    if p0_state(store).approval_intent(lease["id"], scope=lease["scope"], item_id=item_id) is None:
        return dispatch_refusal(board, item_id)
    current = nodes[item_id]
    while True:
        if current["status"] in ("done", "blocked"):
            return f"Work item {item_id} cannot dispatch: node {current['id']} is {current['status']}"
        if current.get("waiting_on"):
            return f"Work item {item_id} cannot dispatch: node {current['id']} has waiting_on: {current['waiting_on']}"
        if current["parent_id"] is None:
            if board.get("workflows") and workflow_gate(board, current["id"]):
                from .work_workflow import gate_text
                return f"Work item {item_id} cannot dispatch: " + gate_text(current["id"], workflow_gate(board, current["id"]))
            return ""
        current = nodes[current["parent_id"]]


def dispatch_refusal(board, item_id):
    """Explain structured gates; never interpret wait prose as permission."""
    nodes = {n["id"]: n for n in board["nodes"]}
    current = nodes[item_id]
    while True:
        if current["status"] in ("done", "blocked"):
            return f"Work item {item_id} cannot dispatch: node {current['id']} is {current['status']}"
        if current.get("waiting_on"):
            return (f"Work item {item_id} cannot dispatch: node {current['id']} has waiting_on: "
                    f"{current['waiting_on']}. Clear a resolved wait explicitly; keep restrictions "
                    "in notes or on the specific waiting child, not on a runnable branch.")
        if current["parent_id"] is None:
            if board.get("workflows") and workflow_gate(board, current["id"]):
                from .work_workflow import gate_text
                return f"Work item {item_id} cannot dispatch: " + gate_text(current["id"], workflow_gate(board, current["id"]))
            if tree.root_phase(board, current["id"]) != "executing":
                return f"Work item {item_id} cannot dispatch: goal {current['id']} is not approved for execution"
            return ""
        current = nodes[current["parent_id"]]


def candidate(board, item_id, priority, role):
    nodes = {n["id"]: n for n in board["nodes"]}
    if item_id not in nodes:
        raise WorkParallelError("unknown Work item")
    n = nodes[item_id]
    if role not in ("worker", "reviewer", "resume"):
        raise WorkParallelError("invalid execution role")
    ancestors = [n]
    while ancestors[-1]["parent_id"] is not None:
        ancestors.append(nodes[ancestors[-1]["parent_id"]])
    root = ancestors[-1]
    focus = board.get("focus_ids", [])
    return dict(item_id=item_id, priority=priority, created_at=n.get("created_at", n["updated_at"]),
                approved=tree.root_phase(board, root["id"]) == "executing",
                focused=not focus or any(x["id"] in focus for x in ancestors),
                dependencies_done=all(x["status"] not in ("done", "blocked") and not x.get("waiting_on") for x in ancestors),
                plan_version=board["version"], usage=.05, role=role, mode="fork")
