"""Statement of Work (SOW) documents for Work items (user 2026-12-18).

Main writes a SOW for a new Work item before handing it to a fork: overview,
goals and non-goals, scope and constraints, the concrete implementation plan
(down to the files it changes), the QA verification methods the fork runs in
full, acceptance criteria, risks, deliverables. Each SOW lives in its own
folder, ``<SOW folder>/<id> <title>/``; the SOW folder is a setting
(``work_sow_dir``, default ``<workspace root>/SOW``). The fork's QA report and
main's review are written next to it, so the review follows the SOW.

Guidance only. The user, while this was built: "sow가 지금은 강제사항이나
논리게이트가 되어서는 안돼 … 차단게이트가되어서는 안댐". A missing SOW never
holds a dispatch, a report or a review: main is reminded (``work_sow_reminder``)
and a simple task can be waived with a reason. Items created before this
feature carry no SOW expectation and get no reminder. Every file write here is
best effort and never fails the Work call that triggered it.
"""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

DIR_KEY = "work_sow_dir"
REMINDER_KEY = "work_sow_reminder"
KEYS = (DIR_KEY, REMINDER_KEY)
CONFIG_SECTION = "work_sow"
DEFAULT_FOLDER = "SOW"
SOW_FILE = "sow.md"
QA_FILE = "qa-report.md"
REVIEW_FILE = "review.md"
LOG_FILE = "log.md"
INDEX_FILE = "index.md"
EVIDENCE_DIR = "evidence"
MAX_PATH = 1024
MAX_WAIVER = 1000
MAX_TITLE_IN_FOLDER = 60
MAX_EVIDENCE_BYTES = 20 * 1024 * 1024
ACTIONS = ("create", "attach", "waive", "clear", "status")
_FOLDER_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


# --- settings -------------------------------------------------------------

def _section(config: Any) -> dict[str, Any]:
    value = (config or {}).get(CONFIG_SECTION) if isinstance(config, dict) else None
    return value if isinstance(value, dict) else {}


def workspace_root() -> Path:
    """The folder the session was launched in (the workspace root)."""
    raw = os.environ.get("CIEL_RUNTIME_LAUNCH_CWD")
    if raw:
        return Path(raw)
    from .runtime_paths import ROUTER_WORKSPACE
    return Path(ROUTER_WORKSPACE) if ROUTER_WORKSPACE else Path.cwd()


def sow_dir(config: Any, root: Path | str | None = None) -> Path:
    """The SOW folder: the configured one, else ``<workspace root>/SOW``."""
    base = Path(root) if root is not None else workspace_root()
    raw = str(_section(config).get("dir") or "").strip()
    if not raw:
        return base / DEFAULT_FOLDER
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    return path if path.is_absolute() else base / path


def reminder(config: Any) -> bool:
    return _section(config).get("reminder", True) is not False


def value(config: Any, key: str) -> Any:
    if key == DIR_KEY:
        return str(_section(config).get("dir") or "")
    if key == REMINDER_KEY:
        return reminder(config)
    raise KeyError(key)


