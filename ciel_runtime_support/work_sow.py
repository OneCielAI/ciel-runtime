"""Statement of Work references and opt-in new-item presence requirement.

The user (2026-12-19): "우리툴에서는 sow의 형식을 강제하는게아니고.. 제안만
해주는거지. 참조 템플릿처럼" and "에이전트들에겐 설정되어있는 템플릿파일의
경로를 주면서 참고해서 사용하라고만 하면 돼". Work board guidance advises; it
never enforces ("규칙의 강제가 아니라 올바른 방법에 대한 조언").

So the runtime only:

- keeps two settings: the SOW folder (``work_sow_dir``, default
  ``<workspace root>/SOW``) and the template file (``work_sow_template``,
  default ``<SOW folder>/sow-template.md``, written once from the managed
  prompt ``sow_template`` when it is missing);
- stores an optional ``sow`` reference on an item (``work_plan_set``,
  ``work_node_add``, ``work_node_update``, REST), which its steps inherit;
- tells main and forks where the template and the folder are.

Default optional behavior remains unchanged. Since the explicit 2026-12-20
request, work_sow_requirement=required checks reference presence at new-item
creation only; inherited references count. No document content/format check
or retroactive execution gate is introduced. Template writes are best effort.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .work_sow_field import MAX_SOW, normalize, text  # noqa: F401 - re-exported

DIR_KEY = "work_sow_dir"
TEMPLATE_KEY = "work_sow_template"
REQUIREMENT_KEY = "work_sow_requirement"
KEYS = (DIR_KEY, TEMPLATE_KEY, REQUIREMENT_KEY)
CONFIG_SECTION = "work_sow"
DEFAULT_FOLDER = "SOW"
DEFAULT_TEMPLATE = "sow-template.md"
_FIELDS = {DIR_KEY: "dir", TEMPLATE_KEY: "template"}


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


def value(config: Any, key: str) -> str:
    if key == REQUIREMENT_KEY:
        return "required" if _section(config).get("requirement") == "required" else "optional"
    if key not in _FIELDS:
        raise KeyError(key)
    return str(_section(config).get(_FIELDS[key]) or "")


def set_value(config: dict[str, Any], key: str, raw: Any) -> None:
    """Store one SOW setting (a path; empty, ``default`` or ``reset`` clears it)."""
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

    The default location gets the managed ``sow_template`` text once, when the
    file is missing; a configured path is the person's own file and is never
    written. Best effort: a failed write still returns the path.
    """
    path = template_path(config, root)
    if str(_section(config).get("template") or "").strip() or path.is_file():
        return path
    try:
        from .work_workflow_prompts import effective
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(effective(state_dir, "sow_template"), encoding="utf-8")
    except OSError:
        pass
    return path


def context(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> dict[str, str]:
    """Where the SOW template and folder are (the fork's assignment names the template)."""
    return {"template": str(ensure_template(config, state_dir, root)), "dir": str(sow_dir(config, root))}


def guidance(config: Any, state_dir: Path | None = None, root: Path | str | None = None) -> str:
    """Main's advice naming the template file and the SOW folder (managed prompt ``sow_guidance``)."""
    where = context(config, state_dir, root)
    from .work_workflow_prompts import render
    return render(state_dir, "sow_guidance", template=where["template"], dir=where["dir"])[0]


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


__all__ = ["DIR_KEY", "KEYS", "MAX_SOW", "TEMPLATE_KEY", "context", "ensure_template", "guidance", "normalize", "set_on",
           "set_value", "sow_dir", "template_path", "text", "value", "workspace_root"]
