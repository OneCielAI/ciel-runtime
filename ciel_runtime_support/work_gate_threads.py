"""Walkie thread bindings of Work nodes (Andy 2026-11-18).

Per session the router keeps, outside the board (so no approval scope digest
changes), ``nodes``: Work node id -> thread key (conversation + root), recorded
when a side decision creates or updates that node from a Walkie event. The
thread comes from the host's own classification of the event
(side_reply_connector.source_read), never from the model.

A side claim of a Walkie thread event lists the nodes bound to that thread and
the ones bound to its other threads (``source_bindings``), which scope the
side actor's candidate items. The file and its store key keep their original
gate-threads names, so stored bindings stay readable.
"""
from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping

MESSAGE_ID = re.compile(r"^[1-9]\d{0,17}$")
MAX_NODES = 5000


def _path(state_dir: Path, identity: str) -> Path:
    return Path(state_dir) / "sessions" / sha256(identity.encode()).hexdigest()[:24] / "gate-threads.json"


def thread_key(conversation_id: str, root_id: str) -> str:
    return str(conversation_id) + "|" + str(root_id)


def _sqlite_location(path: Path) -> tuple[Path, str]:
    return path.parent.parent.parent / "work-state.db", path.parent.name


def migrate_storage(state_dir: Path, scope_hash: str, *, writers_quiesced: bool = False) -> dict[str, Any]:
    from .work_sqlite_store import migrate_json_document
    path = Path(state_dir) / "sessions" / scope_hash / "gate-threads.json"
    db = Path(state_dir) / "work-state.db"
    result = migrate_json_document(db, "gate_threads", scope_hash, path, lambda: _read(path),
                                   writers_quiesced=writers_quiesced, authority_key="gate_threads:" + scope_hash)
    return result


def _read(path: Path) -> dict[str, Any]:
    from .work_sqlite_store import is_sqlite_authoritative, read_document
    db, scope = _sqlite_location(path)
    if is_sqlite_authoritative(db, "gate_threads:" + scope):
        value = read_document(db, "gate_threads", scope) or {}
    else:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            value = None
    if not isinstance(value, dict):
        value = {}
    return {"nodes": value.get("nodes") if isinstance(value.get("nodes"), dict) else {}}


def _write(path: Path, value: dict[str, Any]) -> None:
    rows = value["nodes"]
    if len(rows) > MAX_NODES:
        # Oldest first by insertion order: dicts keep it.
        for key in list(rows)[: len(rows) - MAX_NODES]:
            rows.pop(key, None)
    from .work_sqlite_store import is_sqlite_authoritative, save_document
    db, scope = _sqlite_location(path)
    if is_sqlite_authoritative(db, "gate_threads:" + scope):
        save_document(db, "gate_threads", scope, value)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _change(state_dir: Path, identity: str, apply) -> Any:
    from .channel_message_repository import exclusive_file_lock
    path = _path(state_dir, identity)
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(path):
        value = _read(path)
        result = apply(value)
        _write(path, value)
        return result


def record_event(state_dir: Path, identity: str, source: Mapping[str, Any] | None, result: Mapping[str, Any] | None) -> None:
    """A committed side event of one Walkie thread: bind the Work node the
    decision created or updated to that thread."""
    if not isinstance(source, Mapping) or source.get("classification") != "thread":
        return
    conversation, root = source.get("conversation_id"), source.get("root_id")
    if not isinstance(conversation, str) or not MESSAGE_ID.fullmatch(str(root or "")):
        return
    item = (result or {}).get("item_id") if (result or {}).get("action") in ("create", "update") else None
    if not isinstance(item, str) or not 0 < len(item) <= 200:
        return
    key = thread_key(conversation, root)

    def apply(value):
        value["nodes"].pop(item, None)
        value["nodes"][item] = key
    _change(state_dir, identity, apply)


def bind(state_dir: Path, identity: str, node_id: str, conversation_id: str, root_id: str) -> None:
    """Bind a node to a thread directly (fixtures and migrations)."""
    record_event(state_dir, identity, {"classification": "thread", "conversation_id": conversation_id,
                                       "root_id": root_id}, {"action": "update", "item_id": node_id})


def source_bindings(state_dir: Path, identity: str, source: Mapping[str, Any]) -> dict[str, list[str]]:
    """Scope local candidates by the exact conversation and thread pair."""
    bindings = _read(_path(state_dir, identity))["nodes"]
    key = thread_key(source['conversation_id'], source['root_id'])
    prefix = source['conversation_id'] + '|'
    return {"matches": [node for node, bound in bindings.items() if bound == key],
            "excluded": [node for node, bound in bindings.items() if isinstance(bound, str) and bound != key
                         and (bound.startswith(prefix) or bound.endswith('|' + source['root_id']))]}


__all__ = ["bind", "record_event", "source_bindings", "thread_key"]
