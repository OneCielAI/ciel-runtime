"""MCP tool contracts for Work parallel execution."""
import copy

TOOL_NAMES = ("work_parallel_status", "work_parallel_configure", "work_parallel_run",
              "work_parallel_event", "work_parallel_report", "work_parallel_item_review",
              "work_discovery_pickup")


# One definition per argument. Each tool lists only the arguments a model call
# of that tool uses (main or a Work fork); the schema is what the model reads.
# The ciel-work host's own calls (projection, host_id, recovery_*, names, ids,
# rows, ...) pass outside the schema like _host and session_id always have:
# neither $.mcp.call nor the router's tool guard drops an undeclared argument.
FIELDS = {
    "item_id": {"type": "string"}, "lease_id": {"type": "string"},
    "priority": {"type": "string", "enum": ["P1", "P2", "P3", "P4", "P5"]},
    "role": {"type": "string", "enum": ["worker", "resume"]},
    "expected_version": {"type": "integer", "minimum": 0},
    "review_min": {"type": "integer", "minimum": 0, "maximum": 10,
                   "description": "Omit to use work_fork_review_min; overrides it for this fork only. 0 off."},
    "changes": {"type": "object"}, "event": {"type": "string"},
    "artifact": {"type": "string"}, "evidence": {"type": "string"},
    "plan_version": {"type": "integer", "minimum": 0},
    "cleanup_proof": {"type": "string"},
    "workspace": {"type": "string"}, "remote_ref": {"type": "string"},
    "add_refs": {"type": "array", "maxItems": 32, "items": {"type": "string", "maxLength": 64}},
    "remove_refs": {"type": "array", "maxItems": 32, "items": {"type": "string", "maxLength": 64}},
    "detail_digest": {"type": "string"}, "detail": {"type": "object"},
    "worker_token": {"type": "string"},
    "expected_finalization_version": {"type": "integer", "minimum": 0},
    "expected_review_pin": {"type": "string", "pattern": "^rp1:[0-9a-f]{64}$"},
    "decision": {"type": "string", "enum": ["approve", "rework", "close"]},
    "decision_id": {"type": "string"},
    # Both reach the rework fork word for word (work_sow_addenda). What to write in
    # them is in the managed texts (mod_review_checks, the skill): the schemas of
    # all tools together stay under 12 kB (test_each_tool_schema_lists_only_its_own_arguments).
    "findings": {"type": "array", "items": {"type": "string"}, "description": "Delivered to the rework fork."},
    "rework_instructions": {"type": "string", "description": "Delivered to the rework fork; max 20000."},
    "sow_addendum": {"type": "string", "maxLength": 1024,
                     "description": "Optional separate SOW addendum document reference for rework; supplements, never replaces, the original item SOW. No document content or format check."},
    "generation": {"type": "integer", "minimum": 1},
    "reason": {"type": "string", "maxLength": 2000},
    "recovery_request_id": {"type": "string", "maxLength": 80},
    "clear_wait": {"type": "boolean", "description": "recover_parked_worker only: clear this item's verified wait before resuming, not an ancestor wait or approval."},
    "expected_board_version": {"type": "integer", "minimum": 0, "description": "Board version returned by fork_diagnose when clearing a verified wait."},
    # Approval workflow review (work_workflow.review, the main_review text).
    "qa_verdicts": {"type": "array", "maxItems": 100, "items": {
        "type": "object", "properties": {"id": {"type": "string"},
                                         "verdict": {"type": "string", "enum": ["pass", "fail"]},
                                         "note": {"type": "string"}},
        "required": ["id", "verdict"]}},
    "evidence_checked": {"type": "boolean"},
    "rework": {"type": "object", "properties": {
        "failed_qa": {"type": "array", "items": {"type": "string"}},
        "observed": {"type": "string"}, "fix": {"type": "string"}, "evidence_required": {"type": "string"}}},
}
TOOL_FIELDS = {
    # Main reads its own leases with no arguments; projection/host_id/
    # models_only/for_model belong to the host's authenticated read.
    "work_parallel_status": (),
    "work_parallel_configure": ("changes", "expected_version"),
    "work_parallel_run": ("item_id", "priority", "role", "expected_version", "review_min"),
    # Main's lifecycle and recovery events (fork_diagnose, recover_parked_worker,
    # recover_submitted_review, recovery_reconcile, ledger_takeover,
    # main_takeover*, recover_ended_fork, prepare_parked_workspace,
    # worktree_refs_update, cleanup/done and the other coordinator transitions).
    "work_parallel_event": ("event", "lease_id", "expected_version", "reason", "evidence", "generation",
                            "detail_digest", "recovery_request_id", "clear_wait", "expected_board_version",
                            "add_refs", "remove_refs", "workspace", "remote_ref", "cleanup_proof",
                            "plan_version", "artifact"),
    "work_parallel_report": ("lease_id", "worker_token", "event", "evidence", "artifact", "detail",
                             "detail_digest"),
    "work_parallel_item_review": ("lease_id", "decision", "decision_id", "evidence",
                                  "expected_finalization_version", "expected_review_pin", "findings",
                                  "rework_instructions", "sow_addendum", "qa_verdicts", "evidence_checked",
                                  "rework"),
}