def set_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store one SOW setting; ValueError names what is wrong."""
    section = dict(_section(config))
    if key == DIR_KEY:
        text = raw if isinstance(raw, str) else ""
        if not isinstance(raw, str) or len(text) > 4096 or "\x00" in text:
            raise ValueError("work_sow_dir must be a folder path (empty = <workspace root>/SOW)")
        if text.strip() and text.strip().lower() not in ("default", "reset"):
            section["dir"] = text.strip()
        else:
            section.pop("dir", None)
    elif key == REMINDER_KEY:
        from .work_setting_values import SettingValueError, switch
        try:
            enabled = switch(raw)
        except SettingValueError as error:
            raise ValueError(str(error)) from None
        if enabled is None:
            section.pop("reminder", None)
        else:
            section["reminder"] = enabled
    else:
        raise ValueError("unknown SOW setting: " + str(key))
    if section:
        config[CONFIG_SECTION] = section
    else:
        config.pop(CONFIG_SECTION, None)


# --- the board field ------------------------------------------------------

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


def _nodes(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["id"]: node for node in doc.get("nodes", []) if isinstance(node, dict) and node.get("id")}


def _chain(nodes: dict[str, dict[str, Any]], item_id: str) -> list[dict[str, Any]]:
    chain, seen = [], set()
    current = nodes.get(item_id)
    while isinstance(current, dict) and current["id"] not in seen:
        seen.add(current["id"])
        chain.append(current)
        parent = current.get("parent_id")
        current = nodes.get(parent) if parent is not None else None
    return chain


def effective(doc_or_nodes: dict[str, Any], item_id: str) -> dict[str, Any]:
    """The SOW that covers ``item_id``: its own or its nearest ancestor's.

    ``state`` is attached (a SOW file), waived (a reason), missing (a new item
    without either; a reminder, never a gate) or none (an item from before SOW).
    """
    nodes = _nodes(doc_or_nodes) if "nodes" in doc_or_nodes else doc_or_nodes
    chain = _chain(nodes, item_id)
    for node in chain:
        sow = node.get("sow") or {}
        if sow.get("path"):
            return {"state": "attached", "item_id": node["id"], "path": sow["path"]}
        if sow.get("waiver"):
            return {"state": "waived", "item_id": node["id"], "waiver": sow["waiver"]}
    if any((node.get("sow") or {}).get("expected") for node in chain):
        return {"state": "missing", "item_id": item_id}
    return {"state": "none", "item_id": item_id}


def mark_new(doc: dict[str, Any], node_id: str, config: Any, *, path: Any = None, waiver: Any = None) -> None:
    """A node created now: it is expected to get a SOW, or carries one already."""
    node = _nodes(doc).get(node_id)
    if node is None:
        return
    sow = dict(node.get("sow") or {})
    if reminder(config):
        sow["expected"] = True
    if isinstance(path, str) and path.strip():
        sow["path"] = _checked_path(path)
    if isinstance(waiver, str) and waiver.strip():
        sow["waiver"] = waiver.strip()[:MAX_WAIVER]
    if normalize(sow):
        node["sow"] = normalize(sow)


def mark_from_args(doc: dict[str, Any], node_id: str, config: Any, args: dict[str, Any]) -> None:
    """``mark_new`` with a tool or REST body's ``sow``/``sow_waiver``; MCP, REST,
    web and ctl create items through this one call so their boards stay equal."""
    from .work_plan_tree import WorkPlanError
    try:
        mark_new(doc, node_id, config, path=args.get("sow"), waiver=args.get("sow_waiver"))
    except ValueError as error:
        raise WorkPlanError(str(error)) from None


def missing(doc: dict[str, Any], root_id: str | None = None) -> list[dict[str, str]]:
    """Unfinished leaves under ``root_id`` (or every goal) that lack an expected SOW."""
    nodes = _nodes(doc)
    parents = {node.get("parent_id") for node in nodes.values()}
    rows = []
    for node in nodes.values():
        if node["id"] in parents or node.get("status") == "done":
            continue
        chain = _chain(nodes, node["id"])
        if root_id is not None and chain[-1]["id"] != root_id:
            continue
        state = effective(nodes, node["id"])
        if state["state"] == "missing":
            rows.append({"item_id": node["id"], "title": str(node.get("title") or "")[:120]})
    return rows


def _checked_path(path: str) -> str:
    text = path.strip()
    if not text or len(text) > MAX_PATH or "\x00" in text:
        raise ValueError("SOW path must be a file path of at most 1024 characters")
    return text


# --- files ----------------------------------------------------------------

def folder_name(item_id: str, title: str) -> str:
    """``<id> <title>`` with characters Windows refuses replaced; bounded length."""
    clean = " ".join(_FOLDER_BAD.sub(" ", str(title or "")).split())[:MAX_TITLE_IN_FOLDER].rstrip(" .")
    head = " ".join(_FOLDER_BAD.sub(" ", str(item_id)).split()).rstrip(" .") or "item"
    return (head + " " + clean).strip() if clean else head


def _now_iso(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if now is None else now))


def _render(state_dir: Path | None, name: str, **values: Any) -> str:
    from .work_workflow_prompts import render
    return render(state_dir, name, **values)[0]


def _log(folder: Path, line: str, now: float | None = None) -> None:
    """``log.md`` (OKF reserved file): ISO-dated entries, newest first."""
    path = folder / LOG_FILE
    entry = f"- {_now_iso(now)[:10]} {_now_iso(now)[11:19]}Z {line}"
    try:
        existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        body = [row for row in existing if row.strip() and not row.startswith("# ")]
        path.write_text("# Log\n\n" + "\n".join([entry, *body]) + "\n", encoding="utf-8")
    except OSError:
        pass


def _index(root: Path) -> None:
    """``index.md`` of the SOW folder (OKF reserved file): one line per SOW."""
    try:
        rows = sorted(child.name for child in root.iterdir() if (child / SOW_FILE).is_file())
        lines = ["# SOW", ""] + [f"- [{name}](./{name.replace(' ', '%20')}/{SOW_FILE})" for name in rows]
        (root / INDEX_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def create(config: Any, doc: dict[str, Any], item_id: str, *, root: Path | str | None = None,
           state_dir: Path | None = None, now: float | None = None) -> dict[str, Any]:
    """Create (or find) the item's SOW folder and template; return its path."""
    nodes = _nodes(doc)
    node = nodes.get(item_id)
    if node is None:
        raise ValueError("unknown Work item: " + str(item_id))
    base = sow_dir(config, root)
    folder = base / folder_name(item_id, node.get("title", ""))
    path = folder / SOW_FILE
    if path.is_file():
        return {"path": str(path), "folder": str(folder), "created": False}
    folder.mkdir(parents=True, exist_ok=True)
    chain = _chain(nodes, item_id)
    children = [child for child in nodes.values() if child.get("parent_id") == item_id]
    steps = "\n".join(f"- S-{index}: {str(child.get('title') or '')[:200]} (Work {child['id']}) — 입력 / 절차 / "
                      f"완료 조건 / 연결 QA:" for index, child in enumerate(children, 1)) or \
        "- S-1: 입력 / 절차 / 완료 조건 / 연결 QA:"
    text = _render(state_dir, "sow_template",
                   sow_id="SOW-" + item_id, item_id=item_id,
                   title=str(node.get("title") or "").replace("\n", " ")[:300],
                   goal_title=str(chain[-1].get("title") or "").replace("\n", " ")[:300] if chain else "",
                   created=_now_iso(now), workspace=str(workspace_root() if root is None else root),
                   overview=str(node.get("note") or "").strip() or "(배경 사실, 현재 동작, 왜 하는가)",
                   steps=steps)
    path.write_text(text, encoding="utf-8")
    _log(folder, f"created SOW-{item_id} v1 (draft) for Work {item_id}", now)
    _index(base)
    return {"path": str(path), "folder": str(folder), "created": True}


