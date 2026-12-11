"""The total of P1–P5 Work forks one session runs at once.

User requirement 2026-12-11: P0 always starts a new fork, without any limit.
P1–P5 keep their own per-priority limits (policy.priority_limits), and one
Work setting caps all of them together. Default 2. Where the cap leaves room
for fewer forks than wait, the higher priority runs first (the scheduler
order: focused items, then P1 → P5, then queue order; work_plan_tree.
runnable_leaves).

The cap is a Work setting of the workspace (config.json
``work_parallel_total_limit``), not a ledger policy field: routers of an
earlier build reading the same ledger refuse any unknown policy field. It is
changed from the settings menu, the web Settings tab (REST settings-update),
``ciel-runtimectl work set`` and the MCP work_live_settings tool, and applies
to the next admission.
"""
from __future__ import annotations

from typing import Any

KEY = "work_parallel_total_limit"
DEFAULT = 2
MINIMUM = 1
# Five priorities at their highest per-priority limit (work_parallel.MAX_PRIORITY_LIMIT).
MAXIMUM = 80


def limit(config: dict[str, Any] | None) -> int:
    """The configured total; a missing or invalid value is the default."""
    value = (config or {}).get(KEY)
    return value if type(value) is int and MINIMUM <= value <= MAXIMUM else DEFAULT


def value(config: dict[str, Any] | None, key: str = KEY) -> int:
    return limit(config)


def set_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store the total; ``default`` restores the built-in value."""
    if key != KEY:
        raise ValueError("unknown total fork setting: " + str(key))
    token = str(raw).strip().lower()
    if token in ("default", "reset"):
        config.pop(KEY, None)
        return
    try:
        number = int(token, 10)
    except ValueError:
        raise ValueError(f"{KEY}: enter a whole number from {MINIMUM} to {MAXIMUM}") from None
    if not MINIMUM <= number <= MAXIMUM:
        raise ValueError(f"{KEY}: enter a whole number from {MINIMUM} to {MAXIMUM}")
    if number == DEFAULT:
        config.pop(KEY, None)
    else:
        config[KEY] = number


def refusal(counts: dict[str, int], total_limit: int | None) -> str:
    """'' while one more P1–P5 fork fits under the total, else the reason.

    ``counts`` are one session's active slots by priority with P0 leases
    excluded (work_parallel.active_by_priority); ``None`` applies no total.
    """
    if total_limit is None:
        return ""
    active = sum(counts.values())
    if active < total_limit:
        return ""
    return f"total P1-P5 fork capacity reached ({active}/{total_limit})"
