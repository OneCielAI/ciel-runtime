"""Show the running CLI's own version in its bottom status bar.

Each CLI is configured through its documented interface only:

- Codex: the built-in ``codex-version`` status-line item (``tui.status_line``),
  appended to the items the user already shows (or to Codex's defaults).
- AGY: a session-only ``--settings`` ``statusLine`` command that prints the
  ``version`` field AGY sends on stdin, stacked under AGY's built-in line.

Claude Code's line is the Ciel statusline script (``statusline_script.py``).
"""
from __future__ import annotations

import ast
import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Callable, Mapping

from .agy_cli import AGY_SUBCOMMAND_NAMES, agy_passthrough_first_non_option_arg
from .codex_cli import codex_passthrough_first_non_option_arg
from .codex_config import codex_config_override_keys

CODEX_STATUS_LINE_KEY = "tui.status_line"
# `codex --help` 0.177.4: no subcommand, resume and fork open the interactive TUI.
CODEX_TUI_COMMANDS = ("", "resume", "fork")
CODEX_VERSION_ITEM = "codex-version"
# DEFAULT_STATUS_LINE_ITEMS in codex-rs/tui (rust-v0.158.0 and rust-v0.177.4).
CODEX_DEFAULT_STATUS_LINE_ITEMS = ("model-with-reasoning", "current-dir", "thread-name")
AGY_STATUS_COMMAND = Path(__file__).with_name("cli_version_status_command.py")


def _status_line_items(text: str) -> list[str] | None:
    """``tui.status_line`` from one config.toml; string arrays only, Python 3.10 safe."""
    table = ""
    found: list[str] | None = None
    lines = iter(text.splitlines())
    for line in lines:
        header = re.fullmatch(r"\s*\[\s*([^\[\]]+?)\s*\]\s*(?:#.*)?", line)
        if header:
            table = header[1].replace('"', "").replace("'", "").replace(" ", "")
            continue
        match = re.match(r"\s*(tui\.status_line|status_line)\s*=\s*(.*)$", line)
        if not match or (match[1] == "status_line") != (table == "tui") or (table not in ("", "tui")):
            continue
        raw = match[2]
        while raw.count("[") > raw.count("]"):
            extra = next(lines, None)
            if extra is None:
                break
            raw += "\n" + extra
        raw = re.sub(r"#[^\n\"']*", "", raw)
        try:
            value = ast.literal_eval(raw.strip())
        except (ValueError, SyntaxError):
            continue
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            found = list(value)
    return found


def _codex_config_candidates(env: Mapping[str, str], cwd: Path) -> list[Path]:
    """Highest precedence first: project ``.codex`` nearest cwd, then CODEX_HOME."""
    configured_home = str(env.get("CODEX_HOME") or "").strip()
    default_home = Path.home() / ".codex"
    home_config = Path(configured_home or default_home).expanduser() / "config.toml"
    candidates: list[Path] = []
    for parent in (cwd, *cwd.parents):
        path = parent / ".codex" / "config.toml"
        try:
            same_as_home = path.resolve() == home_config.resolve()
            # CODEX_HOME isolates; never pull the default ~/.codex back in.
            same_as_default = bool(configured_home) and path.resolve() == (default_home / "config.toml").resolve()
        except OSError:
            continue
        if not same_as_home and not same_as_default:
            candidates.append(path)
    candidates.append(home_config)
    return candidates


def codex_version_status_args(
    passthrough: list[str], env: Mapping[str, str] | None = None, cwd: Path | None = None,
    read_text: Callable[[Path], str] = lambda path: path.read_text(encoding="utf-8"),
    *, tui_command: str | None = None,
) -> list[str]:
    """``-c tui.status_line=[..., "codex-version"]`` for a launch that opens the Codex TUI.

    ``tui_command`` is the subcommand of a launch whose TUI is opened elsewhere
    (the app-server feeds a ``--remote`` TUI); by default the passthrough's own
    subcommand decides: none, ``resume`` and ``fork`` open the TUI.
    """
    args = [str(arg) for arg in passthrough]
    command = tui_command if tui_command is not None else codex_passthrough_first_non_option_arg(args)
    if command not in CODEX_TUI_COMMANDS or CODEX_STATUS_LINE_KEY in codex_config_override_keys(args):
        return []
    environment = os.environ if env is None else env
    items: list[str] | None = None
    for path in _codex_config_candidates(environment, (cwd or Path.cwd()).resolve()):
        try:
            items = _status_line_items(read_text(path))
        except (OSError, UnicodeError):
            continue
        if items is not None:
            break
    items = list(CODEX_DEFAULT_STATUS_LINE_ITEMS) if items is None else items
    if CODEX_VERSION_ITEM in items:
        return []
    return ["-c", f"{CODEX_STATUS_LINE_KEY}={json.dumps([*items, CODEX_VERSION_ITEM])}"]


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
