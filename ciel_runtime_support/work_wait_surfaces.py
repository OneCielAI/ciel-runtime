"""One privacy-safe wait-boost projection shared by all four product surfaces."""
from __future__ import annotations

import copy
from typing import Any, Mapping

SAFE_FIELDS = (
    "eligible", "ordinary_allowed", "behavior", "reason", "item_id", "title",
    "root_id", "priority", "mixed_version_best_effort",
    "mixed_version_warning",
)


def project_wait_status(value: Mapping[str, Any]) -> dict[str, Any]:
    if type(value) is not dict:
        raise ValueError("wait status must be an object")
    projected = {name: copy.deepcopy(value.get(name)) for name in SAFE_FIELDS}
    if type(projected["eligible"]) is not bool:
        projected["eligible"] = False
    if type(projected["ordinary_allowed"]) is not bool:
        projected["ordinary_allowed"] = False
    if type(projected["mixed_version_best_effort"]) is not bool:
        projected["mixed_version_best_effort"] = False
    for name in ("behavior", "reason", "item_id", "title", "root_id", "priority", "mixed_version_warning"):
        field_value = projected[name]
        if field_value is not None and type(field_value) is not str:
            projected[name] = None
        elif type(field_value) is str:
            projected[name] = field_value[:500]
    if value.get('unavailable') is True:
        from .work_guard_diagnostics import UNAVAILABLE_CAUSES, diagnose_exception
        # Build the public warning from the fixed unavailable contract, never
        # forward arbitrary nested diagnostics from a caller-provided mapping.
        diagnostic = diagnose_exception(ValueError(), unavailable=True)
        safe_diagnostic = diagnostic.to_dict()
        cause = value.get('cause')
        if isinstance(cause, str) and cause in UNAVAILABLE_CAUSES:
            safe_diagnostic['observed']['cause'] = cause
        projected['unavailable'] = True
        projected['cause'] = safe_diagnostic['observed']['cause']
        projected['diagnostic'] = safe_diagnostic
        projected['recovery_tools'] = list(diagnostic.recovery_tools)
    return projected


def menu_projection(value):
    return project_wait_status(value)


def web_projection(value):
    return project_wait_status(value)


def rest_projection(value):
    return project_wait_status(value)


def ctl_projection(value):
    return project_wait_status(value)