def _folder_of(sow: dict[str, Any]) -> Path | None:
    path = sow.get("path")
    if not path:
        return None
    folder = Path(path).parent
    return folder if folder.is_dir() else None


def _frontmatter(kind: str, title: str, item_id: str, now: float | None) -> str:
    return (f"---\ntype: {kind}\ntitle: {title}\nitem_id: {item_id}\ntimestamp: {_now_iso(now)}\n---\n"
            f"# {title}\n")


def _cell(value: Any, limit: int = 300) -> str:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    return " ".join(text.replace("|", "\\|").split())[:limit]


def _evidence_paths(row: dict[str, Any]) -> list[str]:
    raw = row.get("evidence_files", row.get("evidence"))
    values = raw if isinstance(raw, list) else [raw]
    out = []
    for value in values:
        if isinstance(value, dict):
            value = value.get("path")
        if isinstance(value, str) and value.strip() and len(value) <= MAX_PATH:
            out.append(value.strip())
    return out[:16]


def _copy_evidence(paths: list[str], workspace: Path | None, target: Path) -> list[str]:
    notes = []
    for raw in paths:
        source = Path(raw)
        if not source.is_absolute() and workspace is not None:
            source = workspace / source
        try:
            if not source.is_file():
                notes.append(f"{raw}: not found")
                continue
            if source.stat().st_size > MAX_EVIDENCE_BYTES:
                notes.append(f"{raw}: over 20 MiB, left in place")
                continue
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / source.name)
            notes.append(f"{raw} → {EVIDENCE_DIR}/{target.name}/{source.name}")
        except OSError as error:
            notes.append(f"{raw}: {type(error).__name__}")
    return notes


