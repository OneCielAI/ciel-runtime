"""Gate checker settings and receipt identity.

The checker itself is ``work_gate_policy`` (when a round is due) and
``work_gate_cycle`` (observations, main's instructions, rounds and report
pages). This module holds its stored settings, which are separate from side
intake (user 2026-12-04): ``work_gate_check.enabled`` turns automatic rounds on
or off, ``work_gate_check.minutes`` is the inactivity interval (default 10, user
2026-11-19; 0 turns automatic rounds off). An operator's run ignores both.
"""
from __future__ import annotations

from typing import Any, Mapping

DEFAULT_MINUTES = 10
RANGE = (1, 1440)
KEY = "work_gate_check_minutes"
ENABLED_KEY = "work_gate_check_enabled"
# The menu row that runs the gate checker once (an operation, not a setting).
RUN_KEY = "work_gate_check_run"
# Every gate checker round is one side receipt keyed gate-check:round:<round id>.
EVENT_PREFIX = "gate-check:"


def enabled(config: Mapping[str, Any]) -> bool:
    return (config.get("work_gate_check") or {}).get("enabled", True) is True


def is_gate_receipt(row: Mapping[str, Any] | None) -> bool:
    return ((row or {}).get("route") or {}).get("source_kind") == "gate_check" and str(
        (row or {}).get("event_key") or "").startswith(EVENT_PREFIX)


def minutes(config: Mapping[str, Any]) -> int:
    """The stored interval; 0 turns automatic rounds off."""
    value = (config.get("work_gate_check") or {}).get(
        "minutes", config.get("work_idle_reminder_minutes", DEFAULT_MINUTES))
    return value if type(value) is int and (value == 0 or RANGE[0] <= value <= RANGE[1]) else DEFAULT_MINUTES


def set_minutes(config: dict[str, Any], raw: str) -> None:
    token = str(raw or "").strip().lower()
    if token in ("", "default", "reset"):
        value = DEFAULT_MINUTES
    elif token in ("off", "0"):
        value = 0
    else:
        try:
            value = int(token)
        except ValueError:
            raise ValueError(f"gate check interval must be off or {RANGE[0]}-{RANGE[1]} minutes") from None
        if not RANGE[0] <= value <= RANGE[1]:
            raise ValueError(f"gate check interval must be off or {RANGE[0]}-{RANGE[1]} minutes")
    # One stored setting. Explicit writes migrate the legacy idle alias; a
    # read gives an existing canonical value precedence without rewriting it.
    config.pop("work_idle_reminder_minutes", None)
    stored = dict(config.get("work_gate_check") or {})
    if value == DEFAULT_MINUTES:
        stored.pop("minutes", None)
    else:
        stored["minutes"] = value
    if stored:
        config["work_gate_check"] = stored
    else:
        config.pop("work_gate_check", None)


__all__ = ["DEFAULT_MINUTES", "ENABLED_KEY", "EVENT_PREFIX", "KEY", "RANGE", "RUN_KEY", "enabled",
           "is_gate_receipt", "minutes", "set_minutes"]
