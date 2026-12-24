"""Keep Work on an authenticated native parked-session continuation, never latest."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from .channel_message_repository import exclusive_file_lock
from .claude_session_handoff import session_records, _live_key, _cwd
from .work_plan_tree import WorkPlanError

WORK_PLAN_FILE_NAME = "work-plan.json"

IDENTITY = re.compile(r"(?:claude|codex):[A-Za-z0-9_-]{1,200}\Z")
# Claude Code ends the original transcript of a backgrounded conversation with
# {"type": "continued-in", "continuedInSessionId": <copy>}.
_TRAILER_BYTES = 256 * 1024
_TRAILERS: dict[str, tuple[tuple[int, int], str | None]] = {}
_PREVIOUS_TTL = 30.0
_PREVIOUS: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def _path(root: Path, identity: str) -> Path:
    return root / "work-sessions" / hashlib.sha256(identity.encode()).hexdigest() / WORK_PLAN_FILE_NAME


def _board_exists(path: Path, factory=None) -> bool:
    if factory is not None:
        store = factory(path)
        return store.exists() if hasattr(store, 'exists') else path.is_file()
    resolved = Path(path).resolve()
    if resolved.parent.parent.name == 'work-sessions':
        db, scope = resolved.parent.parent.parent / 'work-state.db', resolved.parent.name
    else:
        db, scope = resolved.parent / 'work-state.db', resolved.name
    from .work_sqlite_store import has_document, is_sqlite_authoritative
    if is_sqlite_authoritative(db, 'board:' + scope):
        return has_document(db, 'boards', scope)
    return resolved.is_file()


def _alias(path: Path, identity: str) -> str | None:
    marker = path.with_name("work-lineage.json")
    from . import work_state_documents as documents
    root = path.parent.parent.parent
    if documents.enabled(root, 'work_lineage'):
        value = documents.read(root, 'work_lineage', identity, marker)
        if value is None:
            return None
    else:
        try:
            if marker.is_symlink() or marker.stat().st_size > 4096:
                raise WorkPlanError("Work continuation mapping is invalid")
            value = json.loads(marker.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise WorkPlanError("Work continuation mapping is unreadable") from exc
    target = value.get("canonical") if isinstance(value, dict) else None
    if (not isinstance(value, dict) or value.get("session") != identity or not isinstance(target, str)
            or not IDENTITY.fullmatch(target) or not target.startswith("claude:")
            or target == identity or value.get("authority") != "native-parked-handoff"):
        raise WorkPlanError("Work continuation mapping is invalid")
    return target


def _canonical(root: Path, identity: str) -> str:
    seen = set()
    for _ in range(8):
        if identity in seen:
            raise WorkPlanError("Work continuation mapping contains a cycle")
        seen.add(identity)
        target = _alias(_path(root, identity), identity)
        if not target:
            return identity
        identity = target
    raise WorkPlanError("Work continuation mapping exceeds the chain limit")


def lineage_scopes(root: Path, identity: str) -> frozenset[str]:
    """Every conversation identity that continues the same Work board as ``identity``.

    The board's canonical identity, ``identity`` itself, and every identity
    whose authenticated native-parked continuation marker resolves to the same
    canonical identity. A marker is trusted only in its own session's folder
    (the digest of its ``session``) with the native-parked authority; anything
    unreadable or invalid continues no board this one can prove. Read-only.
    """
    canonical = _canonical(root, identity)
    found = {canonical, identity}
    for session, target in lineage_mappings(root):
        try:
            if target == canonical or _canonical(root, target) == canonical:
                found.add(session)
        except WorkPlanError:
            continue
    return frozenset(found)


def lineage_mappings(root: Path) -> list[tuple[str, str]]:
    """Validated authenticated mappings, regardless of the backing store."""
    from . import work_state_documents as documents
    candidates = []
    if documents.enabled(root, 'work_lineage'):
        for scope, value in documents.scopes(root, 'work_lineage'):
            candidates.append((hashlib.sha256(scope.encode()).hexdigest(), value))
    else:
        for marker in (root / 'work-sessions').glob('*/work-lineage.json'):
            try:
                if marker.is_symlink() or marker.stat().st_size > 4096:
                    continue
                value = json.loads(marker.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            candidates.append((marker.parent.name, value))
    result = []
    for digest, value in candidates:
        if not isinstance(value, dict) or value.get('authority') != 'native-parked-handoff':
            continue
        session, target = value.get('session'), value.get('canonical')
        if (isinstance(session, str) and IDENTITY.fullmatch(session)
                and isinstance(target, str) and IDENTITY.fullmatch(target)
                and target.startswith('claude:') and session != target
                and digest == hashlib.sha256(session.encode()).hexdigest()):
            result.append((session, target))
    return result


def migrate_storage(root: Path, *, writers_quiesced: bool = False) -> dict[str, Any]:
    from . import work_state_documents as documents
    sources = []
    for marker in sorted((root / 'work-sessions').glob('*/work-lineage.json')):
        if marker.is_symlink() or marker.stat().st_size > 4096:
            raise WorkPlanError('Work continuation mapping is invalid; original preserved')
        value = json.loads(marker.read_text(encoding='utf-8'))
        session = value.get('session') if isinstance(value, dict) else None
        if (not isinstance(session, str) or not IDENTITY.fullmatch(session)
                or marker.parent.name != hashlib.sha256(session.encode()).hexdigest()):
            raise WorkPlanError('Work continuation mapping identity mismatch; original preserved')
        _alias(marker.with_name(WORK_PLAN_FILE_NAME), session)
        sources.append((session, marker))
    return documents.migrate(root, 'work_lineage', sources, writers_quiesced=writers_quiesced)


def _claude_config() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _transcript(identity: str) -> Path | None:
    """The one saved transcript of this conversation; its folder is its project."""
    if not identity.startswith("claude:") or not IDENTITY.fullmatch(identity):
        return None
    try:
        found = [path for path in (_claude_config() / "projects").glob(f"*/{identity[7:]}.jsonl") if path.is_file()]
    except OSError:
        return None
    return found[0] if len(found) == 1 else None


def _trailer(path: Path) -> str | None:
    """The session a transcript says it was continued in, read once per change."""
    try:
        stat = path.stat()
        key = (stat.st_size, stat.st_mtime_ns)
        cached = _TRAILERS.get(str(path))
        if cached and cached[0] == key:
            return cached[1]
        with path.open("rb") as stream:
            stream.seek(max(0, stat.st_size - _TRAILER_BYTES))
            tail = stream.read()
    except OSError:
        return None
    target = None
    for line in tail.split(b"\n"):
        if b'"continued-in"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        # Only Claude's own top-level record; a quoted one is a nested string.
        if (isinstance(row, dict) and row.get("type") == "continued-in" and row.get("sessionId") == path.stem
                and isinstance(row.get("continuedInSessionId"), str)):
            target = row["continuedInSessionId"]
    _TRAILERS[str(path)] = (key, target)
    return target


def _continued_from(identity: str) -> str | None:
    """The conversation whose transcript names this one as its continuation.

    The live records below exist only while both processes run; this record
    stays, so the copy keeps the board after a restart or an update (Eric
    2026-12-23).
    """
    own = _transcript(identity)
    if own is None:
        return None
    parents = ["claude:" + path.stem for path in own.parent.glob("*.jsonl")
               if path != own and IDENTITY.fullmatch("claude:" + path.stem) and _trailer(path) == identity[7:]]
    if len(parents) > 1:
        raise WorkPlanError("Work continuation has multiple native parents; explicit recovery required")
    return parents[0] if parents else None


def previous_boards(root: Path, identity: str, store_factory: Any, limit: int = 3) -> list[dict[str, Any]]:
    """Other conversations of this workspace whose saved board has open goals.

    Shown beside an empty board as advice; nothing is linked or copied. Board
    folders are named by the identity's digest, so the saved transcripts name
    them (a new conversation may not have a transcript of its own yet).
    """
    held = _PREVIOUS.get((str(root), identity))
    if held and time.monotonic() - held[0] < _PREVIOUS_TTL:
        return held[1]
    rows = []
    try:
        saved = {entry.name for entry in (root / "work-sessions").iterdir() if entry.is_dir()}
        transcripts = list((_claude_config() / "projects").glob("*/*.jsonl")) if saved else []
    except OSError:
        transcripts = []
    for path in transcripts:
        other = "claude:" + path.stem
        if other == identity or not IDENTITY.fullmatch(other):
            continue
        board = _path(root, other)
        if board.parent.name not in saved:
            continue
        try:
            if not _board_exists(board, store_factory):
                continue
            doc = store_factory(board).read_snapshot()
        except (OSError, ValueError, WorkPlanError):
            continue
        goals = sum(1 for node in doc["nodes"] if not node.get("parent_id") and node.get("status") != "done")
        if goals:
            rows.append({"session_id": path.stem, "open_goals": goals, "updated_at": doc.get("updated_at") or 0})
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    _PREVIOUS[(str(root), identity)] = (time.monotonic(), rows[:limit])
    return rows[:limit]


def _continuation_source(root: Path, identity: str, store_factory: Any) -> str | None:
    """The native continuation source of this conversation, if it has one."""
    live = _parent(identity)
    # A copy that already saved its own board is never re-pointed by the
    # transcript record; only the live handoff reports that split.
    if live or not identity.startswith("claude:") or _board_exists(_path(root, identity), store_factory):
        return live
    return _continued_from(identity)


def _parent(identity: str) -> str | None:
    if not identity.startswith("claude:"):
        return None
    directory = _claude_config() / "sessions"
    records = session_records(directory)
    current = [row for row in records if row.get("sessionId") == identity[7:]]
    if len(current) != 1 or current[0].get("kind") != "bg" or not _live_key(directory, current[0]):
        return None
    child = current[0]
    parents = []
    for row in records:
        if row.get("parkedJobId") != child.get("jobId") or row.get("sessionId") == child["sessionId"]:
            continue
        if not IDENTITY.fullmatch("claude:" + str(row.get("sessionId") or "")):
            continue
        if not _live_key(directory, row):
            continue
        job = row.get("parkedJobId")
        candidates = [item for item in records if item.get("kind") == "bg" and item.get("jobId") == job]
        try:
            valid = (len(candidates) == 1 and candidates[0] == child
                     and job in (child["sessionId"], child["sessionId"][:8])
                     and _cwd(row.get("cwd")) and _cwd(child.get("cwd")) == _cwd(row.get("cwd"))
                     and row.get("pidDomain") and child.get("pidDomain") == row.get("pidDomain")
                     and float(child.get("startedAt") or 0) >= float(row.get("startedAt") or 0))
        except (ValueError, TypeError, OverflowError):
            valid = False
        if valid:
            parents.append("claude:" + row["sessionId"])
    if len(set(parents)) > 1:
        raise WorkPlanError("Work continuation has multiple native parents; explicit recovery required")
    return parents[0] if parents else None


def resolve_work_path(root: Path, identity: str, store_factory: Any,
                      ancestors: tuple[str, ...] = ()) -> Path:
    if identity in ancestors or len(ancestors) >= 8:
        raise WorkPlanError("Work native continuation cycle or chain limit")
    canonical = _canonical(root, identity)
    if canonical != identity:
        path = _path(root, canonical)
        if not _board_exists(path, store_factory):
            raise WorkPlanError("Work continuation source is missing; refusing an empty replacement")
        return path
    parent = _continuation_source(root, identity, store_factory)
    if not parent:
        return _path(root, identity)
    source = resolve_work_path(root, parent, store_factory, (*ancestors, identity))
    parent = _canonical(root, parent)
    target = _path(root, identity)
    if not _board_exists(source, store_factory):
        return target
    source_doc = store_factory(source).read_snapshot()
    if not source_doc["nodes"] and not source_doc["version"]:
        return target
    if _board_exists(target, store_factory):
        # A split board may already contain newer work; never guess a merge.
        target_doc = store_factory(target).read_snapshot()
        if target_doc["nodes"] or target_doc["version"]:
            raise WorkPlanError("Work continuation has two saved boards; both preserved, explicit recovery required")
    marker = target.with_name("work-lineage.json")
    from . import work_state_documents as documents
    if documents.enabled(root, 'work_lineage'):
        documents.write(root, 'work_lineage', identity, marker,
                        {'session': identity, 'canonical': parent, 'authority': 'native-parked-handoff'})
        return source
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_name(marker.name + f".{os.getpid()}.{time.time_ns()}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump({"session": identity, "canonical": parent, "authority": "native-parked-handoff"}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, marker)
    finally:
        temporary.unlink(missing_ok=True)
    return source


class WorkSessionStore:
    """Resolve under one workspace lock on every operation, including stale callers."""
    def __init__(self, root: Path, identity: str, *, store_factory: Any, notify: Any, log: Any = None) -> None:
        self.root, self.identity, self.log = root, identity, log
        self.store_factory, self.notify = store_factory, notify
        self.lock = root / "work-sessions" / "lineage"

    def _snapshot_path(self) -> Path:
        canonical = _canonical(self.root, self.identity)
        if canonical != self.identity:
            path = _path(self.root, canonical)
            if not _board_exists(path, self.store_factory):
                raise WorkPlanError("Work continuation source is missing; refusing an empty replacement")
            return path
        if not _continuation_source(self.root, self.identity, self.store_factory):
            return _path(self.root, self.identity)
        # Only first discovery commits a mapping. Ordinary status reads remain lock-free.
        with exclusive_file_lock(self.lock):
            return resolve_work_path(self.root, self.identity, self.store_factory)

    @property
    def path(self) -> Path:
        return self._snapshot_path()

    def lineage_scopes(self) -> frozenset[str]:
        """Identities continuing this board (P0 markers follow them; lineage_scopes)."""
        self._snapshot_path()  # commits a first-discovered continuation mapping
        return lineage_scopes(self.root, self.identity)

    def read(self) -> dict[str, Any]:
        return self.store_factory(self._snapshot_path(), log=self.log).read()

    def read_snapshot(self) -> dict[str, Any]:
        return self.store_factory(self._snapshot_path(), log=self.log).read_snapshot()

    def transaction(self, mutate: Any, *, expected_version: int | None = None,
                    semantic: bool = True, audit_only: bool = False, host_fact: bool = False) -> Any:
        notifications = []
        with exclusive_file_lock(self.lock):
            result = self.store_factory(resolve_work_path(self.root, self.identity, self.store_factory), log=self.log).transaction(
                mutate, expected_version=expected_version, semantic=semantic, audit_only=audit_only,
                host_fact=host_fact, _deferred_notifications=notifications)
        for notification in notifications:
            self.notify(*notification)
        return result

    def expire_completed(self, *, now: float | None = None) -> int:
        from .work_plan_tree import expire_completed
        store = self.store_factory(self.path, log=self.log)
        if not store.exists() or self.path.is_symlink():
            return 0
        _, removed = self.transaction(lambda doc: expire_completed(doc, now=now))
        return removed
