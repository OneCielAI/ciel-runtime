"""Platform-aware filesystem and local router endpoint configuration."""
from __future__ import annotations

import atexit
import getpass
import hashlib
import os
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path, PureWindowsPath
from typing import Any

from .sandbox_profile import apply_sandbox_profile
from .test_isolation_guard import loose_test_entrypoint, path_within
from .web_endpoints import apply_startup_web_options, load_saved_web_backend
from .workspace_router_selection import (
    CLI_ENTRYPOINT,
    release_workspace_router_launch_lease,
    resolve_workspace_router_port,
    select_workspace_router_port,
    takes_launch_lease,
    workspace_digest,
    workspace_identity,
)
from .workspace_state import migrate_workspace_state


# Web startup flags affect the process-wide router endpoint constants below.
sys.argv[:] = apply_startup_web_options(sys.argv, os.environ)


HOME = Path.home()
# A sandbox home's own .codex / .config/ciel-runtime come before the account
# profile; children inherit the values through the environment.
SANDBOX_PROFILE = apply_sandbox_profile(os.environ, cwd=Path.cwd(), user_home=HOME)


def platform_path(value: str | os.PathLike[str]) -> Any:
    if os.name == "nt" and sys.platform != "win32":
        return PureWindowsPath(value)
    return Path(value)


def windows_appdata_root() -> Path:
    for env_name in ("APPDATA", "LOCALAPPDATA"):
        raw = os.environ.get(env_name)
        if raw:
            return platform_path(raw)
    return HOME / "AppData" / "Roaming"


def windows_local_appdata_root() -> Path:
    raw = os.environ.get("LOCALAPPDATA")
    if raw:
        return platform_path(raw)
    return HOME / "AppData" / "Local"


def platform_config_dir(app_name: str) -> Path:
    if os.name == "nt":
        return windows_appdata_root() / app_name
    return HOME / ".config" / app_name


def ciel_runtime_user_bin_dir() -> Path:
    if os.name == "nt":
        return windows_local_appdata_root() / "ciel-runtime" / "bin"
    return HOME / ".local" / "bin"


def agy_user_bin_dir() -> Path:
    if os.name == "nt":
        return windows_local_appdata_root() / "agy" / "bin"
    return HOME / ".local" / "bin"


def path_with_ciel_runtime_user_dirs(env: dict[str, str]) -> str:
    dirs = [ciel_runtime_user_bin_dir(), agy_user_bin_dir()]
    if os.name == "nt":
        appdata = env.get("APPDATA") or os.environ.get("APPDATA")
        if appdata:
            dirs.append(platform_path(appdata) / "npm")
        local_appdata = env.get("LOCALAPPDATA") or os.environ.get("LOCALAPPDATA")
        if local_appdata:
            dirs.append(platform_path(local_appdata) / "Programs" / "nodejs")
    existing = env.get("PATH", "")
    prefix = os.pathsep.join(str(path) for path in dirs if str(path))
    return prefix + (os.pathsep + existing if existing else "")


def default_router_port(saved_port: int = 0) -> int:
    configured = str(os.environ.get("CIEL_RUNTIME_ROUTER_PORT") or "").strip()
    if configured:
        try:
            port = int(configured)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
    if 1 <= saved_port <= 65535:
        return saved_port
    base = 8799
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        try:
            return base + (int(getuid()) % 1000)
        except Exception:
            pass
    seed = f"{getpass.getuser()}|{HOME}"
    digest = hashlib.sha256(seed.encode("utf-8", errors="replace")).hexdigest()
    return base + (int(digest[:8], 16) % 1000)


