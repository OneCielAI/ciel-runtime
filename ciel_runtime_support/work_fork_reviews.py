"""How many times a Work fork reviews its own result before it reports completion.

User requirement 2026-12-29: the fork session reviews its own result a set
number of times before it submits it to main (since 2026-12-31 per priority:
P0-P2 once, P3-P5 five times; the older single setting applies to every priority). This is
the one exception to "a report is never refused for its shape" (2026-12-18,
work_parallel_report_shape): a completion with fewer review records than the
setting is returned to the fork and its lease keeps running.

It is never a dead end (same instruction: every enforcement ships with a way
around it, so the flow neither breaks nor stops):

- the fork submits with ``detail.review_skip_reason`` and main sees the reason;
- after MAX_RETURNS returns of one lease the next completion is taken as it is,
  marked for main, so a model that cannot fill the field is not held forever;
- questions and handoffs are never held;
- main sets the number to 0 or takes the item over.

The router counts records; it does not judge them. Main reviews every result,
and how to review a given piece of work is written by main in its SOW.

A review record is one object of ``detail.reviews``:
``{checked, conditions, evidence, findings}``. ``conditions`` is what this round
varied (input, data, account, order, environment). The same test under the same
conditions can only give the same result (user 2026-12-29), so a round with the
conditions of an earlier one is not counted. The records reach main inside the completion
receipt's ``verification`` text: the receipt's own fields stay as they are,
because routers of an earlier build refuse a stored receipt with an unknown one.

The number is a Work setting of the workspace (config.json
``work_fork_review_min``), changed from the settings menu, the web Settings tab
(REST settings-update), ``ciel-runtimectl work set`` and the MCP
work_live_settings tool. It applies to the next completion report unless main pinned review_min to this lease.
"""
from __future__ import annotations

import threading
from typing import Any

from .work_parallel import FORK_REVIEW_MAXIMUM as MAXIMUM, FORK_REVIEW_MINIMUM as MINIMUM
from .work_parallel_receipts import MAX_TEXT
from .work_parallel_report_shape import clean_strings, clean_text

KEY = "work_fork_review_min"
DEFAULT = 3  # user 2026-12-30
FIELDS = ("checked", "conditions", "evidence", "findings")
# Space the records may take of the receipt's verification text.
RECORDS_LIMIT = MAX_TEXT // 2
SKIP_FIELD = "review_skip_reason"
SKIP_LIMIT = 400
# Returns of one lease before its next completion is taken as it is. Counted in
# this process: a router restart only starts the count again.
MAX_RETURNS = 3
_returns: dict[str, int] = {}
_lock = threading.Lock()


def valid(value: Any) -> bool:
    return type(value) is int and MINIMUM <= value <= MAXIMUM


PRIORITIES = ("P0", "P1", "P2", "P3", "P4", "P5")
PRIORITY_KEYS = tuple(f"{KEY}_{p.lower()}" for p in PRIORITIES)
SLOT = dict(zip(PRIORITY_KEYS, PRIORITIES))
CONFIG_KEY = "work_fork_review_mins"
# user 2026-12-31: P0-P2 forks review once, P3-P5 forks five times.
PRIORITY_DEFAULTS = {"P0": 1, "P1": 1, "P2": 1, "P3": 5, "P4": 5, "P5": 5}


def priority_of(lease: dict[str, Any] | None, p0: bool = False) -> str:
    if p0 or (lease or {}).get("effective_priority") == "P0":
        return "P0"
    value = (lease or {}).get("priority")
    return value if value in PRIORITIES else "P1"


def minimum(config: dict[str, Any] | None, lease: dict[str, Any] | None = None, p0: bool = False) -> int:
    """The required number for this fork.

    Order: the fork's own ``review_min``; the priority's setting; the older
    single setting ``work_fork_review_min`` (every priority, when someone set
    it); the priority's default.
    """
    own = (lease or {}).get("review_min")
    if valid(own):
        return own
    return for_priority(config, priority_of(lease, p0))


def for_priority(config: dict[str, Any] | None, priority: str) -> int:
    stored = (config or {}).get(CONFIG_KEY)
    value = stored.get(priority) if isinstance(stored, dict) else None
    if valid(value):
        return value
    legacy = (config or {}).get(KEY)
    return legacy if valid(legacy) else PRIORITY_DEFAULTS.get(priority, DEFAULT)


def shared_value(config: dict[str, Any] | None) -> int | str:
    """The all-priorities number, or "" when nobody set one.

    Shown blank, never as some priority's default: applying the row as it stands
    would otherwise store that number for every priority.
    """
    value = (config or {}).get(KEY)
    return value if valid(value) else ""


def priority_value(config: dict[str, Any] | None, key: str) -> int:
    return for_priority(config, SLOT[key])


