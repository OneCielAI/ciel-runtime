"""The ``sow`` field of a Work node: bounds and normalization only.

A leaf module, so the plan tree can normalize the field without importing
``work_sow`` (which itself uses the plan tree).
"""
from __future__ import annotations

from typing import Any

MAX_PATH = 1024
MAX_WAIVER = 1000


def normalize(raw: Any) -> dict[str, Any] | None:
    """A node's ``sow`` field; anything malformed is dropped, never refused."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {}
    path = raw.get("path")
    if isinstance(path, str) and path.strip() and len(path) <= MAX_PATH and "\x00" not in path:
        out["path"] = path.strip()
    waiver = raw.get("waiver")
    if isinstance(waiver, str) and waiver.strip():
        out["waiver"] = waiver.strip()[:MAX_WAIVER]
    if raw.get("expected") is True:
        out["expected"] = True
    return out or None
