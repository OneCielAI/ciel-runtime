"""Tokens each Work fork used, by responding model, on its Work board item.

User requirement 2026-12-30: whenever a fork reports completion (or a handoff),
the router adds up the token counts already in the fork's transcript and writes
the model names and numbers to the item (SQLite board). No LLM takes part.

One fork can be answered by several models, so every reply is counted under the
model that sent it; tokens of a reply without a model name go to ``unknown``.
``uncounted`` is how many rows or replies could not be counted for sure (broken
row, no token count, no message id), that is, how far the numbers may be off.
The reply that ends the fork's turn comes after its report and is not in them.

The item keeps ``fork_tokens = {lease_id: {"models": {model: {...}}, "uncounted": n}}``.
Counting never holds or refuses a report: a failure is logged and dropped.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

FIELD = "fork_tokens"
UNKNOWN = "unknown"
COUNTS = {"input": "input_tokens", "output": "output_tokens",
          "cache_read": "cache_read_input_tokens", "cache_write": "cache_creation_input_tokens"}


def _number(value: Any) -> int:
    return value if type(value) is int and value > 0 else 0


def count(transcript: Path) -> dict[str, Any]:
    """Token totals by model. A reply is written once per content block under one
    message id, so the rows of an id are one reply and its latest numbers count."""
    replies: dict[Any, dict[str, Any]] = {}
    uncounted = 0
    with Path(transcript).open("rb") as stream:
        for number, line in enumerate(stream):
            try:
                row = json.loads(line)
            except ValueError:
                uncounted += 1
                continue
            message = row.get("message") if isinstance(row, dict) and row.get("type") == "assistant" else None
            # Claude Code writes its own error text as a "<synthetic>" reply: no model call.
            if not isinstance(message, dict) or message.get("model") == "<synthetic>":
                continue
            if not message.get("id"):
                uncounted += 1
            reply = replies.setdefault(message.get("id") or number, {"model": UNKNOWN, "usage": {}})
            reply["model"] = message.get("model") or reply["model"]
            reply["usage"] = message.get("usage") or reply["usage"]
    models: dict[str, dict[str, int]] = {}
    for reply in replies.values():
        if not reply["usage"]:
            uncounted += 1
            continue
        total = models.setdefault(reply["model"], {"replies": 0, **dict.fromkeys(COUNTS, 0)})
        total["replies"] += 1
        for key, name in COUNTS.items():
            total[key] += _number(reply["usage"].get(name))
    return {"models": models, "uncounted": uncounted}


def normalize(value: Any) -> dict[str, Any]:
    """The stored numbers that are well formed; anything else is dropped."""
    rows = {}
    for lease_id, row in (value.items() if isinstance(value, dict) else ()):
        models = row.get("models") if isinstance(row, dict) else None
        if isinstance(models, dict):
            rows[lease_id] = {"models": {model: {key: _number(counts.get(key)) for key in ("replies", *COUNTS)}
                                         for model, counts in models.items() if isinstance(counts, dict)},
                              "uncounted": _number(row.get("uncounted"))}
    return rows


def record(board_store: Any, lease: dict[str, Any], locate: Callable[[dict[str, Any]], Path | None], *,
           log: Callable[[str, str], Any] | None = None) -> bool:
    """Write this fork's totals to its item; a later report of the same fork replaces them.

    ``locate`` finds the fork's transcript (work_fork_api_retry.fork_transcript).
    """
    try:
        transcript = locate(lease)
        if transcript is None or not transcript.is_file():
            return False
        totals = count(transcript)

        def mutate(doc: dict[str, Any]) -> bool:
            node = next((row for row in doc["nodes"] if row["id"] == lease["item_id"]), None)
            if node is None:
                return False
            node[FIELD] = {**normalize(node.get(FIELD)), lease["id"]: totals}
            return True

        return board_store.transaction(mutate, host_fact=True)[1]
    except Exception as error:  # noqa: BLE001 - counting never blocks a report
        if log is not None:
            log("WARN", f"work_fork_tokens_failed item={lease.get('item_id')} error={type(error).__name__}")
        return False
