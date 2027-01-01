"""Statement of Work references and opt-in new-item presence requirement.

The user (2026-12-19): "우리툴에서는 sow의 형식을 강제하는게아니고.. 제안만
해주는거지. 참조 템플릿처럼" and "에이전트들에겐 설정되어있는 템플릿파일의
경로를 주면서 참고해서 사용하라고만 하면 돼". Work board guidance advises; it
never enforces ("규칙의 강제가 아니라 올바른 방법에 대한 조언").

So the runtime only:

- keeps two settings: the SOW folder (``work_sow_dir``, default
  ``<workspace root>/SOW``) and the template file (``work_sow_template``,
  default ``<SOW folder>/sow-template.md``, written from the managed prompt
  ``sow_template`` and replaced by a newer default while nobody edits it);
- stores an optional ``sow`` reference on an item (``work_plan_set``,
  ``work_node_add``, ``work_node_update``, REST), which its steps inherit;
- tells main and forks where the template and the folder are.

Default optional behavior remains unchanged. Since the explicit 2026-12-20
request, work_sow_requirement=required checks reference presence at new-item
creation only; inherited references count. No document content/format check
or retroactive execution gate is introduced. Template writes are best effort.
"""
from __future__ import annotations

import hashlib
import os
import re
from itertools import islice
from pathlib import Path
from typing import Any

from .work_sow_field import MAX_SOW, normalize, text  # noqa: F401 - re-exported

DIR_KEY = "work_sow_dir"
TEMPLATE_KEY = "work_sow_template"
REQUIREMENT_KEY = "work_sow_requirement"
MINUTES_KEY = "work_sow_minutes"
DEFAULT_MINUTES = 10
KEYS = (DIR_KEY, TEMPLATE_KEY, REQUIREMENT_KEY, MINUTES_KEY)
CONFIG_SECTION = "work_sow"
DEFAULT_FOLDER = "SOW"
DEFAULT_TEMPLATE = "sow-template.md"
_FIELDS = {DIR_KEY: "dir", TEMPLATE_KEY: "template"}
# A written default ends with the SHA-256 of the text above it (LF line ends):
# while they match, nobody edited it and any later version replaces it.
_STAMP = b"<!-- ciel-runtime-default-template sha256:"
# Defaults written before that mark existed, recognised by their digest. Closed
# list: every default written from 2026-12-24 on carries the mark.
_PREVIOUS_DEFAULTS = frozenset({
    "7981234b0f6a9d36aacf3e404f0558bdbeaa9c731a3496a71cdd24807cae16b1",  # 2026-12-18
    "032c22cdd9d64372ffeb39e96c97e30cc94959c625d74d610b0e232765a75d62",  # 2026-12-19
    "9f86fd941c6d988c462378441435b178dc305a8a6816b1191791485020226883",  # 2026-12-22
})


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


def _resolve(raw: str, base: Path) -> Path:
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    return path if path.is_absolute() else base / path


def sow_dir(config: Any, root: Path | str | None = None) -> Path:
    """The SOW folder: the configured one, else ``<workspace root>/SOW``."""
    base = Path(root) if root is not None else workspace_root()
    raw = str(_section(config).get("dir") or "").strip()
    return _resolve(raw, base) if raw else base / DEFAULT_FOLDER


def template_path(config: Any, root: Path | str | None = None) -> Path:
    """The template file: the configured one, else ``<SOW folder>/sow-template.md``."""
    base = Path(root) if root is not None else workspace_root()
    raw = str(_section(config).get("template") or "").strip()
    return _resolve(raw, base) if raw else sow_dir(config, root) / DEFAULT_TEMPLATE


def minutes(config: Any) -> int:
    """Default minutes from the request to work_parallel_run; 0 = unlimited.

    Guidance only, nothing is stopped."""
    stored = _section(config).get("minutes")
    return stored if type(stored) is int and 0 <= stored <= 1440 else DEFAULT_MINUTES