# A tool whose argument has a narrower contract than the shared definition.
# The worker report (_worker_event, work_parallel_receipts._validate_detail):
# ciel-kimbob 2026-12-09, 154 of 211 fork reports sent a file path as artifact
# and 22 sent event "complete"; the schema said neither.
TOOL_OVERRIDES = {
    "work_parallel_report": {
        "event": {"type": "string", "enum": ["question", "completion", "handoff"]},
        "artifact": {"type": "string", "pattern": "^[0-9a-f]{64}$",
                     "description": "completion: only the 64-character lowercase SHA-256 hex digest of the result "
                                    "of actual result-file bytes (report, changed file or saved diff); use the assigned "
                                    "evidence file if specified. git rev-parse HEAD commonly returns a 40-character "
                                    "Git SHA-1 commit ID, not this digest. Do not hash or pad that identifier as content "
                                    "proof. Calculate the actual file SHA-256; put file paths in evidence, along with commit IDs. "
                                    "On format errors, correct artifact and retry the same lease and event, not the same invalid call."},
        "detail": {"type": "object", "description": (
            "completion: {summary, coverage: [{item_id, verified}], verification, reviews: [{checked, conditions, evidence, findings}], review_skip_reason, workspace (omit or null when no worktree is bound)}; "
            "handoff: {done, remaining, blockers, next_step, workspace}; done/remaining/blockers accept "
            "a string or an array of strings. workspace may be a path string, a Git snapshot object or null; "
            "a path alone is kept as an unverified note, not a clean/verified snapshot. "
            "question: {question, blocking_todos, decision_needed, waiting_on and release_hint (optional, together)}. "
            "A workflow item uses the report format in its assignment.")},
    },
}


