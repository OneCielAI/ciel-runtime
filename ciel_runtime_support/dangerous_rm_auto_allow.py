"""Opt-in answer to Claude Code's dangerous-removal prompt.

Claude Code asks before ``rm``-style removals of critical paths (drive roots
and their top-level folders, the working directory and its parents) even in
bypassPermissions mode, and denies the call itself after two minutes. With
this option on, the launcher exports ``CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM=1``
and ciel-runtime-tool-guard answers that PermissionRequest with ``allow``.
Codex has no such prompt under Ciel's launch policy (approval ``never``
forbids the command outright), so the option is Claude-only.

Claude Code 2.1.330 also asks when it cannot be sure how the shell will read a
command ("can't rule out a dangerous removal", circuit breaker
``dangerousRemoval``, rule ``unparsed_line``). In bypassPermissions it waives
that prompt only under its own switch ``CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS``,
and only while no classic ``PermissionRequest`` hook is registered and no
permission rule names Bash, PowerShell or Read (read from the shipped
2.1.330 binary). The option therefore exports that switch as well, and the
launcher leaves the guard's ``PermissionRequest`` handler out while the option
is on (``without_permission_request``).

On by default (user 2026-12-10): the hosts run unattended, and a session that
waits on this prompt stops working (Celly 2026-12-10). Only an explicit
``false`` turns it off. The menu (17), REST settings-update, the web Settings
tab and ``ciel-runtimectl work set`` all write the same key, so a host whose
workspace config is not readable can still be set over REST.
"""

from __future__ import annotations

from typing import Any, MutableMapping

CONFIG_KEY = "claude_dangerous_rm_auto_allow"
ENV_NAME = "CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM"
WAIVER_ENV_NAME = "CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS"


def enabled(config: dict[str, Any]) -> bool:
    return config.get(CONFIG_KEY) is not False


def set_value(config: dict[str, Any], raw: str) -> None:
    """on, off, or default (on); the shared settings path (REST, ctl, web) uses this."""
    token = str(raw or "").strip().lower()
    if token in ("", "default", "reset", "on", "true", "1", "yes"):
        config.pop(CONFIG_KEY, None)
    elif token in ("off", "false", "0", "no"):
        config[CONFIG_KEY] = False
    else:
        raise ValueError(CONFIG_KEY + " must be on or off")


def summary(config: dict[str, Any]) -> str:
    return f"Claude · auto-allow {'on' if enabled(config) else 'off'}"


def apply_launch_env(config: dict[str, Any], env: MutableMapping[str, str]) -> bool:
    """Export both switches for this launch only; never inherit a stale value."""
    if enabled(config):
        env[ENV_NAME] = "1"
        env[WAIVER_ENV_NAME] = "1"
        return True
    env.pop(ENV_NAME, None)
    env.pop(WAIVER_ENV_NAME, None)
    return False


def panel_rows(config: dict[str, Any]) -> tuple[list[str], list[str]]:
    state = "on" if enabled(config) else "off"
    return (
        [
            f"Auto-allow Claude's critical-path removal prompt  [{state}]",
            "Back",
        ],
        ["toggle", "back"],
    )


def toggle(config: dict[str, Any]) -> list[str]:
    set_value(config, "off" if enabled(config) else "on")
    if enabled(config):
        return [
            "Critical-path removal prompts will be answered allow (bypass-mode Claude sessions).",
            "Claude Code's \"can't rule out a dangerous removal\" prompt is waived as well (its own switch).",
            "Applies to Claude sessions launched after this change.",
        ]
    return [
        "Critical-path removal prompts will wait for an answer again.",
        "Applies to Claude sessions launched after this change.",
    ]


__all__ = ["CONFIG_KEY", "ENV_NAME", "WAIVER_ENV_NAME", "apply_launch_env", "enabled", "panel_rows", "set_value",
           "summary", "toggle"]