def write_qa_report(doc: dict[str, Any], lease: dict[str, Any], args: dict[str, Any],
                    *, now: float | None = None) -> str | None:
    """Append the fork's completion (QA results first) to the item's qa-report.md."""
    sow = effective(doc, lease["item_id"])
    folder = _folder_of(sow) if sow["state"] == "attached" else None
    if folder is None:
        return None
    detail = args.get("detail") if isinstance(args.get("detail"), dict) else {}
    results = detail.get("qa_results") if isinstance(detail.get("qa_results"), list) else []
    workspace = (lease.get("workspace") or {}).get("path") if isinstance(lease.get("workspace"), dict) else None
    lease8 = str(lease.get("id") or "")[:8]
    lines = [f"\n## {_now_iso(now)} · lease {lease8} · Work {lease['item_id']}", "",
             "**보고 요약:** " + _cell(detail.get("summary") or args.get("evidence"), 2000), ""]
    if results:
        lines += ["| QA | 결과 | 실행 명령·방법 | 실제 결과 | 증거 |", "|---|---|---|---|---|"]
        copies = []
        for row in results[:100]:
            row = row if isinstance(row, dict) else {"id": "", "actual": row}
            paths = _evidence_paths(row)
            lines.append("| " + " | ".join(_cell(row.get(key), limit) for key, limit in (
                ("id", 20), ("status", 20), ("command", 300), ("actual", 400))) + " | "
                + _cell(", ".join(paths), 400) + " |")
            copies += _copy_evidence(paths, Path(workspace) if workspace else None,
                                     folder / EVIDENCE_DIR / lease8)
        if copies:
            lines += ["", "증거 복사:", *("- " + note for note in copies)]
    else:
        lines += ["QA별 결과(detail.qa_results)가 보고에 없습니다. 메인은 SOW의 QA 검증 방법을 기준으로 "
                  "포크의 증거를 직접 확인합니다."]
    path = folder / QA_FILE
    try:
        head = "" if path.exists() else _frontmatter("sow-qa-report", "QA report " + lease["item_id"],
                                                     lease["item_id"], now)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(head + "\n".join(lines) + "\n")
    except OSError:
        return None
    _log(folder, f"QA report from lease {lease8} ({len(results)} QA rows)", now)
    return str(path)


def write_review(doc: dict[str, Any], item_id: str, lease_id: str, args: dict[str, Any],
                 result: dict[str, Any], *, now: float | None = None) -> str | None:
    """Append main's review decision to the item's review.md."""
    sow = effective(doc, item_id)
    folder = _folder_of(sow) if sow["state"] == "attached" else None
    if folder is None:
        return None
    decision = str(result.get("decision") or args.get("decision") or "")
    lines = [f"\n## {_now_iso(now)} · {decision} · lease {str(lease_id)[:8]}", "",
             "**근거:** " + _cell(args.get("evidence"), 2000)]
    verdicts = args.get("qa_verdicts") if isinstance(args.get("qa_verdicts"), list) else []
    if verdicts:
        lines += ["", "| QA | 판정 | 메모 |", "|---|---|---|"]
        lines += ["| " + " | ".join(_cell((row if isinstance(row, dict) else {}).get(key), limit)
                                    for key, limit in (("id", 20), ("verdict", 20), ("note", 400))) + " |"
                  for row in verdicts[:100]]
    packet = args.get("rework") if isinstance(args.get("rework"), dict) else None
    if packet:
        lines += ["", "**재작업 요청:**"] + [f"- {key}: {_cell(packet.get(key), 600)}"
                                         for key in ("failed_qa", "observed", "fix", "evidence_required")
                                         if packet.get(key)]
    path = folder / REVIEW_FILE
    try:
        head = "" if path.exists() else _frontmatter("sow-review", "Review " + item_id, item_id, now)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(head + "\n".join(lines) + "\n")
    except OSError:
        return None
    _log(folder, f"review {decision} for lease {str(lease_id)[:8]}", now)
    return str(path)


