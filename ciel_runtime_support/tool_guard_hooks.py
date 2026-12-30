from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ciel_runtime_support.settings_repository import JsonSettingsRepository


TOOL_GUARD_EVENTS_WITH_TOOL_MATCHER: tuple[str, ...] = (
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionRequest",
    "PermissionDenied",
)

TOOL_GUARD_EVENTS_WITHOUT_MATCHER: tuple[str, ...] = (
    "PostToolBatch",
    "SessionStart",
    "SessionEnd",
    "Setup",
    "UserPromptSubmit",
    "UserPromptExpansion",
    "StopFailure",
    "InstructionsLoaded",
    "ConfigChange",
    "CwdChanged",
    "Notification",
    "SubagentStart",
    "SubagentStop",
    "TeammateIdle",
    "TaskCreated",
    "TaskCompleted",
    "PreCompact",
    "PostCompact",
    "WorktreeCreate",
    "WorktreeRemove",
    "Elicitation",
    "ElicitationResult",
)

# Removed 2026-11-17 (user decision): the tool-guard Stop hook's plan-mode
# continuation put unrelated instructions into main's context, and the Work side
# actor watches main's idle state. The installer takes the tool-guard handler out
# of these events in an existing settings file; other hooks there are kept.
TOOL_GUARD_RETIRED_EVENTS: tuple[str, ...] = ("Stop",)


@dataclass(frozen=True)
class ToolGuardHookPolicy:
    events_with_matcher: tuple[str, ...]
    events_without_matcher: tuple[str, ...]
    legacy_markers: tuple[str, ...] = (
        "claude-any-tool-guard",
        "@oneciel-ai/claude-any",
        "/claude-any/",
        "\\claude-any\\",
    )
    retired_events: tuple[str, ...] = TOOL_GUARD_RETIRED_EVENTS


DEFAULT_TOOL_GUARD_HOOK_POLICY = ToolGuardHookPolicy(
    events_with_matcher=TOOL_GUARD_EVENTS_WITH_TOOL_MATCHER,
    events_without_matcher=TOOL_GUARD_EVENTS_WITHOUT_MATCHER,
)


@dataclass(frozen=True)
class ToolGuardHookServices:
    repository: JsonSettingsRepository
    install_legacy_shim: Callable[[], None]
    warn: Callable[[str], None]


@dataclass(frozen=True, slots=True)
class LegacyToolGuardShimServices:
    package_root: Path
    find_target: Callable[[], Path | None]
    chmod: Callable[[Path, int], None]
    log: Callable[[str, str], None]


@dataclass(frozen=True, slots=True)
class LegacyToolGuardShimInstaller:
    services: LegacyToolGuardShimServices

    def install(self) -> None:
        try:
            package_root = self.services.package_root
            if (
                package_root.name != "ciel-runtime"
                or package_root.parent.name not in ("@one-ciel-ai", "@oneciel-ai")
            ):
                return
            target = self.services.find_target()
            if target is None or not target.exists():
                return
            legacy_guard = (
                package_root.parent
                / "claude-any"
                / "claude-any-tool-guard.py"
            )
            if legacy_guard.exists() and not legacy_guard.is_symlink():
                return
            legacy_guard.parent.mkdir(parents=True, exist_ok=True)
            if legacy_guard.is_symlink() or legacy_guard.exists():
                legacy_guard.unlink()
            try:
                legacy_guard.symlink_to(target.resolve())
            except Exception:
                wrapper = (
                    "#!/usr/bin/env python3\n"
                    "import runpy\n"
                    "runpy.run_path(%s, run_name='__main__')\n"
                    % json.dumps(str(target.resolve()))
                )
                legacy_guard.write_text(wrapper, encoding="utf-8")
                try:
                    self.services.chmod(legacy_guard, 0o755)
                except Exception:
                    pass
        except Exception as exc:
            self.services.log(
                "WARN",
                "legacy_tool_guard_compat_shim_failed "
                f"error={type(exc).__name__}: {exc}",
            )


