"""Storage request errors shared by diagnostics and storage authorities."""
from __future__ import annotations

from .work_plan_tree import WorkPlanError


class StorageRequestError(WorkPlanError):
    """A refused storage request, before the requested state change."""
