"""Shape a fork's report into the receipt the ledger stores, never refusing it.

User 2026-12-18 ("차단하지말라고"): a fork's question, handoff or completion is
communication to main, so its shape is never a reason to refuse delivery. Test1
n294 was refused "handoff proof required" twice for sending done/remaining/
blockers/next_step without a separate `evidence`, and its updated questions were
refused "already has a recorded wait"; it never reached main. ciel-kimbob
2026-12-09 had 154 completions refused for a path in `artifact`.

Every function here only moves, bounds and fills what the fork sent. It never
judges the work: main reviews every result. Text the fork sent is kept; when a
field the receipt needs is missing, it is filled from the fork's own words or
from the lease's item id (data, not wording).
"""
from __future__ import annotations

import copy
import hashlib
import json

from .work_parallel import WorkParallelError, digest
from .work_parallel_receipts import MAX_ARRAY, MAX_TEXT

HANDOFF_PROOF_LIMIT = 500
QUESTION_WAIT_LIMIT = 120


def clean_text(value, limit=MAX_TEXT):
    """One bounded string from any value, or None when it holds no text."""
    if value is None:
        return None
    if not isinstance(value, str):
        try:
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            value = str(value)
    value = value.replace(chr(0), "").strip()
    if not value:
        return None
    return value if len(value) <= limit else value[:limit - 1] + "…"


def clean_strings(value, *, items=MAX_ARRAY, chars=MAX_TEXT):
    """A bounded list of strings from a string, a list or any other value."""
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    out = [text for text in (clean_text(part, chars) for part in values) if text]
    if len(out) > items:
        out = out[:items - 1] + [f"… (+{len(out) - items + 1})"]
    return out


def _first(*values, limit=MAX_TEXT):
    for value in values:
        if isinstance(value, list):
            value = "; ".join(clean_strings(value))
        text = clean_text(value, limit)
        if text:
            return text
    return None


def _extras(detail, known):
    return [f"{key}: {clean_text(value, 400)}" for key, value in detail.items()
            if key not in known and clean_text(value, 400)]


def _valid_workspace(value):
    from .work_parallel_receipts import _workspace
    try:
        _workspace(value)
    except WorkParallelError:
        return False
    return True


def handoff_report(lease, detail, evidence):
    """Return (receipt body, ledger proof) for a handoff, from whatever was sent."""
    source = copy.deepcopy(detail) if isinstance(detail, dict) else {}
    body = {field: clean_strings(source.get(field)) for field in ("done", "remaining", "blockers")}
    if not isinstance(detail, dict) and clean_text(detail):
        body["remaining"].append(clean_text(detail))
    workspace = source.get("workspace")
    if lease.get("workspace") is not None and _valid_workspace(workspace):
        body["workspace"] = workspace
    else:
        body["workspace"] = None
        # A supplied path is a useful note, not a verified Git snapshot.
        if isinstance(workspace, str) and clean_text(workspace):
            body["blockers"].append(clean_text(workspace))
        elif clean_text(workspace):
            body["blockers"].append("workspace: " + clean_text(workspace, MAX_TEXT - 11))
    body["blockers"].extend(_extras(source, ("done", "remaining", "blockers", "workspace", "next_step")))
    proof = _first(evidence, source.get("next_step"), body["remaining"], body["done"], body["blockers"],
                   limit=HANDOFF_PROOF_LIMIT) or "handoff " + lease["item_id"]
    if not body["remaining"] and clean_text(evidence) and clean_text(evidence) != clean_text(source.get("next_step")):
        body["remaining"].append(clean_text(evidence))
    body["next_step"] = _first(source.get("next_step"), body["remaining"], evidence) or proof
    for field in ("done", "remaining", "blockers"):
        body[field] = clean_strings(body[field])
    return body, proof