_TEST_STATE_ISOLATED = str(os.environ.get("CIEL_RUNTIME_TEST_ISOLATED") or "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
} or loose_test_entrypoint()
_CONFIG_DIR_OVERRIDE = str(os.environ.get("CIEL_RUNTIME_CONFIG_DIR") or "").strip()
# 2026-11-09 23:29Z: a loose `python -m unittest discover -s tests -p
# "test_*runtime.py"` started inside a live session inherited
# CIEL_RUNTIME_CONFIG_DIR=<real profile>. A Codex launch test then saved its
# minimal fixture through the shared repository and removed every API key on
# this machine. A test process therefore never binds a profile by inheritance:
# only a test-owned directory under the system temp root is accepted (the group
# runner's), otherwise this process gets its own temporary profile and router
# port, exported so child processes stay inside it too.
_TEST_CONFIG_ROOT: Path | None = None
if _TEST_STATE_ISOLATED and not (
    _CONFIG_DIR_OVERRIDE and path_within(_CONFIG_DIR_OVERRIDE, tempfile.gettempdir())
):
    _TEST_CONFIG_ROOT = Path(tempfile.mkdtemp(prefix="ciel-runtime-test-"))
    atexit.register(shutil.rmtree, _TEST_CONFIG_ROOT, True)
    _CONFIG_DIR_OVERRIDE = str(_TEST_CONFIG_ROOT)
    _port_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _port_probe.bind(("127.0.0.1", 0))
        os.environ["CIEL_RUNTIME_ROUTER_PORT"] = str(_port_probe.getsockname()[1])
    finally:
        _port_probe.close()
    os.environ["CIEL_RUNTIME_CONFIG_DIR"] = _CONFIG_DIR_OVERRIDE
    os.environ["CIEL_RUNTIME_TEST_ISOLATED"] = "1"
    # The live session's state pointers must not reach test children either.
    for _inherited in ("CIEL_RUNTIME_STATE_DIR", "CIEL_RUNTIME_WORKSPACE_STATE_DIR"):
        os.environ.pop(_inherited, None)
CONFIG_DIR = Path(_CONFIG_DIR_OVERRIDE) if _CONFIG_DIR_OVERRIDE else platform_config_dir("ciel-runtime")
LEGACY_CONFIG_PATH = CONFIG_DIR / "config.json"
ROUTER_WORKSPACE = workspace_identity(
    os.environ.get("CIEL_RUNTIME_LAUNCH_CWD") or Path.cwd()
)
_WORKSPACE_DIGEST = workspace_digest(ROUTER_WORKSPACE)
ROUTER_WORKSPACE_ID = _WORKSPACE_DIGEST
WORKSPACE_STATE_DIR = (
    CONFIG_DIR
    if _TEST_STATE_ISOLATED
    else CONFIG_DIR / "workspaces" / _WORKSPACE_DIGEST
)
WORKSPACE_CONFIG_PATH = WORKSPACE_STATE_DIR / "config.json"
CONFIG_PATH = WORKSPACE_CONFIG_PATH
_SAVED_WEB_BACKEND = load_saved_web_backend(
    CONFIG_PATH if CONFIG_PATH.exists() else LEGACY_CONFIG_PATH
)
ROUTER_HOST = (
    os.environ.get("CIEL_RUNTIME_ROUTER_CLIENT_HOST", "").strip()
    or _SAVED_WEB_BACKEND.client_host
)
_BASE_ROUTER_PORT = default_router_port(_SAVED_WEB_BACKEND.port)
WORKSPACE_ROUTER_REGISTRY_PATH = CONFIG_DIR / "workspace-router-ports.json"
# Selection runs at import, before any router log exists. Launches replay the
# measured duration as one launch_phase_end line (there is no start line).
_router_port_selection_started = time.monotonic()
# Only launch/serve paths take the startup lease; ctl commands that neither
# launch nor serve resolve the same port read-only (workspace_router_selection).
_CLI_ARGS = sys.argv[1:]
_ROUTER_RESTART_INVOCATION = Path(sys.argv[0]).name.lower() == CLI_ENTRYPOINT and (
    _CLI_ARGS[:1] == ['restart-router'] or _CLI_ARGS[:2] == ['cli', 'restart-router']
)
_TAKES_LAUNCH_LEASE = not _ROUTER_RESTART_INVOCATION and takes_launch_lease(sys.argv)
try:
    ROUTER_PORT = (select_workspace_router_port if _TAKES_LAUNCH_LEASE else resolve_workspace_router_port)(
        _BASE_ROUTER_PORT,
        Path.cwd(),
        os.environ,
        registry_path=WORKSPACE_ROUTER_REGISTRY_PATH,
    )
except RuntimeError as _selection_error:
    # The ciel_runtime.py command line reports a refused launch on one line
    # (exit 1), not as an import traceback. Library importers still get the error.
    if sys.argv and Path(str(sys.argv[0])).name.lower() == CLI_ENTRYPOINT:
        sys.stderr.write(f"ciel-runtime: {_selection_error}\n")
        raise SystemExit(1) from None
    raise