def value(config: Any, key: str) -> str:
    if key == MINUTES_KEY:
        return str(minutes(config))
    if key == REQUIREMENT_KEY:
        return "required" if _section(config).get("requirement") == "required" else "optional"
    if key not in _FIELDS:
        raise KeyError(key)
    return str(_section(config).get(_FIELDS[key]) or "")


def set_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store one SOW setting (a path; empty, ``default`` or ``reset`` clears it)."""
    if key == MINUTES_KEY:
        token = str(raw).strip().lower()
        section = dict(_section(config))
        if token in ("", "default", "reset"):
            section.pop("minutes", None)
        else:
            try:
                number = int(token, 10)
            except ValueError:
                number = -1
            if not 0 <= number <= 1440:
                raise ValueError(key + ": enter whole minutes from 0 to 1440 (0 = unlimited)")
            section["minutes"] = number
        if section:
            config[CONFIG_SECTION] = section
        else:
            config.pop(CONFIG_SECTION, None)
        return
    if key == REQUIREMENT_KEY:
        clean = str(raw).strip().lower()
        if clean in ("", "default", "reset"):
            clean = "optional"
        if clean not in ("optional", "required"):
            raise ValueError(key + " must be optional or required")
        config[CONFIG_SECTION] = {**_section(config), "requirement": clean}
        return
    if key not in _FIELDS:
        raise ValueError("unknown SOW setting: " + str(key))
    if not isinstance(raw, str) or len(raw) > 4096 or "\x00" in raw:
        raise ValueError(key + " must be a path (empty = default)")
    section = dict(_section(config))
    clean = raw.strip()
    if clean and clean.lower() not in ("default", "reset"):
        section[_FIELDS[key]] = clean
    else:
        section.pop(_FIELDS[key], None)
    if section:
        config[CONFIG_SECTION] = section
    else:
        config.pop(CONFIG_SECTION, None)


def enforce_created(config, before, after):
    """Opt-in presence check for newly created items only; inherited refs count.

    No file IO or format validation, no retroactive gate on existing items.
    Call inside the board transaction so a refusal cannot partially save a tree.
    """
    if value(config, REQUIREMENT_KEY) != "required":
        return
    from .work_plan_tree import WorkPlanError
    old = {row["id"] for row in before.get("nodes", [])}
    nodes = {row["id"]: row for row in after.get("nodes", [])}
    for ident, row in nodes.items():
        if ident in old:
            continue
        seen = set()
        while row and row["id"] not in seen:
            seen.add(row["id"])
            if text(row.get("sow")):
                break
            row = nodes.get(row.get("parent_id"))
        else:
            raise WorkPlanError("SOW required for new Work item " + ident
                                + ": pass sow at creation or inherit an ancestor SOW "
                                "(work_sow_requirement=required)")


# --- what agents are told -------------------------------------------------

def ensure_template(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> Path:
    """The template file agents are pointed to.

    The default location gets the managed ``sow_template`` text when the file is
    missing or is an unchanged earlier default; a configured path is the person's
    own file and is never written. Best effort: a failed write still returns the path.
    """
    _write_default(config, state_dir, root, create=True)
    return template_path(config, root)


def upgrade_template(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> bool:
    """Replace an unchanged default template with the current one; never creates a file.

    Run at router start, so an installed version's template reaches the
    workspace without waiting for Work to be used. True when it was rewritten.
    """
    try:
        return _write_default(config, state_dir, root, create=False)
    except Exception:  # noqa: BLE001 - a reference file never stops router start
        return False


def _write_default(config: Any, state_dir: Path | None, root: Path | str | None, *, create: bool) -> bool:
    if str(_section(config).get("template") or "").strip():
        return False
    path = template_path(config, root)
    try:
        held = None
        if path.is_file():
            if path.stat().st_size > 65536:
                return False
            held = path.read_bytes().replace(b"\r\n", b"\n")
            if not _unchanged_default(held):
                return False
        elif not create:
            return False
        from .work_workflow_prompts import effective
        content = _stamped(effective(state_dir, "sow_template").encode("utf-8"))
        if content == held:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.decode("utf-8"), encoding="utf-8")
    except OSError:
        return False
    return True


def _stamped(body: bytes) -> bytes:
    """A default template with its own digest, which marks it as not edited."""
    return body + _STAMP + hashlib.sha256(body).hexdigest().encode("ascii") + b" -->\n"


def _unchanged_default(data: bytes) -> bool:
    body, found, mark = data.rpartition(_STAMP)
    if found:
        return mark == hashlib.sha256(body).hexdigest().encode("ascii") + b" -->\n"
    return hashlib.sha256(data).hexdigest() in _PREVIOUS_DEFAULTS


def context(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> dict[str, str]:
    """Where the SOW template and folder are (the fork's assignment names the template)."""
    return {"template": str(ensure_template(config, state_dir, root)), "dir": str(sow_dir(config, root)),
            "minutes": str(minutes(config))}


def guidance(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> str:
    """Main's advice naming the template file and the SOW folder (managed prompt ``sow_guidance``)."""
    where = context(config, state_dir, root)
    from .work_workflow_prompts import render
    limit = where["minutes"]
    time = render(state_dir, "sow_time_unlimited" if limit == "0" else "sow_time_limit", minutes=limit)[0]
    # ``minutes`` stays for a sow_guidance someone saved with that placeholder.
    return render(state_dir, "sow_guidance", template=where["template"], dir=where["dir"], time=time, minutes=limit)[0]


# --- what a fork will receive ---------------------------------------------

_MAX_NAMED, _MAX_DOCS = 12, 200


def briefing_advice(config: Any, state_dir: Path | None, doc: dict[str, Any], scope: str,
                    root: Path | str | None = None) -> str:
    """Advice for main about what forks under ``scope`` will receive; '' when nothing is missing.

    A fork gets its item's note and the SOW attached to the item or an ancestor.
    This names unfinished steps that have neither, and SOW documents written for
    these items that no item references. Advice only: nothing is attached,
    refused or held.
    """
    nodes = {row["id"]: row for row in doc.get("nodes", [])}
    if scope not in nodes:
        return ""
    children: dict[str, list[str]] = {}
    for row in nodes.values():
        children.setdefault(row.get("parent_id") or "", []).append(row["id"])

    subtree, waiting = [], [scope]
    while waiting:
        ident = waiting.pop()
        subtree.append(ident)
        waiting.extend(reversed(children.get(ident, [])))
    bare = [ident for ident in subtree
            if not children.get(ident) and nodes[ident].get("status") != "done"
            and not str(nodes[ident].get("note") or "").strip()
            and not any(text(row.get("sow")) for row in _chain(nodes, ident))]
    related = {ident for ident in [*subtree, *(row["id"] for row in _chain(nodes, scope))]
               if nodes[ident].get("status") != "done" and not text(nodes[ident].get("sow"))}
    unlinked = _unlinked_documents(config, doc, related, root)
    from .work_workflow_prompts import render
    advice = ""
    if bare:
        names = ", ".join(bare[:_MAX_NAMED]) + (" …" if len(bare) > _MAX_NAMED else "")
        advice += "\n" + render(state_dir, "work_briefing_gaps", count=len(bare), items=names)[0]
    if unlinked:
        links = "; ".join(ident + " <- " + path for ident, path in unlinked[:_MAX_NAMED])
        advice += "\n" + render(state_dir, "work_sow_unlinked", links=links)[0]
    return advice


def _chain(nodes: dict[str, Any], ident: str) -> list[dict[str, Any]]:
    """The item and its ancestors, the item first."""
    rows: list[dict[str, Any]] = []
    while ident in nodes and nodes[ident] not in rows:
        rows.append(nodes[ident])
        ident = nodes[ident].get("parent_id") or ""
    return rows


def candidate_documents(config: Any, doc: dict[str, Any], item_id: str, root: Path | str | None = None) -> list[str]:
    """SOW documents written for this item (or an ancestor) that nobody attached.

    Sent with a fork's assignment when the item has no attached SOW, so a
    document main wrote and did not attach still reaches the fork; the fork
    judges whether it is about its item. Nothing is attached to the board.
    """
    rows = _chain({row["id"]: row for row in doc.get("nodes", [])}, item_id)
    if any(text(row.get("sow")) for row in rows):
        return []
    found = _unlinked_documents(config, doc, {row["id"] for row in rows}, root)
    return list(dict.fromkeys(path for _, path in found))[:5]


_MAX_BODY = 20000


def fork_document(config: Any, path_text: str, root: Path | str | None = None) -> dict[str, Any] | None:
    """The SOW text to put in a fork's prompt: {path, text, truncated}, or None.

    Only Markdown or text files inside the workspace or the SOW folder are read;
    any other reference reaches the fork as a path, which it opens under its own
    file permissions.
    """
    base = Path(root) if root is not None else workspace_root()
    try:
        path = _resolve(path_text, base).resolve()
        inside = any(path.is_relative_to(folder.resolve()) for folder in (base, sow_dir(config, root)))
        if not inside or path.suffix.lower() not in (".md", ".markdown", ".txt") or not path.is_file():
            return None
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BODY * 4 + 1)
    except (OSError, ValueError, RuntimeError):
        return None
    body = raw.decode("utf-8", "replace").lstrip("\ufeff").replace("\r\n", "\n")
    if not body.strip():
        return None
    return {"path": str(path), "text": body[:_MAX_BODY], "truncated": len(body) > _MAX_BODY}


def _unlinked_documents(config: Any, doc: dict[str, Any], wanted: set[str],
                        root: Path | str | None = None) -> list[tuple[str, str]]:
    """(item id, path) of SOW documents whose ``item_id`` names a wanted item and nothing references."""
    if not wanted:
        return []
    base = Path(root) if root is not None else workspace_root()

    def key(path: Path) -> str:
        return os.path.normcase(os.path.abspath(path))

    linked = {key(_resolve(text(row.get("sow")), base)) for row in doc.get("nodes", []) if text(row.get("sow"))}
    linked.add(key(template_path(config, root)))
    found = []
    try:
        for path in islice(sorted(sow_dir(config, root).rglob("*.md")), _MAX_DOCS):
            if key(path) in linked or not path.is_file():
                continue
            with path.open("rb") as handle:
                head = handle.read(2048).decode("utf-8", "replace")
            item = re.search(r"(?m)^item_id:[ \t]*(.+?)[ \t\r]*$", head)
            if item is None or not re.search(r"(?m)^type:[ \t]*sow[ \t\r]*$", head):
                continue
            found.extend((ident, str(path)) for ident in re.findall(r"\bn\d+\b", item.group(1)) if ident in wanted)
    except OSError:
        pass
    return found


# --- the board field ------------------------------------------------------

def set_on(doc: dict[str, Any], node_id: str, raw: Any) -> bool:
    """Set (or, with '', clear) one node's SOW reference; True when it changed."""
    node = next((item for item in doc.get("nodes", []) if item.get("id") == node_id), None)
    if node is None:
        return False
    stored = normalize(raw)
    if stored == node.get("sow"):
        return False
    if stored:
        node["sow"] = stored
    else:
        node.pop("sow", None)
    return True


__all__ = ["DIR_KEY", "KEYS", "MAX_SOW", "TEMPLATE_KEY", "briefing_advice", "candidate_documents", "context", "fork_document", "ensure_template", "guidance", "normalize", "set_on",
           "set_value", "sow_dir", "template_path", "text", "upgrade_template", "value", "workspace_root"]
