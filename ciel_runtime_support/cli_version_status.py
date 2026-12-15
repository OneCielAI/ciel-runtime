"""Session-only AGY status line displaying the installed Ciel Runtime version."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from .agy_cli import AGY_SUBCOMMAND_NAMES, agy_passthrough_first_non_option_arg

AGY_STATUS_COMMAND = Path(__file__).with_name("cli_version_status_command.py")


def _windows_short_path(path: str) -> str:
    if os.name != "nt" or not re.search(r"\s", path):
        return path
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buffer, len(buffer)):
            return buffer.value
    except Exception:
        pass
    return path


def agy_status_command(python: str | None = None, script: Path = AGY_STATUS_COMMAND, then: str = "") -> str:
    """The command AGY runs (``cmd /c`` on Windows): unquoted whenever possible."""
    parts = [_windows_short_path(str(python or sys.executable)), _windows_short_path(str(script)), "agy"]
    if then:
        parts += ["--then", base64.b64encode(then.encode("utf-8")).decode("ascii")]
    if os.name == "nt":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


def _agy_user_status_line(settings_path: Path) -> dict:
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    value = settings.get("statusLine") if isinstance(settings, dict) else None
    return value if isinstance(value, dict) else {}


def agy_settings_path() -> Path:
    """AGY's user settings file (antigravity.google docs/cli/statusline), resolved per launch."""
    return Path.home() / ".gemini" / "antigravity-cli" / "settings.json"


def agy_version_status_args(passthrough: list[str], settings_path: Path | None = None) -> list[str]:
    args = [str(arg) for arg in passthrough]
    # Interactive TUI only: subcommands and --print never draw a status line.
    if agy_passthrough_first_non_option_arg(args) in AGY_SUBCOMMAND_NAMES or any(
        arg in ("--print", "--settings") or arg.startswith(("--print=", "--settings=")) for arg in args
    ):
        return []
    user = _agy_user_status_line(settings_path or agy_settings_path())
    # The user's own command keeps running: the version command runs it first.
    user_command = str(user.get("command") or "").strip() if user.get("enabled", True) is not False else ""
    status_line = {
        "type": "command",
        "command": agy_status_command(then=user_command),
        "enabled": True,
        "stack_with_default": bool(user.get("stack_with_default", False)) if user_command else True,
    }
    if isinstance(user.get("padding"), int) and not isinstance(user.get("padding"), bool):
        status_line["padding"] = user["padding"]
    return ["--settings", json.dumps({"statusLine": status_line}, separators=(",", ":"))]
