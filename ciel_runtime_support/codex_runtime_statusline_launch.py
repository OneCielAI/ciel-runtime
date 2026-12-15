"""Session-only Codex launch arguments for the Ciel Runtime MCP statusline provider.

Codex rust-v0.177.4 reads a footer provider from ``tui.status_line_provider =
{server, tool}`` when ``features.tui_extensions_statusline`` is on. The
selection is honored from the user, profile, system and command-line layers but
never from a project ``.codex`` layer, and a provider whose MCP server is
registered by a project layer is refused (codex-rs/config
``config_layer_source.rs``, codex-rs/tui ``statusline_provider.rs``). These
arguments therefore register the provider server and select it with ``-c``
(the session layer) and write no file.

Nothing is added when:

- the launch does not open the interactive TUI;
- the user already selected an MCP provider (command line, ``CODEX_HOME``
  config, the selected profile file, or the system config) -- that choice stands;
- the command line already registers a server under the provider's name;
- the Codex version predates the provider API this module implements
  (0.158 has none). Such a Codex keeps its own footer.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
from typing import Mapping

from .codex_cli import codex_passthrough_first_non_option_arg
from .codex_config import (
    _toml_key_values,
    codex_config_profile,
    codex_launch_profiles,
    toml_string,
    unquote_toml_string,
)
from .codex_runtime_statusline import SERVER_NAME, TOOL_NAME

PROVIDER_KEY = "tui.status_line_provider"
FEATURE_KEY = "features.tui_extensions_statusline"
PROVIDER_SCRIPT = Path(__file__).with_name("codex_runtime_statusline.py")
# `codex --help` 0.177.4: no subcommand, resume and fork open the interactive TUI.
CODEX_TUI_COMMANDS = ("", "resume", "fork")
# The provider's UI tree uses the row property `rowGap`, first accepted at the
# official tag rust-v0.177.3 (absent from ui_tree.rs at 0.171.0-0.175.0). The
# provider, reader, snapshot and UI-tree sources are identical at 0.177.3 and
# 0.177.4.
MINIMUM_CODEX_VERSION = (0, 177, 3)


def supports_statusline_provider(version: str) -> bool:
    """Whether a ``codex --version`` number has the provider API used here."""
    match = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", str(version or ""))
    return bool(match) and tuple(int(part) for part in match.groups()) >= MINIMUM_CODEX_VERSION


def _config_overrides(args: list[str]) -> list[tuple[str, str]]:
    """``(key, raw value)`` for every ``-c`` / ``--config`` override on the command line."""
    pairs: list[tuple[str, str]] = []
    index = 0
    while index < len(args):
        argument, value = args[index], None
        if argument in ("-c", "--config") and index + 1 < len(args):
            value = args[index + 1]
            index += 1
        elif argument.startswith("--config="):
            value = argument.split("=", 1)[1]
        index += 1
        if value is not None and "=" in value:
            key, raw = value.split("=", 1)
            pairs.append((re.sub(r"\s*\.\s*", ".", key.strip()), raw.strip()))
    return pairs


def _sets_provider(pairs: list[tuple[str, str]]) -> bool:
    for key, raw in pairs:
        if key == PROVIDER_KEY or key.startswith(PROVIDER_KEY + "."):
            return True
        if key == "tui" and "status_line_provider" in raw:
            return True
    return False


def _selects_mcp_provider(text: str) -> bool:
    """A non-default ``tui.status_line_provider`` (an MCP ``{server, tool}`` choice)."""
    for key, raw in _toml_key_values(text):
        if key.startswith(PROVIDER_KEY + "."):
            return True
        if key == PROVIDER_KEY and unquote_toml_string(raw.strip()) != "default":
            return True
    return False


def _system_config(env: Mapping[str, str]) -> Path:
    if os.name == "nt":
        program_data = env.get("ProgramData") or env.get("PROGRAMDATA") or r"C:\ProgramData"
        return Path(program_data) / "OpenAI" / "Codex" / "config.toml"
    return Path("/etc/codex/config.toml")


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def user_selected_provider(args: list[str], env: Mapping[str, str]) -> bool:
    """Whether a layer Codex honors for the selection already chooses an MCP provider."""
    if _sets_provider(_config_overrides(args)):
        return True
    home = Path(str(env.get("CODEX_HOME") or "").strip() or Path.home() / ".codex").expanduser()
    user_text = _read(home / "config.toml")
    profiles = codex_launch_profiles(args) or [codex_config_profile(user_text) or ""]
    paths_text = [user_text, _read(_system_config(env))]
    paths_text += [_read(home / f"{name}.config.toml") for name in profiles if re.fullmatch(r"[A-Za-z0-9_-]+", name)]
    return any(_selects_mcp_provider(text) for text in paths_text if text)


def codex_runtime_statusline_args(
    passthrough: list[str],
    codex_version: str,
    env: Mapping[str, str] | None = None,
    *,
    tui_command: str | None = None,
    python: str | None = None,
) -> list[str]:
    """``-c`` overrides that register and select the provider for one Codex TUI launch.

    ``codex_version`` is the launched executable's ``codex --version`` number
    (``npm_runtime.codex_current_version``); unknown or older means no change.
    ``tui_command`` names the subcommand of a launch whose TUI runs elsewhere:
    ``""`` for the app-server that feeds a ``--remote`` TUI, which needs the MCP
    server and feature itself and passes the ``tui.*`` selection on to the TUI.
    """
    args = [str(arg) for arg in passthrough]
    command = tui_command if tui_command is not None else codex_passthrough_first_non_option_arg(args)
    if command not in CODEX_TUI_COMMANDS or not supports_statusline_provider(codex_version):
        return []
    server_prefix = f"mcp_servers.{SERVER_NAME}"
    pairs = _config_overrides(args)
    if any(key == server_prefix or key.startswith(server_prefix + ".") for key, _ in pairs):
        return []
    if user_selected_provider(args, os.environ if env is None else env):
        return []
    script_args = ["-I", "-u", str(PROVIDER_SCRIPT)]
    values = [
        (FEATURE_KEY, "true"),
        (f"{server_prefix}.command", toml_string(python or sys.executable)),
        (f"{server_prefix}.args", "[" + ", ".join(toml_string(value) for value in script_args) + "]"),
        (PROVIDER_KEY, f"{{ server = {toml_string(SERVER_NAME)}, tool = {toml_string(TOOL_NAME)} }}"),
    ]
    return [part for key, value in values for part in ("-c", f"{key}={value}")]