def install_tool_guard_hook_settings(
    command: str | None,
    policy: ToolGuardHookPolicy,
    services: ToolGuardHookServices,
    without_permission_request: bool = False,
) -> None:
    """Install the guard; ``without_permission_request`` leaves that event's handler out.

    Claude Code's removal-prompt waiver in bypassPermissions holds only while no
    classic PermissionRequest hook is registered, so the dangerous-removal option
    takes the guard's own handler out of that event (the person's handlers stay).
    """
    if not command:
        services.warn("tool guard hook was not installed; ciel-runtime-tool-guard was not found.")
        return
    services.install_legacy_shim()
    settings_path = services.repository.path
    settings = services.repository.load("tool_guard")
    if settings is None:
        services.warn(f"could not read {settings_path}; tool guard hook was not installed.")
        return
    hooks = settings.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        services.warn(f"{settings_path} has non-object hooks; tool guard hook was not installed.")
        return

    changed = False
    withheld = ("PermissionRequest",) if without_permission_request else ()
    all_events = tuple((event, True) for event in policy.events_with_matcher if event not in withheld) + tuple(
        (event, False) for event in policy.events_without_matcher if event not in withheld
    )
    for event in withheld:
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        if _remove_guard_handlers(groups, policy.legacy_markers):
            changed = True
        if not groups:
            del hooks[event]
            changed = True
    for event, with_matcher in all_events:
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            services.warn(f"{settings_path} hooks.{event} is not a list; tool guard hook was not installed.")
            return
        event_changed, existing = _normalize_event_groups(
            groups,
            command,
            with_matcher,
            policy.legacy_markers,
        )
        changed = changed or event_changed
        if not existing:
            group: dict[str, Any] = {"hooks": [{"type": "command", "command": command}]}
            if with_matcher:
                group["matcher"] = "*"
            groups.append(group)
            changed = True

    for event in policy.retired_events:
        groups = hooks.get(event)
        if not isinstance(groups, list):
            continue
        if _remove_guard_handlers(groups, policy.legacy_markers):
            changed = True
        if not groups:
            del hooks[event]
            changed = True

    if changed:
        services.repository.save(settings, "tool_guard")


def _is_guard_handler(handler: Any, legacy_markers: tuple[str, ...]) -> bool:
    if not isinstance(handler, dict):
        return False
    command = str(handler.get("command", ""))
    lowered = command.lower()
    return "ciel-runtime-tool-guard" in lowered or any(marker.lower() in lowered for marker in legacy_markers)


def _remove_guard_handlers(groups: list[Any], legacy_markers: tuple[str, ...]) -> bool:
    """Drop this guard's handlers from a retired event; keep every other hook."""
    changed = False
    kept: list[Any] = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            kept.append(group)
            continue
        handlers = [h for h in group["hooks"] if not _is_guard_handler(h, legacy_markers)]
        if len(handlers) != len(group["hooks"]):
            changed = True
            if not handlers:
                continue
            group["hooks"] = handlers
        kept.append(group)
    if changed:
        groups[:] = kept
    return changed


def _normalize_event_groups(
    groups: list[Any],
    command: str,
    with_matcher: bool,
    legacy_markers: tuple[str, ...],
) -> tuple[bool, bool]:
    changed = False
    existing = False
    cleaned_groups: list[Any] = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            cleaned_groups.append(group)
            continue
        handlers = group["hooks"]
        cleaned_handlers: list[Any] = []
        group_has_current = False
        for handler in handlers:
            if not isinstance(handler, dict):
                cleaned_handlers.append(handler)
                continue
            handler_command = str(handler.get("command", ""))
            lowered_command = handler_command.lower()
            if any(marker.lower() in lowered_command for marker in legacy_markers):
                changed = True
                continue
            if "ciel-runtime-tool-guard" in lowered_command:
                if existing or group_has_current:
                    changed = True
                    continue
                existing = True
                group_has_current = True
                if handler.get("command") != command:
                    handler["command"] = command
                    changed = True
            cleaned_handlers.append(handler)
        if cleaned_handlers != handlers:
            group["hooks"] = cleaned_handlers
            changed = True
        if not cleaned_handlers:
            changed = True
            continue
        if group_has_current and with_matcher and group.get("matcher") != "*":
            group["matcher"] = "*"
            changed = True
        cleaned_groups.append(group)
    if cleaned_groups != groups:
        groups[:] = cleaned_groups
    return changed, existing
