"""MCP tool contracts for Work parallel execution."""
import copy

TOOL_NAMES = ("work_parallel_status", "work_parallel_configure", "work_parallel_run",
              "work_parallel_event", "work_parallel_report", "work_parallel_item_review",
              "work_discovery_pickup")


def schemas():
    props = {
        "item_id": {"type": "string"}, "lease_id": {"type": "string"},
        "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
        "role": {"type": "string", "enum": ["worker", "resume"]},
        "expected_version": {"type": "integer", "minimum": 0},
        "projection": {"type": "string", "enum": ["version", "gate"],
                       "description": "Host only: version returns the ledger version alone; gate returns minimal lease/model fields for ciel-work-gate."},
        "host_id": {"type": "string"},
        "models_only": {"type": "boolean"},
        "for_model": {"type": "boolean"},
        "changes": {"type": "object"}, "event": {"type": "string"},
        "artifact": {"type": "string"}, "evidence": {"type": "string"},
        "plan_version": {"type": "integer", "minimum": 0},
        "cleanup_proof": {"type": "string"},
        "workspace": {"type": "string"}, "remote_ref": {"type": "string"},
        "add_refs": {"type": "array", "maxItems": 32, "items": {"type": "string", "maxLength": 64}},
        "remove_refs": {"type": "array", "maxItems": 32, "items": {"type": "string", "maxLength": 64}},
        "detail_digest": {"type": "string"}, "detail": {"type": "object"},
        "related_lease_id": {"type": "string"},
        "worker_token": {"type": "string"}, "operation": {"type": "string"},
        "preview_digest": {"type": "string"}, "observation": {"type": "object"},
        "source": {"type": "string"}, "scope": {"type": "string"}, "results": {"type": "array", "items": {"type": "object"}},
        "rows": {"type": "array", "items": {"type": "object"}}, "complete": {"type": "boolean"},
        "expected_evidence_version": {"type": "integer", "minimum": 0},
        "expected_finalization_version": {"type": "integer", "minimum": 0},
        "expected_review_pin": {"type": "string", "pattern": "^rp1:[0-9a-f]{64}$"},
        "decision": {"type": "string", "enum": ["approve", "rework"]},
        "decision_id": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "rework_instructions": {"type": "string"},
        "attempt_id": {"type": "string"}, "dispatch_name": {"type": "string"},
        "generation": {"type": "integer", "minimum": 1}, "agent_id": {"type": "string"},
        "state": {"type": "string"}, "proof": {"type": "string"},
        "reason": {"type": "string", "maxLength": 2000},
        "names": {"type": "array", "maxItems": 64,
                  "items": {"type": "string", "maxLength": 200}},
        "ids": {"type": "array", "maxItems": 64,
                "items": {"type": "string", "maxLength": 200}},
        "recovery_request_id": {"type": "string", "maxLength": 80},
        "recovery_outcome": {"type": "string", "enum": ["sent", "failed", "uncertain"]},
        "recovery_ledger_after_version": {"type": "integer", "minimum": 0},
        "attempt_receipt": {"type": "string"},
        "recovery_kind": {"type": "string", "enum": ["parked", "sendmessage", "restart"]},
        "message_text": {"type": "string"},
        "native_name": {"type": "string"},
        "rollback_receipt_digest": {"type": "string"},
        "operation_digest": {"type": "string"},
    }
    descriptions = {
        "work_discovery_pickup": "Register caller-verified external open search items by priority/latest, with durable dedup and cooldown; never approves execution. Requires source, scope, results. Each result: source,item_id,priority,created_at,title,link,status,scope.",
        "work_parallel_status": "Show Work 병렬 실행 settings, device capacity and this conversation's leases. Read before changing limits.",
        "work_parallel_configure": "On the user's natural-language request, persist Work 병렬 실행 limits (concurrent fork sessions per priority, launch rate) or pause. This never limits registering or queueing Work items. Pass changes and expected_version from work_parallel_status. Does not approve a plan.",
        "work_parallel_run": "Dispatch an approved Work item: the packaged host starts the fork itself and returns the started lease/agent. You do not call the Agent tool or supply a name for this dispatch. Requires item_id, priority, role and expected_version. Codex is unsupported until its native adapter passes capability tests.",
        "work_parallel_event": "Coordinator lifecycle and authenticated host observations for Work forks. Main in Claude can request recover_submitted_review with the exact lease_id; the local host verifies native termination before publishing review. To answer/resume an existing parked question, use event=recover_parked_worker, lease_id, generation and detail_digest from its current question receipt, plus evidence containing main's answer (1-2000 chars). If you verified the recorded wait on this item is resolved, pass clear_wait=true and expected_board_version from fork_diagnose with your answer. Without evidence only a verified cleared board wait may resume. The owning Claude host checks approval, waits, capacity and the exact original fork; no replacement is launched. delivered means message delivery only, not verified execution. Main may release an unbound reservation in its own conversation with event=ledger_takeover, the exact lease_id and a reason (1–400 chars). For an existing fork use main_takeover instead. Neither operation grants plan approval. Use event=fork_diagnose with the exact lease_id to get the next recovery event. For recover_ended_fork pass that lease_id, the returned expected_version, and a reason. This transfers the unfinished item to main without changing approval or waits. Workers report through work_parallel_report.",
        "work_parallel_report": "Worker-only question/completion/handoff report. Requires the exact lease_id and one-use worker_token. Completion needs artifact+evidence; handoff needs a host-stored detail_digest. A question that waits outside the original fork must use detail.waiting_on (one normalized line, max 120) with detail.release_hint {condition, lookup} where lookup is the read-only task/message/file/CI/deadline evidence to verify. Pairless or malformed question_wait is refused before parking; never pass item_id, answer, approval, or execution authorization. A plain question may omit the release pair; external instruction is not approval. A successful report releases the fork slot; no session_id or host token.",
        "work_parallel_item_review": "Main-session only decision for a bounded pending completed item. Requires lease_id, decision (approve|rework), evidence and expected_finalization_version. decision_id is optional; when omitted it is review:<lease_id>:<decision>, so a retried identical decision stays idempotent. The host authenticates main; workers and forks are denied. Rework returns a host dispatch intent and never exposes a worker token to main.",
    }
    descriptions["work_parallel_event"] += (
        " For a parked fork without a workspace, use the prepare_parked_workspace call returned by "
        "fork_diagnose. It verifies and prepares the exact lease's Git worktree without changing the "
        "fork's cwd, attaching the lease, clearing a wait, or resuming execution. "
        "To return an unfinished main takeover to fork dispatch, call main_takeover_release with "
        "lease_id, reason and expected_version from fork_diagnose. This does not mark work done or clear board waits."
    )
    discovery_item_schema = {
        "type": "object",
        "properties": {
            "source": {"type": "string"},
            "item_id": {"type": "string"},
            "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
            "created_at": {"type": "string"},
            "title": {"type": "string"},
            "link": {"type": "string"},
            "status": {"type": "string"},
            "scope": {"type": "string"},
        },
        "required": ["source", "item_id", "priority", "created_at", "title", "link", "status", "scope"],
        "additionalProperties": False,
    }
    schemas = []
    for name in TOOL_NAMES:
        if name == "work_discovery_pickup":
            schema = {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "scope": {"type": "string"},
                    "results": {"type": "array", "items": copy.deepcopy(discovery_item_schema)},
                },
                "required": ["source", "scope", "results"],
            }
            schemas.append({"name": name, "description": descriptions[name], "inputSchema": schema})
            continue
        schema = {"type": "object", "properties": copy.deepcopy(props)}
        if name == "work_parallel_report":
            schema["required"] = ["lease_id", "worker_token", "event"]
        elif name == "work_parallel_event":
            schema["properties"].update(
                clear_wait={"type": "boolean", "description": "recover_parked_worker only: clear this item's verified wait before resuming, not an ancestor wait or approval."},
                expected_board_version={"type": "integer", "minimum": 0, "description": "Board version returned by fork_diagnose when clearing a verified wait."})
        elif name == "work_parallel_item_review":
            # decision_id is derived when absent (review_decision_id); requiring
            # it made the router drop every call that followed the review text.
            schema["required"] = ["lease_id", "decision", "evidence",
                                  "expected_finalization_version"]
            from .work_parallel_finalization import EVIDENCE_LIMIT
            schema["properties"]["evidence"] = {"type": "string", "maxLength": EVIDENCE_LIMIT}
        schemas.append({"name": name, "description": descriptions[name], "inputSchema": schema})
    return schemas
