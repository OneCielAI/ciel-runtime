"""Retention-based cleanup for completed Work item worktrees.

Removes owned worktrees of completed (`done`) Work leases after a configurable
number of days (`work_worktree_retention_days`, default 7, 0 = off).
Conservative by design:
- Never removes active, non-idle, dirty, untracked, or ignored worktrees.
- Never removes a worktree shared with an active lease or rebound to a newer
  generation, or whose board item was reopened.
- Never guesses completion time from creation time; skips items without a
  verified completion timestamp.
- Never deletes the local Git branch, and removes only when that branch holds
  exactly the worktree HEAD, so every commit stays restorable with
  ``git worktree add <path> <branch>``. No per-worktree bundle is written.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Mapping

KEY = "work_worktree_retention_days"
DEFAULT_DAYS = 7
RANGE = (1, 365)
# Git-backed checks per sweep; a retained worktree is not rechecked for a day so
# a fixed head of retained rows cannot starve the rest.
DEFAULT_BATCH_LIMIT = 16
RECHECK_SECONDS = 86400
STATE_FILE = "work-worktree-retention.json"
DIRTY_REASON = "dirty worktree retained, including untracked or ignored files"


def _load_state(cfg_dir: Path) -> dict[str, Any]:
    path = cfg_dir / STATE_FILE
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    retained = loaded.get("retained") if isinstance(loaded, dict) else None
    return {k: v for k, v in (retained or {}).items()
            if isinstance(k, str) and isinstance(v, dict) and type(v.get("checked_at")) in (int, float)}


def _save_state(cfg_dir: Path, retained: dict[str, Any]) -> None:
    from .durable_json_file import save
    save(cfg_dir / STATE_FILE, {"schema": 1, "retained": retained})


def _branch_keeps_head(repo: str, branch: str, head: str) -> None:
    """The removal keeps the local branch; it must hold exactly the worktree HEAD.

    A full-history bundle per worktree was measured at the size of the whole
    repository (Andy's Walkie repository: about 185 MiB, 1,402 Work worktrees),
    so retention relies on the retained branch instead of a bundle copy.
    """
    from .work_parallel_workspace import trusted_roots
    from .worktree_cleanup import _git
    if _git(Path(repo), "rev-parse", "--verify", "refs/heads/" + branch + "^{commit}",
            trust=trusted_roots(Path(repo))) != head:
        raise ValueError("local branch does not hold the worktree HEAD; worktree retained")


def _dirty(path: str) -> bool:
    """The exact status probe cleanup_worktree applies before removal."""
    from .work_parallel_workspace import trusted_roots
    from .worktree_cleanup import _git
    return bool(_git(Path(path), "status", "--porcelain", "--untracked-files=all", "--ignored",
                     trust=trusted_roots(Path(path))))


def retention_days(config: Mapping[str, Any] | None) -> int:
    """Stored retention window in days; 0 disables automatic completed worktree cleanup."""
    value = (config or {}).get(KEY, DEFAULT_DAYS)
    if type(value) is int and (value == 0 or RANGE[0] <= value <= RANGE[1]):
        return value
    return DEFAULT_DAYS


def set_retention_days(config: dict[str, Any], raw: Any) -> int:
    token = str("" if raw is None else raw).strip().lower()
    if token in ("", "default", "reset"):
        value = DEFAULT_DAYS
    elif token in ("off", "0"):
        value = 0
    else:
        try:
            value = int(token)
        except ValueError:
            raise ValueError(
                f"completed worktree retention must be off (0) or {RANGE[0]}-{RANGE[1]} days"
            ) from None
        if not RANGE[0] <= value <= RANGE[1]:
            raise ValueError(
                f"completed worktree retention must be off (0) or {RANGE[0]}-{RANGE[1]} days"
            )
    if value == DEFAULT_DAYS:
        config.pop(KEY, None)
    else:
        config[KEY] = value
    return value


def _resolved_or_none(raw: Any) -> Path | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return Path(raw).resolve()
    except OSError:
        return None


def _board_item_info(state_dir: Path | None, scope: str, item_id: str,
                     cache: dict[str, dict[str, Any] | None]) -> tuple[bool, float | None]:
    """Return (reopened, completed_at) from the session board when readable."""
    if state_dir is None or not scope or not item_id:
        return False, None
    if scope not in cache:
        try:
            from .work_plan_store import session_work_plan_store
            cache[scope] = session_work_plan_store(state_dir, scope).read_snapshot()
        except (OSError, ValueError):
            cache[scope] = None
    board = cache[scope]
    if not isinstance(board, dict):
        return False, None
    for node in board.get("nodes", []):
        if node.get("id") == item_id:
            if node.get("status") != "done":
                return True, None
            stamp = node.get("completed_at")
            if type(stamp) in (int, float) and stamp > 0:
                return False, float(stamp)
            return False, None
    return False, None


def _verified_completion_time(lease_id: str, reviews: Mapping[str, Any],
                              board_completed_at: float | None,
                              archived_at: float | None) -> float | None:
    review = reviews.get(lease_id)
    if isinstance(review, dict) and review.get("state") == "finalized":
        updated = review.get("updated_at")
        if type(updated) in (int, float) and updated > 0:
            return float(updated)
    if board_completed_at is not None and board_completed_at > 0:
        return float(board_completed_at)
    if archived_at is not None and type(archived_at) in (int, float) and archived_at > 0:
        return float(archived_at)
    return None


def _load_workspace_config(state_dir: Path | None, config_dir: Path | None = None) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    for root in (config_dir, state_dir):
        if root is None:
            continue
        path = Path(root) / "config.json"
        if not path.is_file():
            continue
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                merged.update(loaded)
        except (OSError, ValueError):
            continue
    return merged


def sweep_completed_worktrees(
    state_dir: Path | str | None,
    config_dir: Path | str,
    *,
    config: Mapping[str, Any] | None = None,
    dry_run: bool = True,
    now: float | None = None,
    limit: int = DEFAULT_BATCH_LIMIT,
) -> dict[str, Any]:
    """Preview or remove verified clean worktrees of completed Work leases past N days."""
    effective_config = (
        _load_workspace_config(Path(state_dir) if state_dir is not None else None, Path(config_dir))
        if config is None
        else config
    )
    days = retention_days(effective_config)
    result: dict[str, Any] = {
        "enabled": days > 0,
        "retention_days": days,
        "dry_run": dry_run,
        "candidates": [],
        "removed": [],
        "retained": [],
        "errors": [],
    }
    if days <= 0 or limit <= 0:
        return result

    from .work_parallel import ACTIVE_STATES, WorkParallelStore
    from .work_parallel_finalization import finalization_store
    from .work_parallel_sqlite import sqlite_path_for
    from .work_parallel_workspace import WorkspaceError, observe, remove

    cfg_dir = Path(config_dir).resolve()
    from .work_ledger_location import ledger_path
    ledger_json = ledger_path(cfg_dir)
    if not ledger_json.exists() and not sqlite_path_for(ledger_json).exists():
        return result

    stamp = time.time() if now is None else float(now)
    cutoff_seconds = days * 86400
    store = WorkParallelStore(ledger_json)
    try:
        doc = store.read()
    except (OSError, ValueError) as exc:
        result["errors"].append({"stage": "ledger_read", "reason": str(exc)})
        return result

    leases = doc.get("leases") or {}
    active_paths: set[Path] = set()
    for lease in leases.values():
        if lease.get("state") in ACTIVE_STATES or lease.get("slot") is True:
            resolved = _resolved_or_none((lease.get("workspace") or {}).get("path"))
            if resolved is not None:
                active_paths.add(resolved)

    reviews: dict[str, Any] = {}
    try:
        fin = finalization_store(store)
        reviews = (fin.read() or {}).get("reviews") or {}
    except (OSError, ValueError):
        reviews = {}

    entries: list[tuple[dict[str, Any], float | None]] = []
    seen_ids: set[str] = set()
    for lease_id, lease in leases.items():
        if lease.get("state") == "done" and lease.get("slot") is False and isinstance(lease.get("workspace"), dict):
            entries.append((lease, None))
            seen_ids.add(lease_id)

    if sqlite_path_for(store.path).exists():
        try:
            for row in store.archived_leases_in_state("done", limit=500):
                lease = row.get("lease")
                if (isinstance(lease, dict) and lease.get("id") not in seen_ids
                        and lease.get("state") == "done" and lease.get("slot") is False
                        and isinstance(lease.get("workspace"), dict)):
                    entries.append((lease, row.get("archived_at")))
                    seen_ids.add(lease["id"])
        except (OSError, ValueError) as exc:
            # Live leases are still swept; the unread archive is reported, not hidden.
            result["errors"].append({"stage": "archive_read", "reason": str(exc)})

    state_root = Path(state_dir).resolve() if state_dir is not None else None
    board_cache: dict[str, dict[str, Any] | None] = {}
    processed = 0
    cached = _load_state(cfg_dir)
    fresh_cache: dict[str, Any] = {}

    def retain(lease_id: str, path: str, reason: str) -> None:
        result["retained"].append({"lease_id": lease_id, "path": path, "reason": reason})
        fresh_cache[lease_id] = {"checked_at": stamp, "reason": reason}

    # Oldest lease first, so a backlog larger than one sweep drains in a stable order.
    entries.sort(key=lambda row: float(row[0].get("created_at") or 0))
    for lease, archived_at in entries:
        lease_id = str(lease.get("id") or "")
        prior = cached.get(lease_id)
        if prior is not None and stamp - float(prior["checked_at"]) < RECHECK_SECONDS:
            # Retained within the last day: report it without another git pass.
            result["retained"].append({"lease_id": lease_id,
                                       "path": str((lease.get("workspace") or {}).get("path") or ""),
                                       "reason": prior.get("reason", ""), "cached": True})
            fresh_cache[lease_id] = prior
            continue
        if processed >= limit:
            result["deferred"] = result.get("deferred", 0) + 1
            continue
        binding = lease.get("workspace") or {}
        repo = binding.get("repo")
        target = _resolved_or_none(binding.get("path"))
        if not isinstance(repo, str) or not repo.strip() or target is None:
            continue
        if not target.exists():
            continue
        if target in active_paths:
            result["retained"].append({"lease_id": lease_id, "path": str(target), "reason": "shared_with_active_lease"})
            continue
        reopened, board_completed_at = _board_item_info(
            state_root, str(lease.get("scope") or ""), str(lease.get("item_id") or ""), board_cache)
        if reopened:
            result["retained"].append({"lease_id": lease_id, "path": str(target), "reason": "item_reopened"})
            continue
        completed_at = _verified_completion_time(lease_id, reviews, board_completed_at, archived_at)
        if completed_at is None:
            result["retained"].append({"lease_id": lease_id, "path": str(target), "reason": "completion_time_unknown"})
            continue
        age_seconds = stamp - completed_at
        if age_seconds < cutoff_seconds:
            continue

        processed += 1
        try:
            observed = observe(repo, lease_id, config_dir=cfg_dir)
        except WorkspaceError as exc:
            message = str(exc)
            if "preparation/removal incomplete" in message or "owned path unavailable" in message:
                continue
            retain(lease_id, str(target), message)
            continue

        if observed.get("status") != "ready":
            continue
        try:
            if _dirty(observed["path"]):
                retain(lease_id, observed["path"], DIRTY_REASON)
                continue
        except ValueError as exc:
            retain(lease_id, observed["path"], str(exc))
            continue

        summary = {
            "lease_id": lease_id,
            "item_id": lease.get("item_id"),
            "path": observed["path"],
            "branch": observed["branch"],
            "head": observed["head"],
            "completed_at": completed_at,
            "age_days": round(age_seconds / 86400.0, 2),
        }
        if dry_run:
            result["candidates"].append(summary)
            continue

        try:
            removal = remove(
                repo,
                lease_id,
                host_id=lease.get("host_id"),
                active=False,
                idle_proof=lease.get("idle_proof"),
                expected_head=observed["head"],
                approved_target=observed["path"],
                remote_ref="refs/heads/" + observed["branch"],
                config_dir=cfg_dir,
                preserve=lambda head, _repo=repo, _branch=observed["branch"]: _branch_keeps_head(_repo, _branch, head),
            )
        except WorkspaceError as exc:
            retain(lease_id, observed["path"], str(exc))
            continue

        result["removed"].append({**summary, "status": removal.get("status", "removed")})

    if not dry_run:
        # Only rows still present are kept, so the state file stays bounded.
        try:
            _save_state(cfg_dir, fresh_cache)
        except OSError as exc:
            result["errors"].append({"stage": "state_write", "reason": str(exc)})
    return result