def schemas():
    descriptions = {
        "work_discovery_pickup": "Register caller-verified external open search items by priority/latest, with durable dedup and cooldown; never approves execution. Requires source, scope, results. Each result: source,item_id,priority,created_at,title,link,status,scope.",
        "work_parallel_status": "Show Work 병렬 실행 settings, device capacity and this conversation's leases. Read before changing limits.",
        "work_parallel_configure": "On the user's natural-language request, persist Work 병렬 실행 limits (concurrent fork sessions per priority, launch rate) or pause. This never limits registering or queueing Work items. Pass changes and expected_version from work_parallel_status. Does not approve a plan.",
        "work_parallel_run": "Dispatch an approved Work item: the packaged host starts the fork itself and returns the started lease/agent. You do not call the Agent tool or supply a name for this dispatch. Requires item_id, priority, role and expected_version. Codex is unsupported until its native adapter passes capability tests.",
        "work_parallel_event": "Coordinator lifecycle and authenticated host observations for Work forks. Main in Claude can request recover_submitted_review with the exact lease_id; the local host verifies native termination before publishing review. To answer/resume an existing parked question, use event=recover_parked_worker, lease_id, generation and detail_digest from its current question receipt, plus evidence containing main's answer (1-2000 chars). If you verified the recorded wait on this item is resolved, pass clear_wait=true and expected_board_version from fork_diagnose with your answer. Without evidence only a verified cleared board wait may resume. The owning Claude host checks approval, waits, capacity and the exact original fork; no replacement is launched. delivered means message delivery only, not verified execution. Main may take an unbound reservation in its own conversation with event=ledger_takeover, the exact lease_id and a reason (1–400 chars); it becomes a main takeover, so no fork is dispatched for the item, and main_takeover_release returns the item to dispatch. For an existing fork use main_takeover instead. Neither operation grants plan approval. Use event=fork_diagnose with the exact lease_id to get the next recovery event. Its native_status is unknown_stale when the last native observation is older than 30 s; native_seen_age_seconds says how old. Do not report a fork as running from a stale observation. For recover_ended_fork pass that lease_id, the returned expected_version, and a reason. This transfers the unfinished item to main without changing approval or waits. Workers report through work_parallel_report.",
        "work_parallel_report": "Worker-only question/completion/handoff report. Requires the exact lease_id and one-use worker_token. Completion needs artifact+evidence; handoff needs a host-stored detail_digest. A question that waits outside the original fork must use detail.waiting_on (one normalized line, max 120) with detail.release_hint {condition, lookup} where lookup is the read-only task/message/file/CI/deadline evidence to verify. Pairless or malformed question_wait is refused before parking; never pass item_id, answer, approval, or execution authorization. A plain question may omit the release pair; external instruction is not approval. A successful report releases the fork slot; no session_id or host token.",
        "work_parallel_item_review": "Main-session only decision for a bounded pending completed item. Requires lease_id, decision (approve|rework), evidence and expected_finalization_version. decision_id is optional; when omitted it is review:<lease_id>:<decision>, so a retried identical decision stays idempotent. The host authenticates main; workers and forks are denied. Rework returns a host dispatch intent and never exposes a worker token to main. decision=close applies only to an idle submitted result with no review or stranded record: it ends the lease unreviewed, keeps its workspace and never changes the board. With decision=rework, sow_addendum may name a separate SOW addendum document for the rework fork; the original item SOW stays as is.",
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
        schema = {"type": "object", "properties": {
            field: copy.deepcopy(TOOL_OVERRIDES.get(name, {}).get(field, FIELDS[field])) for field in TOOL_FIELDS[name]}}
        if name == "work_parallel_report":
            from .work_wait_check_contract import release_hint_schema
            schema["properties"]["detail"]["properties"] = {
                "summary": {"type": "string"},
                "coverage": {"type": "array", "items": {"type": "object"}},
                "verification": {"type": "string"},
                "reviews": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "checked": {"type": "string"},
                            "conditions": {"type": "string"},
                            "evidence": {"type": "string"},
                            "findings": {"type": "string"},
                        },
                        "required": ["checked", "conditions", "evidence", "findings"],
                    },
                },
                "review_skip_reason": {"type": "string", "maxLength": 400},
                "waiting_on": {"type": "string", "minLength": 1, "maxLength": 120},
                "release_hint": release_hint_schema(),
            }
            schema["properties"]["detail"]["additionalProperties"] = True
            schema["required"] = ["lease_id", "worker_token", "event"]
        elif name == "work_parallel_item_review":
            # decision_id is derived when absent (review_decision_id); requiring
            # it made the router drop every call that followed the review text.
            schema["required"] = ["lease_id", "decision", "evidence",
                                  "expected_finalization_version"]
            from .work_parallel_finalization import EVIDENCE_LIMIT
            schema["properties"]["evidence"] = {"type": "string", "maxLength": EVIDENCE_LIMIT}
        schemas.append({"name": name, "description": descriptions[name], "inputSchema": schema})
    return schemas
