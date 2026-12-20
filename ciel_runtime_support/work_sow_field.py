"""The ``sow`` field of a Work node: bounds and normalization only.

A Work item may carry a Statement of Work reference, usually the path of the
SOW document main wrote from the template. It is free text: the runtime never
checks its form (user 2026-12-19: "sow의 형식을 강제하는게아니고.. 제안만
해주는거지"). A leaf module, so the plan tree can normalize the field without
importing ``work_sow``.
"""
from __future__ import annotations

from typing import Any

MAX_SOW = 1024


def text(raw: Any) -> str:
    """The SOW reference a tool or REST field carries; '' means none. Never refuses."""
    if isinstance(raw, dict):
        # A board written by the 2026-12-18 build stored {path, waiver, expected}.
        raw = raw.get("path")
    if not isinstance(raw, str):
        return ""
    return raw.replace("\x00", "").strip()[:MAX_SOW]


def normalize(raw: Any) -> dict[str, Any] | None:
    """A node's stored ``sow`` field: ``{"path": text}``, or None when empty."""
    value = text(raw)
    return {"path": value} if value else None
