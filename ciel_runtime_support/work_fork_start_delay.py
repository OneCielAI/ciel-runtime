"""Per-priority start delay of a dispatched Work fork.

User requirement 2026-12-10: a fork that was dispatched and activated (its
slot reserved) does not start at once; it waits its priority's delay and then
starts. Defaults: P0 0 s (immediate), P1 1 min, P2 3 min, P3 5 min, P4 7 min,
P5 9 min. The delays are Work settings of the workspace (config.json
``work_parallel_start_delays``), changed from the settings menu, the web
Settings tab (REST settings-update), ``ciel-runtimectl work set`` and the MCP
work_live_settings tool. The router names the delay in every reservation it
returns; the Work host (ciel-work) holds the reservation and starts the native
fork when the delay has passed.
"""
from __future__ import annotations

from typing import Any

PRIORITIES = ("P0", "P1", "P2", "P3", "P4", "P5")
CONFIG_KEY = "work_parallel_start_delays"
KEYS = tuple(f"work_parallel_start_delay_{priority.lower()}" for priority in PRIORITIES)
SLOT = dict(zip(KEYS, PRIORITIES))
DEFAULT_SECONDS = {"P0": 0, "P1": 60, "P2": 180, "P3": 300, "P4": 420, "P5": 540}
MAX_SECONDS = 3600


def delays(config: dict[str, Any] | None) -> dict[str, int]:
    """Every priority's delay in seconds; a missing or invalid value is the default."""
    stored = (config or {}).get(CONFIG_KEY)
    stored = stored if isinstance(stored, dict) else {}
    result = {}
    for priority in PRIORITIES:
        value = stored.get(priority)
        valid = type(value) is int and 0 <= value <= MAX_SECONDS
        result[priority] = value if valid else DEFAULT_SECONDS[priority]
    return result


def seconds(config: dict[str, Any] | None, priority: str) -> int:
    """The delay of one priority; an unknown priority waits nothing."""
    return delays(config).get(priority, 0)


def value(config: dict[str, Any] | None, key: str) -> int:
    return delays(config)[SLOT[key]]


def set_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store one priority's delay; ``default`` restores the built-in value."""
    if key not in SLOT:
        raise ValueError("unknown start delay setting: " + str(key))
    token = str(raw).strip().lower()
    stored = dict(config.get(CONFIG_KEY) or {}) if isinstance(config.get(CONFIG_KEY), dict) else {}
    priority = SLOT[key]
    if token in ("default", "reset"):
        stored.pop(priority, None)
    else:
        try:
            number = int(token, 10)
        except ValueError:
            raise ValueError(f"{key}: enter whole seconds from 0 to {MAX_SECONDS}") from None
        if not 0 <= number <= MAX_SECONDS:
            raise ValueError(f"{key}: enter whole seconds from 0 to {MAX_SECONDS}")
        stored[priority] = number
    if stored:
        config[CONFIG_KEY] = stored
    else:
        config.pop(CONFIG_KEY, None)


def assignment_delay(config: dict[str, Any] | None, assignment: dict[str, Any]) -> int:
    """The delay a reservation result carries: P0 when the launch is effectively P0."""
    priority = "P0" if assignment.get("effective_priority") == "P0" else assignment.get("priority")
    return seconds(config, priority if priority in PRIORITIES else "P0")
