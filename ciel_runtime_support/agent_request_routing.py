"""Per-agent request handling the ciel-work mods cannot reach.

Two router-side rules, both keyed by the ``x-claude-code-agent-id`` and
``x-claude-code-request-class`` headers Claude Code sends on routed launches
(``CLAUDE_CODE_GATEWAY_HINT_HEADERS``, claude_environment.apply_common).

1. An agent's auxiliary and compaction requests run on the model its own turn
   requests use. The ciel-work-gate mod names a Work or side fork's model in
   its ``turn.step`` hook, but the engine's other requests for that agent never
   pass a hook: its progress summary (``[AgentSummary]``, class ``auxiliary``)
   and its compaction carried main's model (isolated E2E aux-e2e 2026-12-26:
   class auxiliary, agent id of a P3 fork, model ``stub-model`` while the fork's
   own steps sent ``stub-fork-p3``). The router records the model of each
   agent's own turn request and gives it to that agent's other requests.

2. A resumed Work fork's turn that cannot reach its Work tools is answered
   here, once per agent, without an upstream call. Claude Code 2.1.358 resumes
   a fork from its transcript; when the fork's parent point (fork-context-ref
   ``parentLastUuid``) is missing from main's transcript, it logs "returning
   empty prefix" and that first resumed turn declares only the tools the
   fork's own transcript already called (E2E: ``Agent``, ``Read``; "ToolSearch
   is not available"). The next resumed turn declared the full pool (83
   tools). On the truncated turn the worker cannot load work_parallel_report,
   so it ended without a receipt or worked around it with Agent children
   (test1 2026-12-26). The managed text ``router_fork_tools_not_loaded`` ends
   that turn; the ciel-work mod's exit-contract message then resumes the fork
   on a turn with its full tool list.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any

AGENT_ID_HEADER = "x-claude-code-agent-id"
SESSION_ID_HEADER = "x-claude-code-session-id"
REQUEST_CLASS_HEADER = "x-claude-code-request-class"
# The agent's own model loop: the requests the gate's turn.step names a model for.
TURN_CLASSES = frozenset({"subagent", "workflow"})
# Requests the engine makes for an agent outside its turn steps.
DERIVED_CLASSES = frozenset({"auxiliary", "compaction"})
WORK_REPORT_TOOL = "work_parallel_report"
TOOL_SEARCH = "ToolSearch"
TOOLS_NOT_LOADED_TEXT = "router_fork_tools_not_loaded"
_LIMIT = 1024


def header(headers: Any, name: str) -> str:
    if headers is None:
        return ""
    getter = getattr(headers, "get", None)
    if not callable(getter):
        return ""
    value = getter(name)
    if value is None:
        value = getter(name.lower())
    return value.strip() if isinstance(value, str) else ""


def _tool_names(body: Mapping[str, Any]) -> list[str] | None:
    tools = body.get("tools")
    if tools is None:
        return None
    if not isinstance(tools, list):
        return None
    return [str(tool.get("name") or "") for tool in tools if isinstance(tool, Mapping)]


def _called_tools(body: Mapping[str, Any]) -> set[str]:
    called: set[str] = set()
    for message in body.get("messages") or []:
        content = message.get("content") if isinstance(message, Mapping) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, Mapping) and block.get("type") == "tool_use" and block.get("name"):
                called.add(str(block["name"]))
    return called


def cannot_reach_work_tools(body: Mapping[str, Any]) -> bool:
    """The request declares only tools its conversation already called, and no way to report.

    A healthy fork request declares the session's pool (main's tools, ToolSearch
    for deferred ones). The engine's empty-prefix resume declares exactly the
    tools the fork's transcript used, so neither ToolSearch nor
    work_parallel_report is among them.
    """
    names = _tool_names(body)
    if names is None:
        return False
    if TOOL_SEARCH in names or any(name == WORK_REPORT_TOOL or name.endswith("__" + WORK_REPORT_TOOL)
                                   for name in names):
        return False
    called = _called_tools(body)
    return bool(called) and set(names) <= called


class AgentRequestRouting:
    """Router-process memory of each agent's turn model and its one tool-less answer.

    ``is_work_fork(config, session_id, agent_id)`` says whether a running Work
    lease of that conversation is bound to the agent.
    """

    def __init__(self, *, is_work_fork: Callable[[Mapping[str, Any] | None, str, str], bool],
                 limit: int = _LIMIT) -> None:
        self._is_work_fork = is_work_fork
        self._limit = limit
        self._lock = threading.Lock()
        self._models: OrderedDict[tuple[str, str], str] = OrderedDict()
        self._answered: OrderedDict[tuple[str, str], None] = OrderedDict()

    def _remember(self, table: OrderedDict, key: tuple[str, str], value: Any) -> None:
        table.pop(key, None)
        table[key] = value
        while len(table) > self._limit:
            table.popitem(last=False)

    def model_for(self, headers: Any, body: Mapping[str, Any]) -> str | None:
        """The model this request should name, or None to leave it.

        A turn request records its model; a derived request of the same agent
        gets that model when it names another one.
        """
        agent_id = header(headers, AGENT_ID_HEADER)
        if not agent_id:
            return None
        key = (header(headers, SESSION_ID_HEADER), agent_id)
        request_class = header(headers, REQUEST_CLASS_HEADER).lower()
        model = body.get("model")
        if request_class in TURN_CLASSES:
            if isinstance(model, str) and model:
                with self._lock:
                    self._remember(self._models, key, model)
            return None
        if request_class not in DERIVED_CLASSES:
            return None
        with self._lock:
            recorded = self._models.get(key)
        return recorded if recorded and recorded != model else None

    def tools_not_loaded(self, headers: Any, body: Mapping[str, Any], config: Mapping[str, Any] | None) -> bool:
        """Whether to end this Work fork turn here: its Work tools are not declared.

        At most once per agent in this router process, so a fork whose every
        turn lacked them still runs its later turns.
        """
        agent_id = header(headers, AGENT_ID_HEADER)
        if not agent_id or header(headers, REQUEST_CLASS_HEADER).lower() != "subagent":
            return False
        if not cannot_reach_work_tools(body):
            return False
        session_id = header(headers, SESSION_ID_HEADER)
        key = (session_id, agent_id)
        with self._lock:
            if key in self._answered:
                return False
        try:
            owned = bool(session_id) and self._is_work_fork(config, session_id, agent_id)
        except Exception:  # noqa: BLE001 - an unreadable ledger leaves the request alone
            owned = False
        if not owned:
            return False
        with self._lock:
            if key in self._answered:
                return False
            self._remember(self._answered, key, None)
        return True


RUNNING_STATES = frozenset({"running", "waiting_input"})


def ledger_work_fork(config: Mapping[str, Any] | None, session_id: str, agent_id: str) -> bool:
    """Whether a running Work lease of this conversation is bound to the agent."""
    from .work_parallel_mcp import ledger
    leases = ledger(dict(config) if isinstance(config, Mapping) else None).read().get("leases") or {}
    scope = "claude:" + session_id
    return any(isinstance(lease, Mapping) and lease.get("scope") == scope and lease.get("host_id") == agent_id
               and lease.get("state") in RUNNING_STATES for lease in leases.values())


_DEFAULT: AgentRequestRouting | None = None
_DEFAULT_LOCK = threading.Lock()


def default_agent_routing() -> AgentRequestRouting:
    """The router process's one instance (its memory spans every request)."""
    global _DEFAULT
    with _DEFAULT_LOCK:
        if _DEFAULT is None:
            _DEFAULT = AgentRequestRouting(is_work_fork=ledger_work_fork)
        return _DEFAULT


def tools_not_loaded_text() -> str:
    from .runtime_paths import WORKSPACE_STATE_DIR
    from .work_workflow_prompts import render
    try:
        return render(WORKSPACE_STATE_DIR, TOOLS_NOT_LOADED_TEXT)[0]
    except Exception:  # noqa: BLE001 - the default text when the override store is unreadable
        from .work_texts import TEXTS
        return TEXTS[TOOLS_NOT_LOADED_TEXT]


__all__ = ["AGENT_ID_HEADER", "AgentRequestRouting", "DERIVED_CLASSES", "REQUEST_CLASS_HEADER",
           "SESSION_ID_HEADER", "TOOLS_NOT_LOADED_TEXT", "TURN_CLASSES", "cannot_reach_work_tools",
           "default_agent_routing", "header", "ledger_work_fork", "tools_not_loaded_text"]