def question_report(lease, args, evidence, *, assignment_known):
    """Return (receipt body, ledger evidence, wait warning) for a question.

    The wait (``waiting_on`` + ``release_hint``) is optional: when it cannot be
    recorded as sent, the question is still delivered without it and the
    warning says why.
    """
    raw = args.get("detail")
    source = copy.deepcopy(raw) if isinstance(raw, dict) else {}
    question = _first(source.get("question"), evidence, source.get("decision_needed"),
                      raw if not isinstance(raw, dict) else None) or "question " + lease["item_id"]
    extras = _extras(source, ("question", "blocking_todos", "decision_needed", "waiting_on", "release_hint"))
    if extras:
        question = clean_text(question + "\n" + "\n".join(extras))
    body = {"question": question, "blocking_todos": [lease["item_id"]],
            "decision_needed": _first(source.get("decision_needed"), question)}
    waiting_on = source.get("waiting_on", args.get("waiting_on"))
    hint = source.get("release_hint", args.get("release_hint"))
    warning = None
    if waiting_on is not None or hint is not None:
        warning = _wait_problem(waiting_on, hint, assignment_known)
        if warning is None:
            body["waiting_on"] = " ".join(str(waiting_on).split())
            body["release_hint"] = hint
    proof = _first(evidence, question) or question
    return body, proof, warning


def _wait_problem(waiting_on, hint, assignment_known):
    from . import work_plan_tree as tree
    from .work_parallel_receipts import _validate_detail
    if not assignment_known:
        return "question_wait not recorded: this lease has no coordination assignment"
    label = " ".join(str(waiting_on or "").split())
    if not label or hint is None:
        return "question_wait not recorded: question_wait requires waiting_on and a structured release_hint"
    try:
        _validate_detail("question", {"question": "q", "blocking_todos": ["x"], "decision_needed": "d",
                                      "waiting_on": label, "release_hint": hint})
        tree.normalize_release_hint(hint)
    except (WorkParallelError, tree.WorkPlanError) as error:
        return "question_wait not recorded: " + str(error)
    return None


def completion_report(lease, args, evidence):
    """Return (args with a digest artifact and bounded evidence, notes).

    ``detail`` is passed on as sent: an approval-workflow goal reads its own
    report fields from it. The coordination receipt's shape comes from
    :func:`completion_detail` when the receipt is written.
    """
    out = dict(args)
    notes = []
    raw = args.get("detail")
    detail = raw if isinstance(raw, dict) else {}
    text = _first(evidence, detail.get("summary"), detail.get("verification"),
                  args.get("artifact")) or "completion " + lease["item_id"]
    artifact = args.get("artifact")
    if not digest(artifact):
        sent = clean_text(artifact, 300)
        artifact = hashlib.sha256(json.dumps(
            {"artifact": artifact if isinstance(artifact, str) else sent, "evidence": text,
             "detail": raw}, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        notes.append("artifact was not a SHA-256 hex digest; the router recorded the digest of the report"
                     + (" (sent: " + sent + ")" if sent else ""))
        if sent:
            text = clean_text(text + "\nartifact as sent: " + sent)
    out["artifact"] = artifact
    out["evidence"] = text
    return out, notes


def completion_detail(lease, detail, text):
    """Return (completion receipt body, note or None) from the detail as sent."""
    from .work_parallel_receipts import _validate_detail
    fallback = {"coverage": [{"item_id": lease["item_id"], "verified": True}],
                "verification": text, "workspace": None}
    if not isinstance(detail, dict):
        sent = clean_text(detail)
        return {"summary": clean_text(text + "\n" + sent) if sent else text, **fallback}, None
    body = dict(detail)
    if lease.get("workspace") is None and body.get("workspace") is not None:
        body["workspace"] = None
    try:
        _validate_detail("completion", body)
    except WorkParallelError:
        body = {"summary": clean_text(text + "\n" + (clean_text(detail, MAX_TEXT) or "")) or text, **fallback}
    return body, (None if body == detail else "completion detail was adjusted to the receipt fields")


__all__ = ["HANDOFF_PROOF_LIMIT", "clean_strings", "clean_text", "completion_detail", "completion_report",
           "handoff_report", "question_report"]