ROUTER_PORT_SELECTION_ELAPSED_MS = int(max(0.0, time.monotonic() - _router_port_selection_started) * 1000)
ROUTER_PORT_SELECTION_RESULT = (
    "explicit" if str(os.environ.get("CIEL_RUNTIME_ROUTER_PORT") or "").strip()
    else "selected" if _TAKES_LAUNCH_LEASE else "resolved"
)


def release_current_launch_lease() -> bool:
    """Release this process's bounded startup lease, retaining its port mapping."""

    return release_workspace_router_launch_lease(
        Path.cwd(),
        os.environ,
        registry_path=WORKSPACE_ROUTER_REGISTRY_PATH,
    )


# Direct TLS modes keep plain HTTP for loopback clients on the same port
# (web_tls_runtime.admit_connection); only external peers must use HTTPS.
ROUTER_BASE = f"http://{ROUTER_HOST}:{ROUTER_PORT}"
ROUTER_INSTANCE_ID = f"{ROUTER_PORT}-{_WORKSPACE_DIGEST}"
# A launching router exports CIEL_RUNTIME_STATE_DIR so its client shares the
# instance directory. Test isolation has to win over it: an isolated run that
# inherits this variable from the developer's live session otherwise points at
# the live instance and a lifecycle test terminates the router and the client
# the running session is using (observed 2026-09-18, the CLI exiting when
# `run_test_group.py unit` ran inside such a session).
_STATE_DIR_OVERRIDE = (
    ""
    if _TEST_STATE_ISOLATED
    else str(os.environ.get("CIEL_RUNTIME_STATE_DIR") or "").strip()
)
ROUTER_INSTANCE_DIR = (
    Path(_STATE_DIR_OVERRIDE)
    if _STATE_DIR_OVERRIDE
    else CONFIG_DIR
    if _TEST_STATE_ISOLATED
    else CONFIG_DIR / "router-instances" / ROUTER_INSTANCE_ID
)
MIGRATED_LEGACY_INSTANCE_ID = (
    ""
    if _TEST_STATE_ISOLATED or _ROUTER_RESTART_INVOCATION
    else migrate_workspace_state(CONFIG_DIR, _WORKSPACE_DIGEST, WORKSPACE_STATE_DIR)
)
LOG_PATH = ROUTER_INSTANCE_DIR / "router.log"
LOG_LEVEL_PATH = CONFIG_DIR / "log-level"
# This workspace's own log level; LOG_LEVEL_PATH is only its seed (2026-12-18).
WORKSPACE_LOG_LEVEL_PATH = WORKSPACE_STATE_DIR / "log-level"
REQUEST_DUMP_PATH = ROUTER_INSTANCE_DIR / "requests.jsonl"
RESPONSE_DUMP_PATH = ROUTER_INSTANCE_DIR / "responses.jsonl"
USAGE_EVENTS_PATH = ROUTER_INSTANCE_DIR / "usage-events.jsonl"
USAGE_LEDGER_PATH = WORKSPACE_STATE_DIR / "usage" / "usage.sqlite3"
USAGE_API_KEY_PEPPER_PATH = WORKSPACE_STATE_DIR / "usage" / "api-key.pepper"
SSE_TRACE_PATH = ROUTER_INSTANCE_DIR / "router-sse-trace.jsonl"
SSE_LAST_PATH = ROUTER_INSTANCE_DIR / "router-last-sse.json"
TOOL_CALL_LOG_PATH = ROUTER_INSTANCE_DIR / "tool-calls.jsonl"
RATE_LIMIT_STATE_PATH = ROUTER_INSTANCE_DIR / "rate-limit-state.json"
ROUTER_ACTIVITY_PATH = ROUTER_INSTANCE_DIR / "router-activity.json"
CONTEXT_COMPACT_ACTIVITY_PATH = ROUTER_INSTANCE_DIR / "context-compact-activity.json"
CONTEXT_USAGE_PATH = ROUTER_INSTANCE_DIR / "context-usage.json"
OLLAMA_MODEL_CATALOG_PATH = CONFIG_DIR / "ollama-model-catalog.json"
CHAT_MESSAGES_PATH = WORKSPACE_STATE_DIR / "chat-messages.jsonl"
RUNTIME_INPUTS_PATH = WORKSPACE_STATE_DIR / "runtime-inputs.jsonl"
RUNTIME_INPUT_STATUS_PATH = WORKSPACE_STATE_DIR / "runtime-input-status.jsonl"
CHAT_FILES_DIR = WORKSPACE_STATE_DIR / "chat-files"
MENU_KEY_DEBUG_PATH = ROUTER_INSTANCE_DIR / "ca-key-debug.log"
PLAN_ARTIFACTS_DIR = WORKSPACE_STATE_DIR / "plan-artifacts"
PID_PATH = ROUTER_INSTANCE_DIR / "router.pid"
ROUTER_EXTERNAL_TOKEN_PATH = ROUTER_INSTANCE_DIR / "router-external-token"
REMOTE_BRIDGE_TOKEN_PATH = ROUTER_INSTANCE_DIR / "remote-bridge-token"
ROUTER_CLIENTS_DIR = ROUTER_INSTANCE_DIR / "router-clients"
MODEL_LIST_CACHE_PATH = CONFIG_DIR / "model-list-cache.json"
MODEL_REGISTRY_PATH = CONFIG_DIR / "model-registry.json"
LAUNCH_STATE_PATH = CONFIG_DIR / "launch-state.json"
WEB_TOOLS_MCP_CONFIG = ROUTER_INSTANCE_DIR / "web-tools-mcp.json"
DUCKDUCKGO_MCP_CONFIG = ROUTER_INSTANCE_DIR / "duckduckgo-mcp.json"
ZAI_MCP_CONFIG = ROUTER_INSTANCE_DIR / "zai-mcp.json"
CODEX_PROCESS_DIR = ROUTER_INSTANCE_DIR / "codex-processes"
CODEX_PROMPTS_DIR_NAME = "prompts"
CHANNEL_LLM_CURSOR_PATH = WORKSPACE_STATE_DIR / "channel-llm-cursor.json"
CHANNEL_LLM_CLEAR_FLOOR_PATH = WORKSPACE_STATE_DIR / "channel-llm-clear-floor.json"
CHANNEL_LLM_LAUNCH_GUARD_PATH = WORKSPACE_STATE_DIR / "channel-llm-launch-guard.json"
CHANNEL_COMPACT_REQUEST_PATH = ROUTER_INSTANCE_DIR / "channel-compact-request.json"
RUNTIME_INTERACTION_PATH = ROUTER_INSTANCE_DIR / "runtime-interaction.json"
CHANNEL_STDIN_WAKE_CLAIMS_PATH = WORKSPACE_STATE_DIR / "channel-stdin-wake-claims.json"
# CLI-side assets (slash commands, Codex prompts, settings, statusline) live in
# the user's CLI profile.  An isolated test run must never rewrite or delete
# them: on 2026-09-18 the unit group ran a native-launch path that emptied
# ~/.claude/commands and removed every Ciel slash command, /import-session
# included, from the live profile.  Isolation therefore redirects the whole
# CLI profile surface into the isolated config directory.
CLI_ASSET_HOME = CONFIG_DIR if _TEST_STATE_ISOLATED else HOME
CLAUDE_GATEWAY_CACHE = CLI_ASSET_HOME / ".claude" / "cache" / "gateway-models.json"
CLAUDE_SETTINGS_PATH = CLI_ASSET_HOME / ".claude" / "settings.json"
CLAUDE_COMMANDS_DIR = CLI_ASSET_HOME / ".claude" / "commands"
CIEL_RUNTIME_STATUSLINE_PATH = (
    CONFIG_DIR / "ciel-runtime-statusline.py"
    if _TEST_STATE_ISOLATED
    else ciel_runtime_user_bin_dir() / "ciel-runtime-statusline.py"
)
NCP_ENV = platform_config_dir("nvd-claude-proxy") / ".env"
NCP_LOG = platform_config_dir("nvd-claude-proxy") / "proxy.log"


__all__ = [name for name in globals() if name.isupper() or name in {
    "agy_user_bin_dir", "ciel_runtime_user_bin_dir", "default_router_port",
    "path_with_ciel_runtime_user_dirs", "platform_config_dir", "platform_path", "release_current_launch_lease",
    "windows_appdata_root", "windows_local_appdata_root",
}]
