---
type: fix
title: Prevent infinite Stop-hook and review-wake loops on rework-limit-exhausted pending reviews
description: Marks rework-limit-exhausted pending review rows in backend projection and stops ciel-work Stop/wake/reminder loops without auto-approving or deleting the pending review.
tags:
  - work-parallel
  - main-review
  - stop-hook
  - rework-limit
timestamp: "2026-12-02T02:55:00Z"
---

# Root Cause

- Andy `n3244` (`353d1ea71a275a9bd22d77398f4a60a1`, `rework=2/2`) failed verification (`Q14`), so main refused to approve it while `work_parallel_item_review(decision="rework")` refused with `rework limit reached (2/2); result remains pending review`.
- `work_parallel_mcp.py:project()` did not expose rework-limit exhaustion on the pending review row, and `register.js:refusedParallelReviews` only suppressed Stop for `(mainTurnEpoch, expected_finalization_version)`.
- Every new main turn or unrelated review version bump (e.g. `5433` → `5448` → `5457`) re-fired the Stop block on the same unchanged `review_pin`, verified in Andy's live transcript (`02:32:33Z`, `02:32:59Z`).

# Fix (`11b2608`)

1. `ciel_runtime_support/work_parallel_mcp.py`: in `project()`, for each undecided review row (`decision is None`), evaluate `rework_admission(...)` with `_rework_grant(...)` and set `rework_limit_reached: True` when `code == "rework_limit"`. Raising `max_rework` or granting rework immediately clears the flag on the next read.
2. `ciel_runtime_support/work_http_controller.py`: forward `rework_limit_reached: True` in `_public_reviews` while keeping `state: "pending"` and `review_pin` unchanged.
3. `ciel_runtime_support/claude_mods/ciel-work/hooks/register.js`: preserve `rework_limit_reached` in `parallelReviewView`, track persistent `rework limit reached` refusals by `review_pin`, skip Stop blocks/review wakes/20-minute reminders for exhausted rows (emitting at most one non-blocking notice per `(lease_id, pin)`), and continue blocking Stop normally for other pending reviews.