# --- the work_sow tool ----------------------------------------------------

def schema() -> dict[str, Any]:
    from .work_texts import TEXTS
    return {
        "name": "work_sow",
        "description": TEXTS["sow_tool_description"],
        "inputSchema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "item_id": {"type": "string", "description": "The Work item (goal or step) the SOW covers."},
            "path": {"type": "string", "description": "attach: an existing SOW file."},
            "reason": {"type": "string", "description": "waive: why this simple task needs no SOW."},
            "root_id": {"type": "string", "description": "status: one goal; omit for every goal."},
            "expected_version": {"type": "integer", "minimum": 0},
        }, "required": ["action"]},
    }


def tool(args: dict[str, Any], store: Any, config: Any, expected: int | None, *,
         state_dir: Path | None = None) -> dict[str, Any]:
    """create | attach | waive | clear | status. Never changes dispatch."""
    from .work_plan_tree import WorkPlanError, resolve_item_id
    action = args.get("action")
    if action not in ACTIONS:
        raise WorkPlanError("action must be one of " + ", ".join(ACTIONS))
    current = store.read()
    if action == "status":
        root_id = args.get("root_id")
        rows = []
        nodes = _nodes(current)
        for node in nodes.values():
            if root_id and _chain(nodes, node["id"])[-1]["id"] != resolve_item_id(current, root_id):
                continue
            if node.get("sow") or node.get("parent_id") is None:
                rows.append({"item_id": node["id"], "title": str(node.get("title") or "")[:120],
                             **effective(nodes, node["id"])})
        result = {"sow_dir": str(sow_dir(config)), "reminder": reminder(config), "items": rows[:200],
                  "missing": missing(current, resolve_item_id(current, root_id) if root_id else None)[:200]}
        if args.get("item_id"):
            # One item's effective SOW, inherited from its nearest ancestor.
            item = resolve_item_id(current, args.get("item_id"))
            if item not in nodes:
                raise WorkPlanError("unknown Work item: " + str(args.get("item_id")))
            result["item"] = effective(nodes, item)
        return result
    item_id = resolve_item_id(current, args.get("item_id"))
    if not isinstance(item_id, str) or item_id not in _nodes(current):
        raise WorkPlanError("unknown Work item: " + str(args.get("item_id")))
    created = None
    if action == "create":
        try:
            created = create(config, current, item_id, state_dir=state_dir)
        except OSError as error:
            raise WorkPlanError(f"SOW folder could not be written ({type(error).__name__}: {error}); "
                                "set work_sow_dir to a writable folder or attach an existing file") from None
    if action == "attach":
        try:
            path = _checked_path(str(args.get("path") or ""))
        except ValueError as error:
            raise WorkPlanError(str(error)) from None
    if action == "waive" and not str(args.get("reason") or "").strip():
        raise WorkPlanError("waive needs a reason (why this simple task needs no SOW)")

    def mutate(doc: dict[str, Any]) -> dict[str, Any]:
        node = _nodes(doc)[item_id]
        sow = dict(node.get("sow") or {})
        if action == "create":
            sow["path"] = created["path"]
            sow.pop("waiver", None)
        elif action == "attach":
            sow["path"] = path
            sow.pop("waiver", None)
        elif action == "waive":
            sow["waiver"] = str(args.get("reason")).strip()[:MAX_WAIVER]
            sow.pop("path", None)
        else:
            sow.pop("path", None)
            sow.pop("waiver", None)
        cleaned = normalize(sow)
        if cleaned:
            node["sow"] = cleaned
        else:
            node.pop("sow", None)
        return effective(doc, item_id)

    doc, state = store.transaction(mutate, expected_version=expected)
    out = {"item_id": item_id, **state, "version": doc.get("version", 0)}
    if created is not None:
        out.update(folder=created["folder"], created=created["created"])
        from .work_texts import TEXTS
        out["next"] = TEXTS["sow_created_next"]
    return out


__all__ = ["ACTIONS", "DIR_KEY", "KEYS", "REMINDER_KEY", "create", "effective", "folder_name", "mark_new",
           "missing", "normalize", "reminder", "schema", "set_value", "sow_dir", "tool", "value",
           "write_qa_report", "write_review"]