def set_priority_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store one priority's number; ``default`` restores its built-in value."""
    if key not in SLOT:
        raise ValueError("unknown fork review setting: " + str(key))
    token = str(raw).strip().lower()
    stored = dict(config[CONFIG_KEY]) if isinstance(config.get(CONFIG_KEY), dict) else {}
    if token in ("default", "reset"):
        stored.pop(SLOT[key], None)
    else:
        try:
            number = int(token, 10)
        except ValueError:
            number = None
        if number is None or not MINIMUM <= number <= MAXIMUM:
            raise ValueError(f"{key}: enter a whole number from {MINIMUM} to {MAXIMUM}")
        stored[SLOT[key]] = number
    if stored:
        config[CONFIG_KEY] = stored
    else:
        config.pop(CONFIG_KEY, None)


def set_value(config: dict[str, Any], raw: Any) -> None:
    """Store the number for every priority; empty or ``default`` leaves it to each priority."""
    token = str(raw).strip().lower()
    if token in ("", "default", "reset"):
        config.pop(KEY, None)
        return
    try:
        number = int(token, 10)
    except ValueError:
        number = None
    if number is None or not MINIMUM <= number <= MAXIMUM:
        raise ValueError(f"{KEY}: enter a whole number from {MINIMUM} to {MAXIMUM}")
    config[KEY] = number


def _field(value: Any) -> str:
    return "; ".join(clean_strings(value))


def _conditions(row: dict[str, str]) -> str:
    return " ".join(row["conditions"].casefold().split())


def records(detail: Any) -> tuple[list[dict[str, str]], list[str]]:
    """(complete and distinct review records, what is wrong with the others)."""
    raw = detail.get("reviews") if isinstance(detail, dict) else None
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["reviews must be an array of {checked, conditions, evidence, findings}"]
    good: list[dict[str, str]] = []
    seen: dict[str, int] = {}
    problems = []
    for number, entry in enumerate(raw, 1):
        if not isinstance(entry, dict):
            problems.append(f"review {number} is not an object")
            continue
        row = {field: _field(entry.get(field)) for field in FIELDS}
        missing = [field for field in FIELDS if not row[field]]
        if missing:
            problems.append(f"review {number} has no {', '.join(missing)}")
        elif (same := _conditions(row)) in seen:
            problems.append(f"review {number} has the same conditions as review {seen[same]}")
        else:
            seen[same] = number
            good.append(row)
    return good, problems


def skip_reason(detail: Any) -> str:
    """Why the fork submits without the required reviews, in its own words."""
    return (clean_text(detail.get(SKIP_FIELD), SKIP_LIMIT) or "") if isinstance(detail, dict) else ""


def shortage(detail: Any, required: int) -> str:
    """'' when the completion can be taken, else what to tell the fork."""
    good, problems = records(detail)
    if len(good) >= required or skip_reason(detail):
        return ""
    return (f"completion reviews required: {len(good)} of {required} recorded in detail.reviews"
            + (" (" + "; ".join(problems[:10]) + ")" if problems else "")
            + "; this completion was not recorded and the lease is still running. "
            f"To submit without more reviews, add detail.{SKIP_FIELD} with the reason.")


def returned(lease_id: str) -> bool:
    """Count one return of this lease; False once it was returned often enough."""
    with _lock:
        count = _returns.get(lease_id, 0)
        if count >= MAX_RETURNS:
            return False
        _returns[lease_id] = count + 1
        while len(_returns) > 400:
            _returns.pop(next(iter(_returns)))
        return True


def settled(lease_id: str) -> None:
    """The lease submitted: its count is no longer needed."""
    with _lock:
        _returns.pop(lease_id, None)


def take(detail: Any, required: int = 0) -> tuple[Any, str]:
    """(the detail without its review fields, what main is told about them)."""
    source = detail if isinstance(detail, dict) else {}
    rest = ({key: value for key, value in detail.items() if key not in ("reviews", SKIP_FIELD)}
            if isinstance(detail, dict) else detail)
    good, _ = records(source)
    reason = skip_reason(source)
    if not good and not reason and not required and "reviews" not in source:
        return rest, ""
    head = f"Self-reviews before submission: {len(good)}"
    if len(good) < required:
        head += f" of {required} required"
        head += f"; the fork submitted without the rest: {reason}" if reason else (
            f"; taken as it is after {MAX_RETURNS} returns")
    elif reason:
        head += f"; note: {reason}"
    if not good:
        sent = clean_text(source.get("reviews"), RECORDS_LIMIT - len(head) - 1) if source.get("reviews") else None
        return rest, head + ("\n" + sent if sent else "")
    share = (RECORDS_LIMIT - len(head)) // len(good) - 1
    lines = [clean_text(f"{number}. checked: {row['checked']} | conditions: {row['conditions']} | findings: {row['findings']} | "
                        f"evidence: {row['evidence']}", share) for number, row in enumerate(good, 1)]
    return rest, "\n".join([head, *lines])


def with_records(detail: Any, text: str) -> Any:
    """The receipt body with the review records added to its verification text."""
    if not text or not isinstance(detail, dict):
        return detail
    sent = clean_text(detail.get("verification"), MAX_TEXT - len(text) - 1)
    return {**detail, "verification": sent + "\n" + text if sent else text}


__all__ = ["DEFAULT", "KEY", "MAXIMUM", "MAX_RETURNS", "MINIMUM", "SKIP_FIELD", "minimum", "records", "returned",
           "set_value", "settled", "shortage", "skip_reason", "take", "with_records"]
