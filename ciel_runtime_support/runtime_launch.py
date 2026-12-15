from __future__ import annotations

import contextvars
import functools
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping
from dataclasses import dataclass

from ciel_runtime_support import dangerous_rm_auto_allow, launch_data_path
from ciel_runtime_support.claude_environment import CLAUDE_PROJECTED_ENV_KEYS, default_powershell_tool
from ciel_runtime_support.managed_tool_injection import should_inject_tool, codex_native_web_tool_overrides
from ciel_runtime_support import codex_loopback_resume
from ciel_runtime_support.codex_cli import codex_passthrough_first_non_option_index, codex_without_resume_command
from ciel_runtime_support.codex_config import codex_config_override_keys
from ciel_runtime_support.codex_runtime_statusline_launch import codex_runtime_statusline_args
from ciel_runtime_support.npm_runtime import codex_current_version
from ciel_runtime_support.codex_app_server_session import REMOTE_TUI_LAUNCH_MODE
from ciel_runtime_support.codex_session_repository import CodexSessionRepository, codex_sqlite_home
from ciel_runtime_support.codex_router_auth import authenticated_codex_command
from ciel_runtime_support.runtime_constants import (
    CLAUDE_SERVER_SIDE_WEB_TOOLS,
    CODEX_RUNTIME_API_KEY_ENV,
    PRELAUNCH_CANCEL,
    PRELAUNCH_LAUNCH_AGY,
    PRELAUNCH_LAUNCH_CLAUDE,
    PRELAUNCH_LAUNCH_CODEX,
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
    PRELAUNCH_LAUNCH_CODEX_REMOTE,
    ROUTED_COMPAT_PROMPT,
)
from ciel_runtime_support.runtime_paths import (
    CONFIG_DIR,
    LOG_PATH,
    ROUTER_BASE,
    ROUTER_INSTANCE_DIR,
    ROUTER_PORT_SELECTION_ELAPSED_MS,
    ROUTER_PORT_SELECTION_RESULT,
    WORKSPACE_STATE_DIR,
    release_current_launch_lease,
)
from ciel_runtime_support.runtime_session_restart import (
    SESSION_CONTROL_FLAGS,
    SessionRestartPorts,
    restart_claim_label,
    restart_notice_body,
    restart_request_after_exit,
    runtime_resume_command,
)
from ciel_runtime_support.session_resume_last import ResumeLastRequest, resume_last_requested
from ciel_runtime_support.startup_prompt_answers import STARTUP_AUTO_ANSWER_ENV
from ciel_runtime_support.workspace_mcp import renew_launch_command
from ciel_runtime_support.work_mode_launch import (claude_work_mode_args, codex_work_mode_args, work_mode_applies,
                                                   work_mode_launch_notice)
from ciel_runtime_support.web_endpoints import (
    current_web_workspace,
    web_backend_owned_by_workspace,
    web_backend_settings,
)


CLAUDE_CODE_GENERATED_GREEDY_OPTIONS = frozenset({"--mcp-config"})
LAUNCH_SLOW_PHASE_SECONDS = 1.0


def _launch_phase(
    runtime: str,
    phase: str,
    operation: Callable[[], Any],
    log: Callable[[str, str], Any],
    *,
    result: Callable[[Any], str] | None = None,
) -> Any:
    """Record one secret-free bounded launch phase."""

    started = time.monotonic()
    log("INFO", f"launch_phase_start runtime={runtime} phase={phase}")
    try:
        value = operation()
    except BaseException as exc:
        elapsed = max(0.0, time.monotonic() - started)
        log(
            "INFO",
            f"launch_phase_end runtime={runtime} phase={phase} elapsed_ms={int(elapsed * 1000)} "
            f"result=error error_type={type(exc).__name__}",
        )
        if elapsed >= LAUNCH_SLOW_PHASE_SECONDS:
            print(f"Ciel Runtime startup: {phase} failed after {elapsed:.1f}s.", flush=True)
        raise
    elapsed = max(0.0, time.monotonic() - started)
    outcome = result(value) if result is not None else "ok"
    log(
        "INFO",
        f"launch_phase_end runtime={runtime} phase={phase} elapsed_ms={int(elapsed * 1000)} result={outcome}",
    )
    if elapsed >= LAUNCH_SLOW_PHASE_SECONDS:
        print(f"Ciel Runtime startup: {phase} completed in {elapsed:.1f}s.", flush=True)
    return value


def _log_router_port_selection(runtime: str, log: Callable[[str, str], Any]) -> None:
    """Replay the import-time port selection once per launch attempt.

    It ran before any router log existed, so only its end is recorded.
    """

    attempt = _LAUNCH_ATTEMPT.get()
    if attempt is not None:
        if attempt.get("port_selection_logged"):
            return
        attempt["port_selection_logged"] = True
    log(
        "INFO",
        f"launch_phase_end runtime={runtime} phase=runtime_paths.router_port_select "
        f"elapsed_ms={ROUTER_PORT_SELECTION_ELAPSED_MS} result={ROUTER_PORT_SELECTION_RESULT}",
    )


# One launch (including a runtime the prelaunch menu dispatches to) shares one
# record of whether a child was started; it decides who may drop the lease.
_LAUNCH_ATTEMPT: contextvars.ContextVar[dict[str, bool] | None] = contextvars.ContextVar(
    "ciel_runtime_launch_attempt", default=None
)


def _child_session(runtime: str, transport: str, operation: Callable[[], int], log: Callable[[str, str], Any]) -> int:
    """Record the spawned child's lifetime; its exit is not startup progress."""

    attempt = _LAUNCH_ATTEMPT.get()
    started = time.monotonic()
    log("INFO", f"launch_phase_start runtime={runtime} phase=child_spawn transport={transport}")
    result = "error"
    try:
        rc = operation()
        if attempt is not None:
            # Returning from these launch transports proves the spawn path was
            # entered; a synchronous Popen failure raises instead.
            attempt["child_started"] = True
    except BaseException as exc:
        result = f"error error_type={type(exc).__name__}"
        raise
    else:
        result = f"exit_{rc}"
        return rc
    finally:
        log(
            "INFO",
            f"launch_phase_end runtime={runtime} phase=child_spawn transport={transport} "
            f"elapsed_ms={int(max(0.0, time.monotonic() - started) * 1000)} result={result}",
        )


def _guard_launch_lease(
    runtime: str, operation: Callable[[], int], log: Callable[[str, str], Any],
) -> int:
    """Run one launch; a failure before any child started drops our own lease.

    The lease otherwise lives as long as this launcher, which is what refuses a
    second launch of the same workspace. A post-spawn failure keeps it: the
    child or its managed router may still be running.
    """

    attempt = _LAUNCH_ATTEMPT.get()
    token = _LAUNCH_ATTEMPT.set({"child_started": False}) if attempt is None else None
    try:
        return operation()
    except BaseException as exc:
        if token is not None and not _LAUNCH_ATTEMPT.get()["child_started"]:
            try:
                released = release_current_launch_lease()
            except Exception as release_error:  # noqa: BLE001 - the launch failure is the error to report
                log(
                    "WARN",
                    f"launch_lease_release_failed runtime={runtime} "
                    f"error_type={type(release_error).__name__}",
                )
            else:
                log(
                    "INFO",
                    f"launch_lease_release runtime={runtime} cause={type(exc).__name__} "
                    f"result={'released' if released else 'not_owned'}",
                )
        raise
    finally:
        if token is not None:
            _LAUNCH_ATTEMPT.reset(token)


def _launch_lease_guarded(runtime: str) -> Callable[[Callable[..., int]], Callable[..., int]]:
    def decorate(function: Callable[..., int]) -> Callable[..., int]:
        @functools.wraps(function)
        def guarded(*args: Any, **kwargs: Any) -> int:
            routing = getattr(kwargs.get("services"), "routing", None)
            log = getattr(routing, "router_log", None) or (lambda _level, _message: None)
            return _guard_launch_lease(runtime, lambda: function(*args, **kwargs), log)

        return guarded

    return decorate


def web_backend_start_requested(config: dict[str, Any]) -> bool:
    if str(os.environ.get("CIEL_RUNTIME_WEB_START_REQUESTED") or "").lower() in {
        "1", "true", "yes", "on"
    }:
        return True
    settings = web_backend_settings(config, current_web_workspace())
    return settings.enabled and web_backend_owned_by_workspace(
        settings,
        current_web_workspace(),
    )


def router_mcp_enabled_for_launch(config: dict[str, Any], *, native: bool) -> bool:
    """Whether this launch attaches the router's own MCP server.

    The router MCP server carries the session control tools - restart_session
    (relaunch the CLI with --continue), compact_session, new_session,
    submit_input and llm_options - so routed launches attach it by default.  Native launches
    leave Claude Code's own backend untouched and keep the previous behavior;
    ``claude_code.router_mcp`` overrides either default.
    """

    section = config.get("claude_code")
    configured = section.get("router_mcp") if isinstance(section, dict) else None
    if configured is None:
        return not native
    return bool(configured)


def _session_backup_after_exit(*, restarting: bool, log: Callable[[str, str], Any] | None) -> None:
    """Back up the session the CLI just left (schedule options before_restart / on_session_end)."""

    try:
        from ciel_runtime_support.session_backup_service import after_cli_exit

        after_cli_exit(CONFIG_DIR, Path.cwd(), restarting=restarting, log=log)
    except Exception as error:  # noqa: BLE001 - a backup never blocks the restart or the exit
        if log is not None:
            log("WARN", f"session_backup_after_exit_failed error={type(error).__name__}: {error}")


def _trust_restart_folder(log: Callable[[str, str], Any] | None) -> None:
    """Claude Code relaunches without its folder-trust dialog (it stopped Celly's restarts)."""

    folder = Path.cwd()
    try:
        from ciel_runtime_support.claude_user_settings import trust_key, trust_restart_folder

        changed = trust_restart_folder(folder)
        if log is not None:
            log("INFO", f"claude_restart_folder_trusted key={trust_key(folder)} changed={str(changed).lower()}")
    except Exception as error:  # noqa: BLE001 - the restart goes ahead; the dialog may then appear
        if log is not None:
            log("WARN", f"claude_restart_folder_trust_failed error={type(error).__name__}: {error}")


def _restart_hold_active() -> bool:
    try:
        from ciel_runtime_support.restart_hold import current

        return current(ROUTER_INSTANCE_DIR, os.getpid()) is not None
    except Exception:  # noqa: BLE001 - only the notice wording depends on it
        return False


def _restart_takeover(request: Any, env: Mapping[str, str], log: Callable[[str, str], Any] | None) -> str:
    """Snapshot every worktree (non-destructive refs) and return the notice's takeover line."""

    try:
        from ciel_runtime_support.restart_takeover import notice_suffix, snapshot_all

        claude_config = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
        # The CLIs' own state is never project work, even inside the repository
        # (Celly's home folder is its repository).
        # Claude Code's native install also lives in the home folder
        # (~/.local/bin/claude.exe, ~/.local/share/claude: 759 MB in the
        # 2026-11-17 E2E, which made the home repository too large to snapshot).
        home = Path.home()
        state = [claude_config, home / ".claude", home / ".claude.json", home / ".codex", Path(CONFIG_DIR),
                 home / ".local" / "bin" / "claude", home / ".local" / "bin" / "claude.exe",
                 home / ".local" / "share" / "claude",
                 *(Path(env[key]) for key in ("CODEX_HOME",) if env.get(key))]
        manifest = snapshot_all(Path.cwd(), str(getattr(request, "id", "") or "restart"),
                                claude_config=claude_config, state_dir=ROUTER_INSTANCE_DIR, exclude=state)
        rows = manifest.get("worktrees") or []
        if log is not None:
            log("INFO", "restart_takeover_snapshot "
                f"worktrees={len(rows)} snapshots={sum(1 for row in rows if row.get('snapshot_ref'))} "
                f"errors={sum(1 for row in rows if row.get('error'))} "
                f"session_worktree={manifest.get('session_worktree') or '-'}")
        return notice_suffix(manifest)
    except Exception as error:  # noqa: BLE001 - a snapshot never blocks the restart
        if log is not None:
            log("WARN", f"restart_takeover_snapshot_failed error={type(error).__name__}: {error}")
        return ""


RESTART_HOLD_NOTE = "재시작 요청 이후 들어온 입력은 보관했다가 이 안내 앞에 순서대로 전달"


def claude_restart_takeover(request: Any, env: Mapping[str, str], log: Callable[[str, str], Any] | None) -> str:
    """Before a Claude relaunch: skip the trust dialog, snapshot the worktrees, word the takeover line."""

    _trust_restart_folder(log)
    takeover = _restart_takeover(request, env, log)
    if _restart_hold_active():
        takeover = " · ".join(part for part in (takeover, RESTART_HOLD_NOTE) if part)
    return takeover


def restart_relaunch_detail(restart: SessionRestartPorts, request: Any, env: Mapping[str, str],
                            log: Callable[[str, str], Any]) -> str:
    try:
        return str(restart.relaunch(request, env, log) or "")
    except Exception as exc:  # noqa: BLE001 - the restart goes ahead without the takeover line
        log("WARN", f"session_restart_relaunch_prepare_failed error={type(exc).__name__}: {exc}")
        return ""


def prepare_restart(restart: SessionRestartPorts, runtime: str, log: Callable[[str, str], None]) -> None:
    """Refresh what a relaunch reads (instruction files); a failure never blocks the restart."""

    try:
        restart.prepare(runtime)
    except Exception as exc:  # noqa: BLE001 - the restart goes ahead with the files on disk
        log("WARN", f"session_restart_prepare_failed runtime={runtime} error={type(exc).__name__}: {exc}")


def queue_restart_notice(
    restart: SessionRestartPorts,
    runtime: str,
    request: Any,
    log: Callable[[str, str], None],
    detail: str = "",
) -> int:
    """Queue the restart-complete notice the resumed session will receive.

    The notice travels the ordinary runtime-input path, so the relaunched
    session's own console proxy injects it once the process is up - a
    self-restart does not depend on the caller polling for readiness.
    """

    try:
        notice = restart.notice(
            restart_notice_body(
                runtime,
                source=str(getattr(request, "source", "") or ""),
                reason=str(getattr(request, "reason", "") or ""),
                resumed=bool(getattr(request, "resume", True)),
                detail=detail,
            )
        )
    except Exception as exc:
        log(
            "WARN",
            f"{runtime}_session_restart_notice_failed "
            f"error={type(exc).__name__}: {exc}",
        )
        return 0
    notice_id = int((notice or {}).get("id") or 0)
    log(
        "INFO",
        f"{runtime}_session_restart_notice_queued request_id={notice_id or '-'}",
    )
    return notice_id


@dataclass(frozen=True, slots=True)
class ClaudeLaunchConstants:
    CLAUDE_SERVER_SIDE_WEB_TOOLS: Any
    LOG_PATH: Any
    PRELAUNCH_CANCEL: Any
    PRELAUNCH_LAUNCH_AGY: Any
    PRELAUNCH_LAUNCH_CLAUDE: Any
    PRELAUNCH_LAUNCH_CODEX: Any
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER: Any
    PRELAUNCH_LAUNCH_CODEX_REMOTE: Any
    ROUTED_COMPAT_PROMPT: Any


def build_default_claude_launch_constants() -> ClaudeLaunchConstants:
    """Build immutable Claude launch policy constants at their owner boundary."""
    return ClaudeLaunchConstants(
        CLAUDE_SERVER_SIDE_WEB_TOOLS=CLAUDE_SERVER_SIDE_WEB_TOOLS,
        LOG_PATH=LOG_PATH,
        PRELAUNCH_CANCEL=PRELAUNCH_CANCEL,
        PRELAUNCH_LAUNCH_AGY=PRELAUNCH_LAUNCH_AGY,
        PRELAUNCH_LAUNCH_CLAUDE=PRELAUNCH_LAUNCH_CLAUDE,
        PRELAUNCH_LAUNCH_CODEX=PRELAUNCH_LAUNCH_CODEX,
        PRELAUNCH_LAUNCH_CODEX_APP_SERVER=PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
        PRELAUNCH_LAUNCH_CODEX_REMOTE=PRELAUNCH_LAUNCH_CODEX_REMOTE,
        ROUTED_COMPAT_PROMPT=ROUTED_COMPAT_PROMPT,
    )


@dataclass(frozen=True, slots=True)
class ClaudeLaunchProcess:
    _log_claude_command_for_diagnostics: Callable[..., Any]
    _subprocess_call_capturing_stderr: Callable[..., Any]
    env_bool: Callable[..., Any]
    env_vars: Callable[..., Any]
    file_size_or_zero: Callable[..., Any]
    path_with_ciel_runtime_user_dirs: Callable[..., Any]
    print_routed_claude_exit_diagnostics: Callable[..., Any]
    subprocess_call_with_channel_wake_proxy: Callable[..., Any]
    subprocess_call_with_child_pid_record: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeLaunchInstallation:
    find_executable: Callable[..., Any]
    install_ciel_runtime_slash_commands: Callable[..., Any]
    install_ciel_runtime_statusline: Callable[..., Any]
    install_claude_code_if_missing: Callable[..., Any]
    install_tool_guard_hooks: Callable[..., Any]
    disable_ciel_runtime_slash_commands_for_native: Callable[..., Any]
    launch_readiness_errors: Callable[..., Any]
    warn_if_multiple_ciel_runtime_installs: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeLaunchDispatch:
    launch_agy: Callable[..., Any]
    launch_codex: Callable[..., Any]
    launch_codex_app_server: Callable[..., Any]
    materialize_runtime_command: Callable[..., Any]
    run_ciel_runtime_update_check: Callable[..., Any]
    run_claude_update_check: Callable[..., Any]
    run_prelaunch_menu: Callable[..., Any]
    claude_launch_enabled_for_provider: Callable[..., Any]
    launch_codex_remote: Callable[..., Any] | None = None


@dataclass(frozen=True, slots=True)
class ClaudeLaunchConfig:
    load_config: Callable[..., Any]
    save_config: Callable[..., Any]
    get_current_provider: Callable[..., Any]
    ensure_current_model_from_provider_list: Callable[..., Any]
    ensure_model_cache_for_launch: Callable[..., Any]
    apply_launch_endpoint_policy: Callable[..., Any]
    provider_menu_label: Callable[..., Any]
    launch_mode_name: Callable[..., Any]
    current_launch_cwd_key: Callable[..., Any]
    # launch_data_path.LaunchDataPathResolver; None keeps every launch on the router.
    launch_data_path: Callable[..., Any] | None = None


@dataclass(frozen=True, slots=True)
class ClaudeLaunchRouting:
    anthropic_routed_enabled: Callable[..., Any]
    direct_native_anthropic_enabled: Callable[..., Any]
    cleanup_managed_services_for_provider: Callable[..., Any]
    ensure_managed_router_running_for_client: Callable[..., Any]
    reset_zai_mcp_config_if_inactive: Callable[..., Any]
    router_health_summary: Callable[..., Any]
    router_log: Callable[..., Any]
    start_router_if_needed: Callable[..., Any]
    run_with_router_lifetime: Callable[..., Any]
    record_launch_state_for_cwd: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeLaunchPolicy:
    append_claude_code_runtime_settings_args: Callable[..., Any]
    claude_supports_permission_mode_arg: Callable[..., Any]
    has_noninteractive_claude_args: Callable[..., Any]
    has_passthrough_option: Callable[..., Any]
    should_append_compat_prompt: Callable[..., Any]
    should_attach_web_search: Callable[..., Any]
    should_disallow_claude_server_side_web_tools: Callable[..., Any]
    should_fork_native_session_after_mode_switch: Callable[..., Any]
    should_insert_passthrough_option_boundary: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class ClaudeLaunchChannelDelivery:
    should_use_channel_llm_delivery: Callable[..., Any]
    should_use_channel_stdin_proxy: Callable[..., Any]
    channel_wake_submit_delay_seconds: Callable[..., Any]
    channel_wake_submit_retries: Callable[..., Any]
    set_channel_transcript_scope: Callable[..., Any]
    prepare_session_socket: Callable[..., str]
    configure_session_socket: Callable[[str | None], None]


@dataclass(frozen=True, slots=True)
class ClaudeLaunchMcpConfig:
    write_duckduckgo_mcp_config: Callable[..., Any]
    write_zai_mcp_config: Callable[..., Any]
    workspace_mcp: Any = None


@dataclass(frozen=True, slots=True)
class ClaudeLaunchServices:
    constants: ClaudeLaunchConstants
    process: ClaudeLaunchProcess
    installation: ClaudeLaunchInstallation
    dispatch: ClaudeLaunchDispatch
    config: ClaudeLaunchConfig
    routing: ClaudeLaunchRouting
    policy: ClaudeLaunchPolicy
    channel_delivery: ClaudeLaunchChannelDelivery
    mcp_config: ClaudeLaunchMcpConfig
    restart: SessionRestartPorts = SessionRestartPorts()


def _work_mode_args_index(cmd: list[str]) -> int:
    """Where the Work --plugin-dir pair goes: ahead of any session selector a
    relaunch added (--continue etc.), otherwise ahead of a bare ``--``."""

    for index, argument in enumerate(cmd):
        if argument == "--" or argument in SESSION_CONTROL_FLAGS or any(
            argument.startswith(f"{flag}=") for flag in SESSION_CONTROL_FLAGS if flag.startswith("--")
        ):
            return index
    return len(cmd)


def _direct_empty_stream_retries(environment: Mapping[str, str]) -> int:
    """The product-projected ciel-network-retry limit persisted in this launch's scope."""
    try:
        return max(0, min(10, int(environment.get("CIEL_RUNTIME_DIRECT_EMPTY_STREAM_RETRIES") or 0)))
    except (ValueError, TypeError, OverflowError):
        return 0


@_launch_lease_guarded("claude")
def run_claude(
    passthrough: list[str],
    skip_menu: bool = False,
    force_menu: bool = False,
    web_search_override: bool | None = None,
    update_check: bool = True,
    self_update_check: bool = True,
    *,
    services: ClaudeLaunchServices,
) -> int:
    CLAUDE_SERVER_SIDE_WEB_TOOLS = services.constants.CLAUDE_SERVER_SIDE_WEB_TOOLS
    LOG_PATH = services.constants.LOG_PATH
    PRELAUNCH_CANCEL = services.constants.PRELAUNCH_CANCEL
    PRELAUNCH_LAUNCH_AGY = services.constants.PRELAUNCH_LAUNCH_AGY
    PRELAUNCH_LAUNCH_CLAUDE = services.constants.PRELAUNCH_LAUNCH_CLAUDE
    PRELAUNCH_LAUNCH_CODEX = services.constants.PRELAUNCH_LAUNCH_CODEX
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER = services.constants.PRELAUNCH_LAUNCH_CODEX_APP_SERVER
    PRELAUNCH_LAUNCH_CODEX_REMOTE = services.constants.PRELAUNCH_LAUNCH_CODEX_REMOTE
    ROUTED_COMPAT_PROMPT = services.constants.ROUTED_COMPAT_PROMPT
    _log_claude_command_for_diagnostics = services.process._log_claude_command_for_diagnostics
    _subprocess_call_capturing_stderr = services.process._subprocess_call_capturing_stderr
    anthropic_routed_enabled = services.routing.anthropic_routed_enabled
    append_claude_code_runtime_settings_args = services.policy.append_claude_code_runtime_settings_args
    apply_launch_endpoint_policy = services.config.apply_launch_endpoint_policy
    claude_launch_enabled_for_provider = services.dispatch.claude_launch_enabled_for_provider
    claude_supports_permission_mode_arg = services.policy.claude_supports_permission_mode_arg
    cleanup_managed_services_for_provider = services.routing.cleanup_managed_services_for_provider
    current_launch_cwd_key = services.config.current_launch_cwd_key
    direct_native_anthropic_enabled = services.routing.direct_native_anthropic_enabled
    disable_ciel_runtime_slash_commands_for_native = services.installation.disable_ciel_runtime_slash_commands_for_native
    ensure_current_model_from_provider_list = services.config.ensure_current_model_from_provider_list
    ensure_managed_router_running_for_client = services.routing.ensure_managed_router_running_for_client
    ensure_model_cache_for_launch = services.config.ensure_model_cache_for_launch
    env_bool = services.process.env_bool
    env_vars = services.process.env_vars
    file_size_or_zero = services.process.file_size_or_zero
    find_executable = services.installation.find_executable
    get_current_provider = services.config.get_current_provider
    has_noninteractive_claude_args = services.policy.has_noninteractive_claude_args
    has_passthrough_option = services.policy.has_passthrough_option
    install_ciel_runtime_slash_commands = services.installation.install_ciel_runtime_slash_commands
    install_ciel_runtime_statusline = services.installation.install_ciel_runtime_statusline
    install_claude_code_if_missing = services.installation.install_claude_code_if_missing
    install_tool_guard_hooks = services.installation.install_tool_guard_hooks
    launch_agy = services.dispatch.launch_agy
    launch_codex = services.dispatch.launch_codex
    launch_codex_app_server = services.dispatch.launch_codex_app_server
    launch_mode_name = services.config.launch_mode_name
    launch_readiness_errors = services.installation.launch_readiness_errors
    load_config = services.config.load_config
    materialize_runtime_command = services.dispatch.materialize_runtime_command
    path_with_ciel_runtime_user_dirs = services.process.path_with_ciel_runtime_user_dirs
    print_routed_claude_exit_diagnostics = services.process.print_routed_claude_exit_diagnostics
    provider_menu_label = services.config.provider_menu_label
    record_launch_state_for_cwd = services.routing.record_launch_state_for_cwd
    reset_zai_mcp_config_if_inactive = services.routing.reset_zai_mcp_config_if_inactive
    restart_control = services.restart.new_control()
    router_health_summary = services.routing.router_health_summary
    router_log = services.routing.router_log
    run_ciel_runtime_update_check = services.dispatch.run_ciel_runtime_update_check
    run_claude_update_check = services.dispatch.run_claude_update_check
    run_prelaunch_menu = services.dispatch.run_prelaunch_menu
    run_with_router_lifetime = services.routing.run_with_router_lifetime
    save_config = services.config.save_config
    should_append_compat_prompt = services.policy.should_append_compat_prompt
    should_attach_web_search = services.policy.should_attach_web_search
    should_disallow_claude_server_side_web_tools = services.policy.should_disallow_claude_server_side_web_tools
    should_fork_native_session_after_mode_switch = services.policy.should_fork_native_session_after_mode_switch
    should_insert_passthrough_option_boundary = services.policy.should_insert_passthrough_option_boundary
    should_use_channel_llm_delivery = services.channel_delivery.should_use_channel_llm_delivery
    should_use_channel_stdin_proxy = services.channel_delivery.should_use_channel_stdin_proxy
    channel_wake_submit_delay_seconds = services.channel_delivery.channel_wake_submit_delay_seconds
    channel_wake_submit_retries = services.channel_delivery.channel_wake_submit_retries
    set_channel_transcript_scope = services.channel_delivery.set_channel_transcript_scope
    prepare_session_socket = services.channel_delivery.prepare_session_socket
    configure_session_socket = services.channel_delivery.configure_session_socket
    start_router_if_needed = services.routing.start_router_if_needed
    subprocess_call_with_channel_wake_proxy = services.process.subprocess_call_with_channel_wake_proxy
    subprocess_call_with_child_pid_record = services.process.subprocess_call_with_child_pid_record
    warn_if_multiple_ciel_runtime_installs = services.installation.warn_if_multiple_ciel_runtime_installs
    write_duckduckgo_mcp_config = services.mcp_config.write_duckduckgo_mcp_config
    write_zai_mcp_config = services.mcp_config.write_zai_mcp_config
    workspace_mcp = services.mcp_config.workspace_mcp
    if has_noninteractive_claude_args(passthrough):
        self_update_check = False
    _log_router_port_selection("claude", router_log)
    _launch_phase("claude", "install_diagnostics", warn_if_multiple_ciel_runtime_installs, router_log)
    _launch_phase(
        "claude", "self_update_check", lambda: run_ciel_runtime_update_check(enabled=self_update_check), router_log,
    )
    rc = run_prelaunch_menu(passthrough, skip_menu=skip_menu, force_menu=force_menu)
    if rc == PRELAUNCH_LAUNCH_CODEX:
        return launch_codex(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_AGY:
        return launch_agy(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_REMOTE:
        return services.dispatch.launch_codex_remote(
            passthrough, skip_menu=True, force_menu=False,
            update_check=update_check, self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_APP_SERVER:
        return launch_codex_app_server(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_CANCEL:
        return 0
    if rc not in (0, PRELAUNCH_LAUNCH_CLAUDE):
        return rc
    cfg = load_config()
    provider, pcfg = get_current_provider(cfg)
    for line in apply_launch_endpoint_policy(cfg, "claude"):
        print(line, flush=True)
    provider, pcfg = get_current_provider(cfg)
    if not claude_launch_enabled_for_provider(provider):
        print(f"Ciel Runtime launch blocked: Launch Claude Code is disabled while {provider_menu_label(provider, pcfg)} provider is selected.", flush=True)
        print("Use the matching Launch menu item or --ca-runtime agy|codex|codex-app-server.", flush=True)
        return 2
    blockers = launch_readiness_errors(cfg)
    # A key the remote startup response returned for this session satisfies a
    # missing-key blocker without being stored (startup_session_key).
    from .startup_session_key import STARTUP_SESSION_KEYS, transient_key_satisfies

    transient_session_key = transient_key_satisfies(blockers, provider)
    if blockers and not transient_session_key:
        print("Ciel Runtime launch blocked:", flush=True)
        for line in blockers:
            print(f"- {line}", flush=True)
        return 2
    if transient_session_key:
        print(f"Ciel Runtime: using a session API key from the remote startup response for {provider} "
              "(this session only, memory only, not stored).", flush=True)
    use_native_anthropic = direct_native_anthropic_enabled(provider, pcfg)
    use_router_mode = not use_native_anthropic
    launch_cwd_key = current_launch_cwd_key()
    fork_native_session, previous_launch_mode = should_fork_native_session_after_mode_switch(
        provider,
        pcfg,
        use_native_anthropic,
        passthrough,
        launch_cwd_key,
    )
    cleanup_managed_services_for_provider(provider, pcfg, cfg, quiet=True)
    env = os.environ.copy()
    env["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG_DIR)
    env["CIEL_RUNTIME_STATE_DIR"] = str(ROUTER_INSTANCE_DIR)
    env["CIEL_RUNTIME_WORKSPACE_STATE_DIR"] = str(WORKSPACE_STATE_DIR)
    env["CIEL_RUNTIME_LAUNCH_CWD"] = str(Path.cwd())
    env["PATH"] = path_with_ciel_runtime_user_dirs(env)
    # Build a clean child-process snapshot.  A wrapper or an earlier Ciel
    # launch may have exported provider/model-specific Claude settings into the
    # parent shell; omitted values must mean "use this launch's defaults", not
    # "inherit the previous model".
    for key in CLAUDE_PROJECTED_ENV_KEYS:
        env.pop(key, None)
    default_powershell_tool(env)
    launch_passthrough = list(passthrough)
    native_channel_bridge = False
    stdin_channel_proxy = should_use_channel_stdin_proxy(use_router_mode, launch_passthrough, cfg)
    llm_channel_delivery = should_use_channel_llm_delivery(use_router_mode, launch_passthrough, cfg)
    if use_native_anthropic and web_backend_start_requested(cfg):
        llm_channel_delivery = True
        stdin_channel_proxy = not has_noninteractive_claude_args(launch_passthrough)
    session_socket_target = (
        prepare_session_socket(cfg, launch_passthrough)
        if stdin_channel_proxy
        else ""
    )
    if transient_session_key and (use_native_anthropic or not session_socket_target):
        STARTUP_SESSION_KEYS.discard("unbindable_launch")
        print("Ciel Runtime launch blocked:", flush=True)
        print("- The session API key from the remote startup response can be used only by a routed "
              "Claude Code launch with its messaging socket; it was not stored or passed to the CLI.", flush=True)
        return 2
    manage_router_lifetime = False
    if use_router_mode or llm_channel_delivery:
        manage_router_lifetime = bool(_launch_phase("claude", "router_start", start_router_if_needed, router_log))
    elif web_backend_start_requested(cfg):
        manage_router_lifetime = bool(_launch_phase(
            "claude", "router_start", lambda: start_router_if_needed(replace_active_clients=True), router_log,
        ))
    # Orphaned Work fork leases (a crashed, closed or relaunched session's)
    # hold device slots until released; free the provable ones before the CLI
    # starts, so a new session's forks are not stuck on capacity.
    from .work_parallel_orphan_sweep import sweep_at_launch
    _launch_phase("claude", "work_orphan_sweep", lambda: sweep_at_launch(router_log), router_log,
                  result=lambda r: f"released={r['released']} kept={r['kept']} failed={r['failed']}")
    if not use_native_anthropic:
        _launch_phase("claude", "model_cache", lambda: ensure_model_cache_for_launch(provider, pcfg), router_log)
        selected, selection_lines = ensure_current_model_from_provider_list(provider, pcfg)
        if selection_lines:
            for line in selection_lines:
                print(line)
            save_config(cfg)
        if not selected:
            raise RuntimeError(
                f"No concrete model is selected for provider {provider}; choose a model from the provider model list before launching Claude Code."
            )
    def claude_channel_delivery() -> launch_data_path.ChannelDelivery:
        # Router-transport wakes are bare [ciel-wake] markers; only the messaging socket carries whole messages.
        return launch_data_path.ChannelDelivery(
            terminal_wake=bool(stdin_channel_proxy and llm_channel_delivery),
            whole_message="session_socket" if session_socket_target else "",
        )

    data_path = (
        launch_data_path.resolve(services.config.launch_data_path, "claude", provider, pcfg,
                                 channel=claude_channel_delivery())
        if use_router_mode
        else launch_data_path.ROUTER_PATH
    )
    launch_env = env_vars(cfg, data_path=data_path) if data_path.direct else env_vars(cfg)
    # A direct launch keeps the router's values for a restart without a gateway.
    launched_direct = data_path.direct
    explicit_claude_model = has_passthrough_option(
        launch_passthrough, "--model"
    )
    if explicit_claude_model:
        # A command-line model is the effective model for this child.  Do not
        # leak the persisted menu model's context/compaction snapshot into it;
        # without a resolved profile, Claude's own model defaults are the only
        # sound source of truth.
        for key in (
            "ANTHROPIC_MODEL",
            "ANTHROPIC_CUSTOM_MODEL_OPTION",
            "ANTHROPIC_CUSTOM_MODEL_OPTION_SUPPORTED_CAPABILITIES",
            "CIEL_RUNTIME_MODEL_ALIAS",
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
            "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
            "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
            "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
            "CLAUDE_CODE_EFFORT_LEVEL",
        ):
            launch_env.pop(key, None)
        router_log(
            "INFO",
            "claude_compaction_launch_snapshot skipped=explicit_model_override",
        )
    if not explicit_claude_model:
        router_log(
            "INFO",
            "claude_compaction_launch_snapshot "
            f"provider={provider} model={pcfg.get('current_model') or '-'} "
            f"context={launch_env.get('CLAUDE_CODE_MAX_CONTEXT_TOKENS') or '-'} "
            f"window={launch_env.get('CLAUDE_CODE_AUTO_COMPACT_WINDOW') or '-'} "
            f"percent={launch_env.get('CLAUDE_AUTOCOMPACT_PCT_OVERRIDE') or '-'}",
        )
    if use_native_anthropic:
        # Claude Native guarantee — strip every env var ciel-runtime (or a
        # prior ciel-runtime session) might have left behind that would change
        # Claude Code's default model selection, backend, advisor flow, or
        # other behavior. See env_vars() docstring for the contract.
        for key in (
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_MODEL",
            "ANTHROPIC_CUSTOM_MODEL_OPTION",
            "ANTHROPIC_CUSTOM_MODEL_OPTION_SUPPORTED_CAPABILITIES",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL_SUPPORTS",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL_SUPPORTED_CAPABILITIES",
            "ANTHROPIC_DEFAULT_OPUS_MODEL",
            "ANTHROPIC_DEFAULT_OPUS_MODEL_SUPPORTS",
            "ANTHROPIC_DEFAULT_OPUS_MODEL_SUPPORTED_CAPABILITIES",
            "ANTHROPIC_DEFAULT_SONNET_MODEL",
            "ANTHROPIC_DEFAULT_SONNET_MODEL_SUPPORTS",
            "ANTHROPIC_DEFAULT_SONNET_MODEL_SUPPORTED_CAPABILITIES",
            "CLAUDE_CODE_SUBAGENT_MODEL",
            "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY",
            "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS",
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
            "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
            "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
            "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE",
            "CLAUDE_CODE_EFFORT_LEVEL",
            "CLAUDE_CODE_DISABLE_TERMINAL_TITLE",
            "CLAUDE_CODE_ATTRIBUTION_HEADER",
            "CIEL_RUNTIME_ADVISOR_MODEL",
            "CIEL_RUNTIME_BYPASS_PERMISSIONS",
            "CIEL_RUNTIME_MODEL_ALIAS",
        ):
            env.pop(key, None)
            launch_env.pop(key, None)
        if "ANTHROPIC_API_KEY" in launch_env:
            env.pop("ANTHROPIC_AUTH_TOKEN", None)
        router_log(
            "INFO",
            "claude_native_launch model=<defer-to-claude-code> advisor=off backend=<default-anthropic>",
        )
        disable_ciel_runtime_slash_commands_for_native()
    elif anthropic_routed_enabled(provider, pcfg):
        router_log(
            "INFO",
            "claude_anthropic_routed_launch backend=ciel-runtime-router upstream=anthropic",
        )
    env.update(launch_env)
    removal_waiver = dangerous_rm_auto_allow.apply_launch_env(cfg, env)
    if removal_waiver:
        router_log("INFO", f"claude_dangerous_rm_auto_allow env={dangerous_rm_auto_allow.ENV_NAME}=1 "
                           f"{dangerous_rm_auto_allow.WAIVER_ENV_NAME}=1 permission_request_hook=withheld")
    if not use_native_anthropic:
        preserve_anthropic_auth = anthropic_routed_enabled(provider, pcfg)
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            if key not in launch_env and not preserve_anthropic_auth:
                env.pop(key, None)
        install_ciel_runtime_slash_commands(include_advisor=provider != "anthropic")
        install_tool_guard_hooks(without_permission_request=removal_waiver)
        install_ciel_runtime_statusline()
    claude = install_claude_code_if_missing()
    if not claude:
        raise RuntimeError(
            "claude executable was not found in PATH or the Ciel Runtime user bin directories, "
            "and automatic install of @anthropic-ai/claude-code did not make it available"
        )
    updated_claude = _launch_phase(
        "claude", "cli_update_check", lambda: run_claude_update_check(claude, enabled=update_check), router_log,
    )
    if isinstance(updated_claude, str) and updated_claude:
        claude = updated_claude
    claude = find_executable("claude") or claude
    extra_args: list[str] = []
    mcp_config_paths: list[str] = []
    reset_zai_mcp_config_if_inactive(provider)
    zai_mcp_config = write_zai_mcp_config(provider, pcfg)
    if zai_mcp_config:
        mcp_config_paths.append(str(zai_mcp_config))
    if should_inject_tool(native=provider == "anthropic", mode="non_native") and should_attach_web_search(provider, cfg, web_search_override):
        mcp_config_paths.append(str(write_duckduckgo_mcp_config(cfg)))
    claude_router_mcp = {"ciel-runtime-router": {
        "transport": "streamable_http", "url": f"{ROUTER_BASE}/ca/mcp",
        "runtimes": ["claude"],
    }} if (
        (llm_channel_delivery and web_backend_start_requested(cfg))
        or router_mcp_enabled_for_launch(cfg, native=use_native_anthropic)
    ) else None
    workspace_mcp_launch = _launch_phase(
        "claude",
        "mcp_projection",
        lambda: workspace_mcp.prepare(
            "claude", cfg, env, injected_servers=claude_router_mcp, native=provider == "anthropic"
        ) if workspace_mcp is not None else None,
        router_log,
        result=lambda value: "prepared" if value is not None and value.active else "none",
    )
    if workspace_mcp_launch is not None:
        mcp_config_paths.extend(str(path) for path in workspace_mcp_launch.claude_config_paths)
    claude_passthrough = list(launch_passthrough)
    if mcp_config_paths:
        extra_args.extend(["--mcp-config", *mcp_config_paths])
    if should_append_compat_prompt(provider, pcfg, cfg) and not has_passthrough_option(launch_passthrough, "--system-prompt"):
        extra_args.extend(["--append-system-prompt", ROUTED_COMPAT_PROMPT])
    if session_socket_target and not has_passthrough_option(
        launch_passthrough, "--messaging-socket-path"
    ):
        extra_args.extend(["--messaging-socket-path", session_socket_target])
    runtime_settings_config = dict(pcfg)
    runtime_settings_config["_ciel_session_socket_enabled"] = bool(session_socket_target)
    append_claude_code_runtime_settings_args(
        extra_args, launch_passthrough, provider, runtime_settings_config
    )
    from .claude_network_retry import launch_args as network_retry_args
    direct_network_args = network_retry_args(provider, env, native=use_native_anthropic)
    extra_args.extend(direct_network_args)
    work_mode_args = claude_work_mode_args(
        cfg, native=use_native_anthropic, router_mcp_attached=claude_router_mcp is not None
    )
    if work_mode_args:
        extra_args.extend(work_mode_args)
        # The Work mod and, when packaged, its fork gate: one --plugin-dir pair each.
        router_log("INFO", "claude_work_mode plugin_dirs=" + ",".join(work_mode_args[1::2]))
    if fork_native_session:
        session_id = str(uuid.uuid4())
        extra_args.extend(["--session-id", session_id])
        router_log(
            "INFO",
            f"claude_native_session_boundary previous_mode={previous_launch_mode} cwd={launch_cwd_key} session_id={session_id}",
        )
    bypass_permission_mode = (
        not use_native_anthropic
        and not has_passthrough_option([*extra_args, *claude_passthrough], "--permission-mode")
        and claude_supports_permission_mode_arg(claude)
    )
    disallowed_tools = ""
    if (
        should_disallow_claude_server_side_web_tools(provider, pcfg, use_native_anthropic)
        and not has_passthrough_option([*extra_args, *claude_passthrough], "--disallowedTools", "--disallowed-tools")
    ):
        disallowed_tools = ",".join(CLAUDE_SERVER_SIDE_WEB_TOOLS)
    model = env.get("CIEL_RUNTIME_MODEL_ALIAS")
    try:
        cmd, env = materialize_runtime_command(
            "claude",
            claude,
            env,
            provider,
            pcfg,
            mode="native" if use_native_anthropic else "routed",
            protocol="anthropic_messages",
            cwd=Path.cwd(),
            enable_channels=bool(stdin_channel_proxy or native_channel_bridge or llm_channel_delivery),
            passthrough=claude_passthrough,
            options={
                "bypass_permission_mode": bypass_permission_mode,
                "disallowed_tools": disallowed_tools,
                "model": model or "",
                "extra_args": tuple(extra_args),
                "passthrough_boundary": should_insert_passthrough_option_boundary(extra_args, claude_passthrough),
            },
        )
    except Exception:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)
        raise
    _log_claude_command_for_diagnostics(cmd, env)
    record_launch_state_for_cwd(
        launch_cwd_key,
        provider,
        launch_mode_name(provider, pcfg, use_native_anthropic),
        str(pcfg.get("current_model") or env.get("CIEL_RUNTIME_MODEL_ALIAS") or ""),
    )
    launch_log_offset = file_size_or_zero(LOG_PATH)
    capture_stderr = env_bool(os.environ.get("CIEL_RUNTIME_CAPTURE_CC_STDERR"), False)
    transcript_session_id = _claude_explicit_session_id([str(argument or "") for argument in cmd])

    # Whether the last run_claude_process handed the restart control to its
    # transport; only such a launch can be restarted after its child ends.
    restart_supervised = False
    # The startup key is handed over once, by the first run of this launch; a
    # supervised restart finds the holder empty and keeps whatever the router
    # already holds for the session (session_api_key_vault).
    startup_key_staged = False

    def run_claude_process() -> int:
        nonlocal restart_supervised, startup_key_staged
        restart_supervised = False
        rc = 1
        try:
            configure_session_socket(session_socket_target or None)
            set_channel_transcript_scope(
                "claude",
                cwd=Path.cwd(),
                session_id=transcript_session_id or None,
                messaging_socket_path=session_socket_target or None,
                request_identity=use_router_mode and not launched_direct,
                direct_empty_stream_retries=_direct_empty_stream_retries(env),
            )
            if use_router_mode and not ensure_managed_router_running_for_client():
                print(
                    "Ciel Runtime warning: local router health check failed immediately before launching Claude Code.",
                    flush=True,
                )
                print(f"  {router_health_summary()}", flush=True)
            # The startup key goes to the router for this launch epoch and
            # socket only; the CLI never sees it (no env, no argv).
            handoff = STARTUP_SESSION_KEYS.stage(
                provider, session_socket_target, bool(use_router_mode and not launched_direct)
            )
            if handoff.startswith("refused:") and not transient_session_key:
                print(f"Ciel Runtime: the session API key from the remote startup response was not used "
                      f"({handoff.partition(':')[2]}); nothing was stored.", flush=True)
            if handoff == "staged":
                startup_key_staged = True
            elif transient_session_key and not startup_key_staged:
                print("Ciel Runtime launch blocked:", flush=True)
                print(f"- The session API key could not be handed to the local router ({handoff}); "
                      "it was dropped and nothing was stored.", flush=True)
                rc = 2
                return rc
            if stdin_channel_proxy:
                restart_supervised = True
                rc = _child_session("claude", "channel_proxy", lambda: subprocess_call_with_channel_wake_proxy(
                    cmd,
                    env,
                    wake_for_llm_delivery=llm_channel_delivery,
                    channel_wake_submit_retries=channel_wake_submit_retries(),
                    channel_wake_confirm_submit=True,
                    channel_wake_bracketed_paste=True,
                    channel_wake_submit_delay_seconds=channel_wake_submit_delay_seconds(),
                    tracked_child_pid_path=(
                        workspace_mcp_launch.child_record_path
                        if workspace_mcp_launch is not None else None
                    ),
                    restart_poll=restart_control.incoming,
                    restart_state=restart_control,
                    session_command_runtime="claude",
                ), router_log)
            elif workspace_mcp_launch is not None and workspace_mcp_launch.active:
                restart_supervised = True
                rc = _child_session("claude", "direct", lambda: subprocess_call_with_child_pid_record(
                    cmd,
                    env,
                    workspace_mcp_launch.child_record_path,
                    restart_poll=restart_control.incoming,
                    restart_state=restart_control,
                ), router_log)
            elif capture_stderr:
                rc = _child_session("claude", "stderr_capture", lambda: _subprocess_call_capturing_stderr(cmd, env), router_log)
            elif has_noninteractive_claude_args(launch_passthrough):
                # A one-shot print run (-p/--print) has no session to restart.
                rc = _child_session("claude", "print", lambda: subprocess.call(cmd, env=env), router_log)
            else:
                restart_supervised = True
                rc = _child_session("claude", "direct", lambda: subprocess_call_with_child_pid_record(
                    cmd,
                    env,
                    None,
                    restart_poll=restart_control.incoming,
                    restart_state=restart_control,
                ), router_log)
            return rc
        finally:
            configure_session_socket(None)
            if use_router_mode:
                print_routed_claude_exit_diagnostics(rc, provider, pcfg, log_offset=launch_log_offset)

    socket_path_owned = bool(session_socket_target) and not has_passthrough_option(
        launch_passthrough, "--messaging-socket-path"
    )

    def fresh_session_socket() -> None:
        """Give a relaunched Claude Code a socket path of its own.

        Reusing the path lets the new instance start while the old one still
        holds it; it then publishes no session key and socket delivery stops
        (Emily 2026-10-04, reproduced with Claude Code 2.1.289).
        """

        nonlocal session_socket_target
        if not socket_path_owned or "--messaging-socket-path" not in cmd:
            return
        index = cmd.index("--messaging-socket-path") + 1
        if index >= len(cmd):
            return
        session_socket_target = prepare_session_socket(cfg, launch_passthrough)
        cmd[index] = session_socket_target
        router_log("INFO", f"claude_session_socket_renewed target={session_socket_target}")

    def renew_claude_mcp() -> None:
        """A restarted Claude Code gets a new workspace MCP launch (servers re-read from the config)."""

        nonlocal workspace_mcp_launch
        if workspace_mcp is None:
            return
        previous = workspace_mcp_launch
        workspace_mcp_launch = workspace_mcp.renew(
            previous, "claude", load_config(), env, injected_servers=claude_router_mcp, native=provider == "anthropic",
        )
        cmd[:] = renew_launch_command(cmd, previous, workspace_mcp_launch)

    def reselect_claude_data_path() -> None:
        """A restarted direct launch picks a gateway again (the router when none is healthy).

        Its model ids stay upstream ids, which the router accepts as well as its
        aliases; a launch that started on the router keeps it until relaunch.
        """

        if not launched_direct:
            return
        providers = load_config().get("providers")
        current = providers.get(provider) if isinstance(providers, dict) else None
        route = launch_data_path.resolve(
            services.config.launch_data_path, "claude", provider, current if isinstance(current, dict) else pcfg,
            channel=claude_channel_delivery(),
        )
        fresh_cfg = load_config()
        # Rebuild model aliases, limits and capability metadata as well as URL/auth.
        snapshot = env_vars(fresh_cfg, data_path=route) if route.direct else env_vars(fresh_cfg)
        for key in CLAUDE_PROJECTED_ENV_KEYS:
            env.pop(key, None)
        env.update(snapshot)
        if "--model" in cmd and not explicit_claude_model:
            cmd[cmd.index("--model") + 1] = snapshot.get("CIEL_RUNTIME_MODEL_ALIAS", "")
        if route.direct:
            os.environ[launch_data_path.ACTIVE_ENV] = "1"
        else:
            os.environ.pop(launch_data_path.ACTIVE_ENV, None)

    def run_claude_session() -> int:
        nonlocal work_mode_args, direct_network_args
        handled: set[str] = set()
        if resume_last_requested():
            queue_restart_notice(services.restart, "claude", ResumeLastRequest(), router_log)
        while True:
            # Reapply the current global choice to every child, including a
            # routed/native relaunch that keeps its existing model endpoint.
            current_config = load_config()
            feedback = current_config.get("claude_feedback_drafts") is True
            env["CLAUDE_CODE_SEND_FEEDBACK"] = "1" if feedback else "0"
            if direct_network_args:
                for index in range(len(cmd) - 1):
                    if cmd[index:index + 2] == direct_network_args:
                        del cmd[index:index + 2]
                        break
            direct_network_args = network_retry_args(provider, env, native=use_native_anthropic)
            if direct_network_args:
                cmd[_work_mode_args_index(cmd):_work_mode_args_index(cmd)] = direct_network_args
            if work_mode_args:
                # The Work args are inserted as one contiguous run (the mod's
                # pair, then the fork gate's), so they are removed as one.
                width = len(work_mode_args)
                for index in range(len(cmd) - width + 1):
                    if cmd[index:index + width] == work_mode_args:
                        del cmd[index:index + width]
                        break
            refreshed_work_args = claude_work_mode_args(
                current_config, native=use_native_anthropic, router_mcp_attached=claude_router_mcp is not None,
            )
            if refreshed_work_args:
                work_index = _work_mode_args_index(cmd)
                cmd[work_index:work_index] = refreshed_work_args
            work_mode_args = refreshed_work_args
            restart_control.reset()
            rc = run_claude_process()
            # The transport returned, so this child is gone: any wake it owned
            # can no longer be confirmed. Reconcile before the next launch
            # scope overrides the epoch (Sarah 2026-10-20 interrupted input).
            try:
                services.restart.child_exited(True)
            except Exception as exc:  # noqa: BLE001 - reconciliation never blocks the exit path
                router_log("WARN", f"channel_wake_child_exit_reconcile_failed error={type(exc).__name__}: {exc}")
            # The transport stops polling once the child has ended: a request
            # queued meanwhile, or one held for the running turn, is taken here.
            request = (
                restart_request_after_exit(restart_control)
                if restart_supervised
                else restart_control.request
            )
            if request is None or request.id in handled:
                _session_backup_after_exit(restarting=False, log=router_log)
                return rc
            handled.add(request.id)
            _session_backup_after_exit(restarting=True, log=router_log)
            # Nobody is at the keyboard: answer the startup dialogs, and keep
            # the folder-trust dialog from appearing at all.
            os.environ[STARTUP_AUTO_ANSWER_ENV] = "1"
            # Folder trust, non-destructive worktree snapshot refs and the
            # takeover line for the resumed session (user decision 2026-11-17).
            takeover = restart_relaunch_detail(services.restart, request, env, router_log)
            if request.resume:
                cmd[:] = runtime_resume_command(cmd, "claude")
            fresh_session_socket()
            renew_claude_mcp()
            reselect_claude_data_path()
            prepare_restart(services.restart, "claude", router_log)
            queue_restart_notice(services.restart, "claude", request, router_log, takeover)
            print(
                "Ciel Runtime: restarting Claude Code "
                f"source={request.source or '-'} reason={request.reason or '-'}",
                flush=True,
            )
            router_log(
                "INFO",
                f"claude_session_restart exit_code={rc} source={request.source or '-'} "
                f"reason={request.reason or '-'} resumed={str(bool(request.resume)).lower()} "
                f"request_id={request.id} claim={restart_claim_label(restart_control)}",
            )

    try:
        return run_with_router_lifetime(lambda: launch_data_path.run_with_delivery_path(data_path, run_claude_session), manage_router_lifetime)
    finally:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)



@dataclass(frozen=True, slots=True)
class CodexLaunchConstants:
    CODEX_RUNTIME_API_KEY_ENV: Any
    CONFIG_DIR: Any
    PRELAUNCH_CANCEL: Any
    PRELAUNCH_LAUNCH_AGY: Any
    PRELAUNCH_LAUNCH_CLAUDE: Any
    PRELAUNCH_LAUNCH_CODEX: Any
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER: Any
    PRELAUNCH_LAUNCH_CODEX_REMOTE: Any


def build_default_codex_launch_constants() -> CodexLaunchConstants:
    """Build immutable Codex and App Server launch constants."""
    return CodexLaunchConstants(
        CODEX_RUNTIME_API_KEY_ENV=CODEX_RUNTIME_API_KEY_ENV,
        CONFIG_DIR=CONFIG_DIR,
        PRELAUNCH_CANCEL=PRELAUNCH_CANCEL,
        PRELAUNCH_LAUNCH_AGY=PRELAUNCH_LAUNCH_AGY,
        PRELAUNCH_LAUNCH_CLAUDE=PRELAUNCH_LAUNCH_CLAUDE,
        PRELAUNCH_LAUNCH_CODEX=PRELAUNCH_LAUNCH_CODEX,
        PRELAUNCH_LAUNCH_CODEX_APP_SERVER=PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
        PRELAUNCH_LAUNCH_CODEX_REMOTE=PRELAUNCH_LAUNCH_CODEX_REMOTE,
    )


@dataclass(frozen=True, slots=True)
class CodexLaunchProcess:
    _channel_wake_enter_env_is_fixed: Callable[..., Any]
    _codex_channel_wake_submit_delay_seconds: Callable[..., Any]
    _codex_channel_wake_submit_retries: Callable[..., Any]
    _log_codex_command_for_diagnostics: Callable[..., Any]
    _set_channel_transcript_scope: Callable[..., Any]
    codex_process_record_path: Callable[..., Any]
    path_with_ciel_runtime_user_dirs: Callable[..., Any]
    subprocess_call_with_channel_wake_proxy: Callable[..., Any]
    terminate_existing_codex_processes_for_launch: Callable[..., Any]
    terminate_existing_router_clients_for_launch: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexLaunchCliPolicy:
    codex_alternate_screen_compat_args: Callable[..., Any]
    codex_current_model_cli_args: Callable[..., Any]
    codex_help_requested: Callable[..., Any]
    codex_native_routed_config_args: Callable[..., Any]
    codex_passthrough_args_for_launch: Callable[..., Any]
    codex_passthrough_has_command: Callable[..., Any]
    codex_resume_picker_requested: Callable[..., Any]
    codex_resume_with_session_id: Callable[..., Any]
    codex_runtime_config_args: Callable[..., Any]
    codex_yolo_launch_args: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexLaunchConfig:
    apply_launch_endpoint_policy: Callable[..., Any]
    current_alias: Callable[..., Any]
    current_launch_cwd_key: Callable[..., Any]
    ensure_model_cache_for_launch: Callable[..., Any]
    get_current_provider: Callable[..., Any]
    load_config: Callable[..., Any]
    provider_mode_label: Callable[..., Any]
    record_launch_state_for_cwd: Callable[..., Any]
    codex_runtime_model_catalog_args: Callable[..., Any]
    workspace_mcp: Any = None


@dataclass(frozen=True, slots=True)
class CodexLaunchInstallation:
    disable_ciel_runtime_codex_prompts_for_native: Callable[..., Any]
    find_executable: Callable[..., Any]
    install_ciel_runtime_codex_prompts: Callable[..., Any]
    install_codex_if_missing: Callable[..., Any]
    warn_if_multiple_ciel_runtime_installs: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexLaunchDispatch:
    launch_agy: Callable[..., Any]
    launch_claude: Callable[..., Any]
    launch_codex_app_server: Callable[..., Any]
    log_codex_passthrough_mapping: Callable[..., Any]
    materialize_runtime_command: Callable[..., Any]
    run_ciel_runtime_update_check: Callable[..., Any]
    run_codex_update_check: Callable[..., Any]
    run_prelaunch_menu: Callable[..., Any]
    launch_codex_remote: Callable[..., Any] | None = None


@dataclass(frozen=True, slots=True)
class CodexLaunchRouting:
    cleanup_managed_services_for_provider: Callable[..., Any]
    codex_routed_enabled: Callable[..., Any]
    direct_native_codex_enabled: Callable[..., Any]
    launch_readiness_errors: Callable[..., Any]
    native_codex_enabled: Callable[..., Any]
    run_with_router_lifetime: Callable[..., Any]
    start_router_if_needed: Callable[..., Any]
    router_log: Callable[..., Any] = lambda *_args, **_kwargs: None


@dataclass(frozen=True, slots=True)
class CodexLaunchChannel:
    channel_delivery_mode: Callable[..., Any]
    codex_mcp_native_http_compat_args: Callable[..., Any]
    select_codex_resume_session: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexLaunchServices:
    constants: CodexLaunchConstants
    process: CodexLaunchProcess
    cli_policy: CodexLaunchCliPolicy
    config: CodexLaunchConfig
    installation: CodexLaunchInstallation
    dispatch: CodexLaunchDispatch
    routing: CodexLaunchRouting
    channel: CodexLaunchChannel
    restart: SessionRestartPorts = SessionRestartPorts()
    # launch_data_path.LaunchDataPathResolver; None keeps every launch on the router.
    data_path: Callable[..., Any] | None = None


def _claude_explicit_session_id(cmd: list[str]) -> str:
    """The session the child will write, when the command names it.

    ``--session-id`` names it outright. ``--resume <id>`` keeps that id
    unless ``--fork-session`` asks Claude Code 2.1.303 for a new one; a bare
    ``--resume``/``--continue`` picks a session the launcher does not know.
    """

    def value(flags: tuple[str, ...]) -> str:
        for index, text in enumerate(cmd):
            if text in flags and index + 1 < len(cmd) and not cmd[index + 1].startswith("-"):
                return cmd[index + 1].strip()
            for flag in flags:
                if flag.startswith("--") and text.startswith(flag + "="):
                    return text.partition("=")[2].strip()
        return ""

    explicit = value(("--session-id",))
    if explicit or "--fork-session" in cmd:
        return explicit
    return value(("--resume", "-r"))


def _codex_explicit_resume_session_id(passthrough: list[str]) -> str:
    for index, raw in enumerate(passthrough):
        if str(raw) not in {"resume", "fork"}:
            continue
        if index + 1 >= len(passthrough):
            return ""
        value = str(passthrough[index + 1]).strip()
        return value if value and not value.startswith("-") else ""
    return ""


def _reselect_codex_data_path(
    resolver: Any,
    runtime: str,
    provider: str,
    pcfg: dict[str, Any],
    load_config: Callable[..., Any],
    cmd: list[str],
    env: dict[str, str],
    *,
    channel: launch_data_path.ChannelDelivery | None = None,
) -> list[str]:
    """A restarted direct Codex launch: a gateway picked again, or the router when none is healthy.

    The model stays the upstream id, which the router also accepts.
    """

    providers = load_config().get("providers")
    current = providers.get(provider) if isinstance(providers, dict) else None
    route = launch_data_path.resolve(resolver, runtime, provider, current if isinstance(current, dict) else pcfg,
                                     channel=channel)
    if route.direct:
        env[launch_data_path.GATEWAY_API_KEY_ENV] = route.api_key
        return launch_data_path.codex_provider_command(
            cmd, launch_data_path.DIRECT_PROVIDER_ID, route.endpoint, launch_data_path.GATEWAY_API_KEY_ENV,
            request_max_retries=route.request_max_retries,
        )
    env[CODEX_RUNTIME_API_KEY_ENV] = env.get(CODEX_RUNTIME_API_KEY_ENV) or "ciel-runtime-router-local-key"
    routed = launch_data_path.codex_provider_command(cmd, launch_data_path.DIRECT_PROVIDER_ID, ROUTER_BASE, CODEX_RUNTIME_API_KEY_ENV,
                                                     request_max_retries=0)
    return authenticated_codex_command(routed, env, ROUTER_BASE)


@_launch_lease_guarded("codex")
def run_codex(
    passthrough: list[str],
    skip_menu: bool = False,
    force_menu: bool = False,
    update_check: bool = True,
    self_update_check: bool = True,
    *,
    services: CodexLaunchServices,
) -> int:
    CODEX_RUNTIME_API_KEY_ENV = services.constants.CODEX_RUNTIME_API_KEY_ENV
    CONFIG_DIR = services.constants.CONFIG_DIR
    PRELAUNCH_CANCEL = services.constants.PRELAUNCH_CANCEL
    PRELAUNCH_LAUNCH_AGY = services.constants.PRELAUNCH_LAUNCH_AGY
    PRELAUNCH_LAUNCH_CLAUDE = services.constants.PRELAUNCH_LAUNCH_CLAUDE
    PRELAUNCH_LAUNCH_CODEX = services.constants.PRELAUNCH_LAUNCH_CODEX
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER = services.constants.PRELAUNCH_LAUNCH_CODEX_APP_SERVER
    PRELAUNCH_LAUNCH_CODEX_REMOTE = services.constants.PRELAUNCH_LAUNCH_CODEX_REMOTE
    _channel_wake_enter_env_is_fixed = services.process._channel_wake_enter_env_is_fixed
    _codex_channel_wake_submit_delay_seconds = services.process._codex_channel_wake_submit_delay_seconds
    _codex_channel_wake_submit_retries = services.process._codex_channel_wake_submit_retries
    _log_codex_command_for_diagnostics = services.process._log_codex_command_for_diagnostics
    _set_channel_transcript_scope = services.process._set_channel_transcript_scope
    apply_launch_endpoint_policy = services.config.apply_launch_endpoint_policy
    channel_delivery_mode = services.channel.channel_delivery_mode
    cleanup_managed_services_for_provider = services.routing.cleanup_managed_services_for_provider
    codex_alternate_screen_compat_args = services.cli_policy.codex_alternate_screen_compat_args
    codex_current_model_cli_args = services.cli_policy.codex_current_model_cli_args
    codex_help_requested = services.cli_policy.codex_help_requested
    codex_mcp_native_http_compat_args = services.channel.codex_mcp_native_http_compat_args
    codex_native_routed_config_args = services.cli_policy.codex_native_routed_config_args
    codex_passthrough_args_for_launch = services.cli_policy.codex_passthrough_args_for_launch
    codex_passthrough_has_command = services.cli_policy.codex_passthrough_has_command
    codex_process_record_path = services.process.codex_process_record_path
    codex_restart_control = services.restart.new_control()
    codex_resume_picker_requested = services.cli_policy.codex_resume_picker_requested
    codex_resume_with_session_id = services.cli_policy.codex_resume_with_session_id
    codex_routed_enabled = services.routing.codex_routed_enabled
    codex_runtime_config_args = services.cli_policy.codex_runtime_config_args
    codex_runtime_model_catalog_args = services.config.codex_runtime_model_catalog_args
    router_log = services.routing.router_log
    workspace_mcp = services.config.workspace_mcp
    codex_yolo_launch_args = services.cli_policy.codex_yolo_launch_args
    current_alias = services.config.current_alias
    current_launch_cwd_key = services.config.current_launch_cwd_key
    direct_native_codex_enabled = services.routing.direct_native_codex_enabled
    disable_ciel_runtime_codex_prompts_for_native = services.installation.disable_ciel_runtime_codex_prompts_for_native
    ensure_model_cache_for_launch = services.config.ensure_model_cache_for_launch
    find_executable = services.installation.find_executable
    get_current_provider = services.config.get_current_provider
    install_ciel_runtime_codex_prompts = services.installation.install_ciel_runtime_codex_prompts
    install_codex_if_missing = services.installation.install_codex_if_missing
    launch_agy = services.dispatch.launch_agy
    launch_claude = services.dispatch.launch_claude
    launch_codex_app_server = services.dispatch.launch_codex_app_server
    launch_readiness_errors = services.routing.launch_readiness_errors
    load_config = services.config.load_config
    log_codex_passthrough_mapping = services.dispatch.log_codex_passthrough_mapping
    materialize_runtime_command = services.dispatch.materialize_runtime_command
    native_codex_enabled = services.routing.native_codex_enabled
    path_with_ciel_runtime_user_dirs = services.process.path_with_ciel_runtime_user_dirs
    provider_mode_label = services.config.provider_mode_label
    record_launch_state_for_cwd = services.config.record_launch_state_for_cwd
    run_ciel_runtime_update_check = services.dispatch.run_ciel_runtime_update_check
    run_codex_update_check = services.dispatch.run_codex_update_check
    run_prelaunch_menu = services.dispatch.run_prelaunch_menu
    run_with_router_lifetime = services.routing.run_with_router_lifetime
    select_codex_resume_session = services.channel.select_codex_resume_session
    start_router_if_needed = services.routing.start_router_if_needed
    subprocess_call_with_channel_wake_proxy = services.process.subprocess_call_with_channel_wake_proxy
    terminate_existing_codex_processes_for_launch = services.process.terminate_existing_codex_processes_for_launch
    terminate_existing_router_clients_for_launch = services.process.terminate_existing_router_clients_for_launch
    warn_if_multiple_ciel_runtime_installs = services.installation.warn_if_multiple_ciel_runtime_installs
    _log_router_port_selection("codex", router_log)
    _launch_phase("codex", "install_diagnostics", warn_if_multiple_ciel_runtime_installs, router_log)
    _launch_phase(
        "codex", "self_update_check", lambda: run_ciel_runtime_update_check(enabled=self_update_check), router_log,
    )
    env = os.environ.copy()
    env["CIEL_RUNTIME_STATE_DIR"] = str(ROUTER_INSTANCE_DIR)
    env["CIEL_RUNTIME_WORKSPACE_STATE_DIR"] = str(WORKSPACE_STATE_DIR)
    env["PATH"] = path_with_ciel_runtime_user_dirs(env)
    codex = install_codex_if_missing()
    if not codex:
        raise RuntimeError(
            "codex executable was not found in PATH or the Ciel Runtime user bin directories, "
            "and automatic install of @openai/codex did not make it available"
        )
    updated_codex = _launch_phase(
        "codex", "cli_update_check", lambda: run_codex_update_check(codex, enabled=update_check), router_log,
    )
    if isinstance(updated_codex, str) and updated_codex:
        codex = updated_codex
    codex = find_executable("codex") or codex
    codex_passthrough, codex_passthrough_notes = codex_passthrough_args_for_launch(passthrough)
    if codex_help_requested(codex_passthrough):
        log_codex_passthrough_mapping(codex_passthrough_notes)
        return _child_session("codex", "help", lambda: subprocess.call([codex, *codex_passthrough], env=env), router_log)
    if codex_passthrough_has_command(codex_passthrough):
        skip_menu = True
    rc = run_prelaunch_menu(passthrough, skip_menu=skip_menu, force_menu=force_menu)
    if rc == PRELAUNCH_LAUNCH_CLAUDE:
        return launch_claude(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_AGY:
        return launch_agy(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_REMOTE:
        return services.dispatch.launch_codex_remote(
            passthrough, skip_menu=True, force_menu=False,
            update_check=update_check, self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_APP_SERVER:
        return launch_codex_app_server(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_CANCEL:
        return 0
    if rc not in (0, PRELAUNCH_LAUNCH_CODEX):
        return rc
    cfg = load_config()
    provider, pcfg = get_current_provider(cfg)
    for line in apply_launch_endpoint_policy(cfg, "codex"):
        print(line, flush=True)
    provider, pcfg = get_current_provider(cfg)
    blockers = launch_readiness_errors(cfg)
    if blockers:
        print("Ciel Runtime Codex launch blocked:", flush=True)
        for line in blockers:
            print(f"- {line}", flush=True)
        return 2
    cleanup_managed_services_for_provider(provider, pcfg, cfg, quiet=True)
    use_native_codex = direct_native_codex_enabled(provider, pcfg)
    use_codex_routed = codex_routed_enabled(provider, pcfg)
    launch_cwd = Path.cwd()
    mapped_continue = "--continue -> resume --last" in codex_passthrough_notes
    if mapped_continue:
        codex_passthrough.remove("--last")
        session_id = select_codex_resume_session(
            env,
            include_non_interactive="--include-non-interactive" in codex_passthrough,
            passthrough=codex_passthrough,
            cwd=launch_cwd,
            select_latest=True,
        )
        if not session_id and resume_last_requested(env):
            # An unattended start still opens a session: a new conversation.
            codex_passthrough = codex_without_resume_command(codex_passthrough)
            codex_passthrough_notes.append("resume --last -> new conversation (none saved for this folder)")
        elif not session_id:
            return 0
        else:
            codex_passthrough = codex_resume_with_session_id(
                codex_passthrough, session_id
            )
            codex_passthrough_notes.append(
                "resume --last -> latest current-directory Codex session ID"
            )
    if not use_native_codex and codex_resume_picker_requested(codex_passthrough):
        session_id = select_codex_resume_session(
            env,
            include_non_interactive="--include-non-interactive" in codex_passthrough,
            passthrough=codex_passthrough,
            cwd=launch_cwd,
        )
        if session_id == "":
            return 0
        if session_id:
            codex_passthrough = codex_resume_with_session_id(codex_passthrough, session_id)
            codex_passthrough_notes.append("resume picker -> selected local Codex session")
    if use_native_codex:
        disable_ciel_runtime_codex_prompts_for_native(env)
    else:
        install_ciel_runtime_codex_prompts(env)
    env["CIEL_RUNTIME_CODEX_MANAGED"] = "1"
    env["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG_DIR)
    env["CIEL_RUNTIME_LAUNCH_CWD"] = str(launch_cwd)
    terminate_existing_codex_processes_for_launch("codex_prelaunch_processes", cwd=launch_cwd, quiet=True)
    if not use_native_codex:
        terminate_existing_router_clients_for_launch("codex_prelaunch_active_clients", quiet=True)
    if use_native_codex:
        manage_router_lifetime = bool(_launch_phase(
            "codex", "router_start", lambda: start_router_if_needed(replace_active_clients=True), router_log,
        )) if web_backend_start_requested(cfg) else False
    else:
        manage_router_lifetime = bool(_launch_phase("codex", "router_start", start_router_if_needed, router_log))
    if not native_codex_enabled(provider):
        _launch_phase("codex", "model_cache", lambda: ensure_model_cache_for_launch(provider, pcfg), router_log)
    codex_router_mcp = (
        (channel_delivery_mode(cfg) == "llm" and web_backend_start_requested(cfg))
        or router_mcp_enabled_for_launch(cfg, native=use_native_codex)
    )
    codex_mcp_compat_args = codex_mcp_native_http_compat_args(
        None,
        include_builtin_channel=codex_router_mcp,
    )
    codex_mcp_compat_args.extend(codex_work_mode_args(
        cfg, native=use_native_codex, router_mcp_attached=codex_router_mcp, passthrough=codex_passthrough,
    ))
    codex_work_notice = work_mode_launch_notice(cfg, native=use_native_codex, router_mcp_attached=codex_router_mcp)
    if codex_work_notice:
        print(codex_work_notice, flush=True)
    workspace_mcp_launch = _launch_phase(
        "codex",
        "mcp_projection",
        lambda: workspace_mcp.prepare("codex", cfg, env, native=native_codex_enabled(provider))
        if workspace_mcp is not None else None,
        router_log,
        result=lambda value: "prepared" if value is not None and value.active else "none",
    )
    if workspace_mcp_launch is not None:
        codex_mcp_compat_args.extend(workspace_mcp_launch.codex_args)
    codex_mcp_compat_args.extend(codex_native_web_tool_overrides(
        native=native_codex_enabled(provider),
        codex=codex,
        passthrough=[*codex_passthrough, *codex_mcp_compat_args], env=env, cwd=launch_cwd,
    ))
    codex_yolo_args = codex_yolo_launch_args(codex_passthrough)
    router_data_path = not use_native_codex and not use_codex_routed and not native_codex_enabled(provider)
    # The plain TUI has no messaging socket: its LLM-delivery wakes are typed
    # [ciel-wake] markers (on Windows without the body), so they need the router.
    codex_channel = launch_data_path.ChannelDelivery(terminal_wake=channel_delivery_mode(cfg) == "llm")
    data_path = (
        launch_data_path.resolve(services.data_path, "codex", provider, pcfg, channel=codex_channel)
        if router_data_path
        else launch_data_path.ROUTER_PATH
    )
    if data_path.direct:
        env[launch_data_path.GATEWAY_API_KEY_ENV] = data_path.api_key
    elif not use_native_codex and not use_codex_routed:
        env[CODEX_RUNTIME_API_KEY_ENV] = env.get(CODEX_RUNTIME_API_KEY_ENV) or "ciel-runtime-router-local-key"
    resume_sqlite_home: Path | None = None
    resume_index = codex_passthrough_first_non_option_index(codex_passthrough)
    if (router_data_path and not data_path.direct and codex_loopback_resume.is_loopback_http(ROUTER_BASE)
            and resume_index >= 0 and codex_passthrough[resume_index] == "resume"
            and not codex_config_override_keys(codex_passthrough).intersection({
                "model_provider", "openai_base_url", "cli_auth_credentials_store", "forced_login_method", "sqlite_home",
            })):
        resume_id = _codex_explicit_resume_session_id(codex_passthrough)
        if resume_id:
            sqlite_home = codex_sqlite_home(codex_passthrough, env=env, cwd=launch_cwd).resolve()
            if CodexSessionRepository(sqlite_home / "state_5.sqlite", router_log).provider_for_thread(resume_id) == "openai":
                resume_sqlite_home = sqlite_home
    log_codex_passthrough_mapping(codex_passthrough_notes)
    model_alias_args: list[str] = []
    if not native_codex_enabled(provider):
        alias_config = dict(pcfg)
        alias_config["current_model"] = data_path.model if data_path.direct else current_alias(cfg)
        model_alias_args = codex_current_model_cli_args(
            alias_config, codex_passthrough
        )
    direct_options: dict[str, Any] = {"model_slug": data_path.model} if data_path.direct else {}
    codex_mode = "native" if use_native_codex else ("routed" if use_codex_routed else "router")
    try:
        cmd, env = materialize_runtime_command(
            "codex",
            codex,
            env,
            provider,
            pcfg,
            mode=codex_mode,
            protocol="openai_responses",
            cwd=launch_cwd,
            enable_channels=bool(codex_mcp_compat_args),
            passthrough=codex_passthrough,
            options={
                "yolo_args": tuple(codex_yolo_args),
                "model_args": tuple(codex_current_model_cli_args(pcfg, codex_passthrough)),
                "routed_config_args": tuple(codex_native_routed_config_args()),
                "router_config_args": tuple(
                    codex_loopback_resume.config_args(ROUTER_BASE, resume_sqlite_home)
                    if resume_sqlite_home is not None else
                    codex_runtime_config_args(data_path.endpoint, env_key=launch_data_path.GATEWAY_API_KEY_ENV, provider_id=launch_data_path.DIRECT_PROVIDER_ID,
                                              request_max_retries=data_path.request_max_retries)
                    if data_path.direct
                    else codex_runtime_config_args()
                ),
                "model_catalog_args": tuple(
                    codex_runtime_model_catalog_args(codex, cfg, codex_passthrough, **direct_options)
                ),
                "alternate_screen_args": tuple(codex_alternate_screen_compat_args(codex_passthrough, env=env)),
                "mcp_args": tuple(codex_mcp_compat_args),
                "model_alias_args": tuple(model_alias_args),
            },
        )
    except Exception:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)
        raise
    cmd = authenticated_codex_command(cmd, env, ROUTER_BASE)
    launched_direct = data_path.direct
    _log_codex_command_for_diagnostics(cmd, env)
    record_launch_state_for_cwd(
        current_launch_cwd_key(),
        provider,
        provider_mode_label(provider, pcfg) if native_codex_enabled(provider) else "codex-router",
        str(pcfg.get("current_model") or ("" if native_codex_enabled(provider) else current_alias(cfg)) or ""),
    )

    original_codex_home = Path(env.get("CODEX_HOME") or (Path.home() / ".codex"))

    def run_codex_process() -> int:
        if resume_sqlite_home is None:
            return invoke_codex_process(env)
        with tempfile.TemporaryDirectory(prefix="ciel-codex-resume-", ignore_cleanup_errors=True) as home:
            return invoke_codex_process(codex_loopback_resume.child_environment(Path(home), env, codex_passthrough))

    def invoke_codex_process(child_env: dict[str, str]) -> int:
        _set_channel_transcript_scope(
            "codex",
            codex_home=original_codex_home,
            cwd=launch_cwd,
            session_id=_codex_explicit_resume_session_id(codex_passthrough),
            request_identity=not native_codex_enabled(provider) and not launched_direct,
        )
        codex_synthetic_enter = None if _channel_wake_enter_env_is_fixed() else b"\r"
        return _child_session("codex", "channel_proxy", lambda: subprocess_call_with_channel_wake_proxy(
            cmd,
            child_env,
            wake_for_llm_delivery=channel_delivery_mode(cfg) == "llm",
            # Windows Codex receives typed input as key events: a large body
            # drops characters and stalls the composer, so only the short
            # [ciel-wake] block is typed and the router supplies the body.
            channel_wake_display_body=os.name != "nt",
            synthetic_enter_bytes=codex_synthetic_enter,
            normalize_bare_cr_for_synthetic_enter=False,
            channel_wake_submit_retries=_codex_channel_wake_submit_retries(),
            channel_wake_confirm_submit=True,
            channel_wake_bracketed_paste=True,
            channel_wake_submit_delay_seconds=_codex_channel_wake_submit_delay_seconds(),
            tracked_child_pid_path=(
                workspace_mcp_launch.child_record_path
                if workspace_mcp_launch is not None and workspace_mcp_launch.active
                else codex_process_record_path("client")
            ),
            restart_poll=codex_restart_control.incoming,
            restart_state=codex_restart_control,
            session_command_runtime="codex",
        ), router_log)

    def renew_codex_mcp() -> None:
        """A restarted Codex gets a new workspace MCP launch (servers re-read from the config)."""

        nonlocal workspace_mcp_launch
        if workspace_mcp is None:
            return
        previous = workspace_mcp_launch
        workspace_mcp_launch = workspace_mcp.renew(previous, "codex", load_config(), env, native=native_codex_enabled(provider))
        cmd[:] = renew_launch_command(cmd, previous, workspace_mcp_launch)

    def run_codex_session() -> int:
        handled: set[str] = set()
        if resume_last_requested():
            queue_restart_notice(services.restart, "codex", ResumeLastRequest(), router_log)
        while True:
            codex_restart_control.reset()
            rc = run_codex_process()
            # The proxy stops polling once the child has ended: a request
            # queued meanwhile, or one held for the running turn, is taken here.
            request = restart_request_after_exit(codex_restart_control)
            if request is None or request.id in handled:
                _session_backup_after_exit(restarting=False, log=router_log)
                return rc
            handled.add(request.id)
            _session_backup_after_exit(restarting=True, log=router_log)
            os.environ[STARTUP_AUTO_ANSWER_ENV] = "1"
            if request.resume:
                cmd[:] = runtime_resume_command(cmd, "codex")
            renew_codex_mcp()
            if launched_direct:
                cmd[:] = _reselect_codex_data_path(services.data_path, "codex", provider, pcfg, load_config, cmd, env,
                                                   channel=codex_channel)
            prepare_restart(services.restart, "codex", router_log)
            queue_restart_notice(services.restart, "codex", request, router_log)
            print(
                "Ciel Runtime: restarting Codex "
                f"source={request.source or '-'} reason={request.reason or '-'}",
                flush=True,
            )
            router_log(
                "INFO",
                f"codex_session_restart exit_code={rc} source={request.source or '-'} "
                f"reason={request.reason or '-'} resumed={str(bool(request.resume)).lower()} "
                f"request_id={request.id} claim={restart_claim_label(codex_restart_control)}",
            )

    try:
        return run_with_router_lifetime(run_codex_session, manage_router_lifetime)
    finally:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)



@dataclass(frozen=True, slots=True)
class CodexAppServerProcess:
    _log_codex_app_server_command_for_diagnostics: Callable[..., Any]
    codex_process_record_path: Callable[..., Any]
    path_with_ciel_runtime_user_dirs: Callable[..., Any]
    subprocess_call_with_child_pid_record: Callable[..., Any]
    terminate_existing_codex_processes_for_launch: Callable[..., Any]
    terminate_existing_router_clients_for_launch: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexAppServerConfig:
    apply_launch_endpoint_policy: Callable[..., Any]
    current_alias: Callable[..., Any]
    current_launch_cwd_key: Callable[..., Any]
    ensure_model_cache_for_launch: Callable[..., Any]
    get_current_provider: Callable[..., Any]
    load_config: Callable[..., Any]
    provider_mode_label: Callable[..., Any]
    record_launch_state_for_cwd: Callable[..., Any]
    codex_runtime_model_catalog_args: Callable[..., Any]
    workspace_mcp: Any = None


@dataclass(frozen=True, slots=True)
class CodexAppServerCliPolicy:
    codex_app_server_default_listen_url: Callable[..., Any]
    codex_app_server_launch_args: Callable[..., Any]
    codex_current_model_config_args: Callable[..., Any]
    codex_native_routed_config_args: Callable[..., Any]
    codex_passthrough_has_model_override: Callable[..., Any]
    codex_runtime_config_args: Callable[..., Any]
    toml_string: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexAppServerInstallation:
    find_executable: Callable[..., Any]
    install_codex_if_missing: Callable[..., Any]
    warn_if_multiple_ciel_runtime_installs: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexAppServerDispatch:
    launch_agy: Callable[..., Any]
    launch_claude: Callable[..., Any]
    launch_codex: Callable[..., Any]
    run_ciel_runtime_update_check: Callable[..., Any]
    run_codex_update_check: Callable[..., Any]
    run_prelaunch_menu: Callable[..., Any]
    launch_codex_remote: Callable[..., Any] | None = None
    launch_codex_app_server: Callable[..., Any] | None = None


@dataclass(frozen=True, slots=True)
class CodexAppServerRouting:
    cleanup_managed_services_for_provider: Callable[..., Any]
    codex_launch_enabled_for_provider: Callable[..., Any]
    codex_routed_enabled: Callable[..., Any]
    direct_native_codex_enabled: Callable[..., Any]
    launch_readiness_errors: Callable[..., Any]
    native_codex_enabled: Callable[..., Any]
    run_with_router_lifetime: Callable[..., Any]
    start_router_if_needed: Callable[..., Any]
    router_log: Callable[[str, str], Any] = lambda _level, _message: None


@dataclass(frozen=True, slots=True)
class CodexAppServerChannel:
    channel_delivery_mode: Callable[..., Any]
    codex_mcp_native_http_compat_args: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class CodexAppServerLaunchServices:
    constants: CodexLaunchConstants
    process: CodexAppServerProcess
    config: CodexAppServerConfig
    cli_policy: CodexAppServerCliPolicy
    installation: CodexAppServerInstallation
    dispatch: CodexAppServerDispatch
    routing: CodexAppServerRouting
    channel: CodexAppServerChannel
    restart: SessionRestartPorts = SessionRestartPorts()
    data_path: Callable[..., Any] | None = None


@_launch_lease_guarded("codex-app-server")
def run_codex_app_server(
    passthrough: list[str],
    skip_menu: bool = True,
    force_menu: bool = False,
    update_check: bool = True,
    self_update_check: bool = True,
    *,
    services: CodexAppServerLaunchServices,
    desktop: Callable[..., int] | None = None,
) -> int:
    """Run app-server; ``desktop`` is the session that runs it.

    A session (codex_app_server_session: bare server, ``--remote`` TUI, desktop
    app) is called with the server command and ``run_server``, the default
    foreground run, and names itself through ``display_name``/``launch_mode``.
    """
    CODEX_RUNTIME_API_KEY_ENV = services.constants.CODEX_RUNTIME_API_KEY_ENV
    CONFIG_DIR = services.constants.CONFIG_DIR
    PRELAUNCH_CANCEL = services.constants.PRELAUNCH_CANCEL
    PRELAUNCH_LAUNCH_AGY = services.constants.PRELAUNCH_LAUNCH_AGY
    PRELAUNCH_LAUNCH_CLAUDE = services.constants.PRELAUNCH_LAUNCH_CLAUDE
    PRELAUNCH_LAUNCH_CODEX = services.constants.PRELAUNCH_LAUNCH_CODEX
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER = services.constants.PRELAUNCH_LAUNCH_CODEX_APP_SERVER
    PRELAUNCH_LAUNCH_CODEX_REMOTE = services.constants.PRELAUNCH_LAUNCH_CODEX_REMOTE
    _log_codex_app_server_command_for_diagnostics = services.process._log_codex_app_server_command_for_diagnostics
    apply_launch_endpoint_policy = services.config.apply_launch_endpoint_policy
    channel_delivery_mode = services.channel.channel_delivery_mode
    cleanup_managed_services_for_provider = services.routing.cleanup_managed_services_for_provider
    codex_app_server_default_listen_url = services.cli_policy.codex_app_server_default_listen_url
    codex_app_server_launch_args = services.cli_policy.codex_app_server_launch_args
    codex_current_model_config_args = services.cli_policy.codex_current_model_config_args
    codex_launch_enabled_for_provider = services.routing.codex_launch_enabled_for_provider
    codex_mcp_native_http_compat_args = services.channel.codex_mcp_native_http_compat_args
    codex_native_routed_config_args = services.cli_policy.codex_native_routed_config_args
    codex_passthrough_has_model_override = services.cli_policy.codex_passthrough_has_model_override
    codex_process_record_path = services.process.codex_process_record_path
    codex_routed_enabled = services.routing.codex_routed_enabled
    codex_runtime_config_args = services.cli_policy.codex_runtime_config_args
    codex_runtime_model_catalog_args = (
        services.config.codex_runtime_model_catalog_args
    )
    workspace_mcp = services.config.workspace_mcp
    current_alias = services.config.current_alias
    current_launch_cwd_key = services.config.current_launch_cwd_key
    direct_native_codex_enabled = services.routing.direct_native_codex_enabled
    ensure_model_cache_for_launch = services.config.ensure_model_cache_for_launch
    find_executable = services.installation.find_executable
    get_current_provider = services.config.get_current_provider
    install_codex_if_missing = services.installation.install_codex_if_missing
    launch_agy = services.dispatch.launch_agy
    launch_claude = services.dispatch.launch_claude
    launch_codex = services.dispatch.launch_codex
    launch_readiness_errors = services.routing.launch_readiness_errors
    load_config = services.config.load_config
    native_codex_enabled = services.routing.native_codex_enabled
    path_with_ciel_runtime_user_dirs = services.process.path_with_ciel_runtime_user_dirs
    provider_mode_label = services.config.provider_mode_label
    record_launch_state_for_cwd = services.config.record_launch_state_for_cwd
    run_ciel_runtime_update_check = services.dispatch.run_ciel_runtime_update_check
    run_codex_update_check = services.dispatch.run_codex_update_check
    run_prelaunch_menu = services.dispatch.run_prelaunch_menu
    run_with_router_lifetime = services.routing.run_with_router_lifetime
    start_router_if_needed = services.routing.start_router_if_needed
    subprocess_call_with_child_pid_record = services.process.subprocess_call_with_child_pid_record
    terminate_existing_codex_processes_for_launch = services.process.terminate_existing_codex_processes_for_launch
    terminate_existing_router_clients_for_launch = services.process.terminate_existing_router_clients_for_launch
    toml_string = services.cli_policy.toml_string
    warn_if_multiple_ciel_runtime_installs = services.installation.warn_if_multiple_ciel_runtime_installs
    router_log = services.routing.router_log
    _log_router_port_selection("codex-app-server", router_log)
    _launch_phase("codex-app-server", "install_diagnostics", warn_if_multiple_ciel_runtime_installs, router_log)
    _launch_phase(
        "codex-app-server", "self_update_check",
        lambda: run_ciel_runtime_update_check(enabled=self_update_check), router_log,
    )
    env = os.environ.copy()
    env["CIEL_RUNTIME_STATE_DIR"] = str(ROUTER_INSTANCE_DIR)
    env["CIEL_RUNTIME_WORKSPACE_STATE_DIR"] = str(WORKSPACE_STATE_DIR)
    env["PATH"] = path_with_ciel_runtime_user_dirs(env)
    codex = install_codex_if_missing()
    if not codex:
        raise RuntimeError(
            "codex executable was not found in PATH or the Ciel Runtime user bin directories, "
            "and automatic install of @openai/codex did not make it available"
        )
    updated_codex = _launch_phase(
        "codex-app-server", "cli_update_check", lambda: run_codex_update_check(codex, enabled=update_check), router_log,
    )
    if isinstance(updated_codex, str) and updated_codex:
        codex = updated_codex
    codex = find_executable("codex") or codex
    rc = run_prelaunch_menu(passthrough, skip_menu=skip_menu, force_menu=force_menu)
    if rc == PRELAUNCH_LAUNCH_CLAUDE:
        return launch_claude(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX:
        return launch_codex(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_AGY:
        return launch_agy(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_CANCEL:
        return 0
    if rc == PRELAUNCH_LAUNCH_CODEX_REMOTE and getattr(desktop, "launch_mode", "") != "codex-remote-router":
        return services.dispatch.launch_codex_remote(
            passthrough, skip_menu=True, force_menu=False,
            update_check=update_check, self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_APP_SERVER and getattr(desktop, "launch_mode", ""):
        # Keep the bare session adapter: it owns resume mapping and channel delivery.
        return services.dispatch.launch_codex_app_server(
            passthrough, skip_menu=True, force_menu=False,
            update_check=update_check, self_update_check=False,
        )
    if rc not in (0, PRELAUNCH_LAUNCH_CODEX_APP_SERVER, PRELAUNCH_LAUNCH_CODEX_REMOTE):
        return rc
    # A session may own part of the passthrough (codex-remote: the TUI's resume).
    split_passthrough = getattr(desktop, "split_passthrough", None)
    session_kwargs: dict[str, Any] = {}
    if callable(split_passthrough):
        passthrough, session_kwargs = split_passthrough(passthrough)
    cfg = load_config()
    provider, pcfg = get_current_provider(cfg)
    for line in apply_launch_endpoint_policy(cfg, "codex-app-server"):
        print(line, flush=True)
    provider, pcfg = get_current_provider(cfg)
    if not codex_launch_enabled_for_provider(provider):
        print("Ciel Runtime Codex App Server launch blocked:", flush=True)
        print("- Select Codex or Codex routed as the provider before launching Codex App Server.", flush=True)
        return 2
    blockers = launch_readiness_errors(cfg)
    if blockers:
        print("Ciel Runtime Codex App Server launch blocked:", flush=True)
        for line in blockers:
            print(f"- {line}", flush=True)
        return 2
    cleanup_managed_services_for_provider(provider, pcfg, cfg, quiet=True)
    use_native_codex = direct_native_codex_enabled(provider, pcfg)
    use_codex_routed = codex_routed_enabled(provider, pcfg)
    launch_cwd = Path.cwd()
    env["CIEL_RUNTIME_CODEX_MANAGED"] = "1"
    env["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG_DIR)
    env["CIEL_RUNTIME_LAUNCH_CWD"] = str(launch_cwd)
    terminate_existing_codex_processes_for_launch("codex_app_server_prelaunch_processes", cwd=launch_cwd, quiet=True)
    if not use_native_codex:
        terminate_existing_router_clients_for_launch("codex_app_server_prelaunch_active_clients", quiet=True)
    if use_native_codex:
        manage_router_lifetime = bool(_launch_phase(
            "codex-app-server", "router_start", lambda: start_router_if_needed(replace_active_clients=True), router_log,
        )) if web_backend_start_requested(cfg) else False
    else:
        manage_router_lifetime = bool(_launch_phase("codex-app-server", "router_start", start_router_if_needed, router_log))
    data_path = launch_data_path.ROUTER_PATH
    data_path_runtime = str(getattr(desktop, "launch_mode", "") or "codex-app-server")
    # Channel messages go in as whole app-server turns (the codex-remote TUI types none).
    app_server_channel = launch_data_path.ChannelDelivery(whole_message="app_server")
    if use_codex_routed:
        config_args = codex_native_routed_config_args()
    elif use_native_codex:
        config_args = []
    else:
        if not native_codex_enabled(provider):
            data_path = launch_data_path.resolve(services.data_path, data_path_runtime, provider, pcfg,
                                                 channel=app_server_channel)
        if data_path.direct:
            env[launch_data_path.GATEWAY_API_KEY_ENV] = data_path.api_key
            config_args = codex_runtime_config_args(data_path.endpoint, env_key=launch_data_path.GATEWAY_API_KEY_ENV, provider_id=launch_data_path.DIRECT_PROVIDER_ID,
                                              request_max_retries=data_path.request_max_retries)
        else:
            env[CODEX_RUNTIME_API_KEY_ENV] = env.get(CODEX_RUNTIME_API_KEY_ENV) or "ciel-runtime-router-local-key"
            config_args = codex_runtime_config_args()
    if native_codex_enabled(provider):
        config_args = [*config_args, *codex_current_model_config_args(pcfg, passthrough)]
    if not native_codex_enabled(provider):
        _launch_phase(
            "codex-app-server", "model_cache", lambda: ensure_model_cache_for_launch(provider, pcfg), router_log,
        )
        model = data_path.model if data_path.direct else current_alias(cfg)
        if model and not codex_passthrough_has_model_override(passthrough):
            config_args = [*config_args, "-c", f"model={toml_string(model)}"]
    direct_options: dict[str, Any] = {"model_slug": data_path.model} if data_path.direct else {}
    config_args = [
        *config_args,
        *codex_runtime_model_catalog_args(codex, cfg, passthrough, **direct_options),
    ]
    app_server_router_mcp = (
        (channel_delivery_mode(cfg) == "llm" and web_backend_start_requested(cfg))
        or work_mode_applies(
            cfg, native=use_native_codex,
            router_mcp_attached=router_mcp_enabled_for_launch(cfg, native=use_native_codex),
        )
    )
    codex_mcp_compat_args = codex_mcp_native_http_compat_args(
        None,
        include_builtin_channel=app_server_router_mcp,
    )
    codex_mcp_compat_args.extend(codex_work_mode_args(
        cfg, native=use_native_codex, router_mcp_attached=app_server_router_mcp, passthrough=passthrough,
    ))
    workspace_mcp_launch = _launch_phase(
        "codex-app-server",
        "mcp_projection",
        lambda: workspace_mcp.prepare(
            "codex-app-server", cfg, env, native=native_codex_enabled(provider)
        ) if workspace_mcp is not None else None,
        router_log,
        result=lambda value: "prepared" if value is not None and value.active else "none",
    )
    try:
        if workspace_mcp_launch is not None:
            codex_mcp_compat_args.extend(workspace_mcp_launch.codex_args)
        codex_mcp_compat_args.extend(codex_native_web_tool_overrides(
            native=native_codex_enabled(provider),
            codex=codex,
            passthrough=[*passthrough, *config_args, *codex_mcp_compat_args], env=env, cwd=launch_cwd,
        ))
        config_args = [*config_args, *codex_mcp_compat_args]
        # Carried to the --remote TUI by remote_tui_command (a tui.* key, not server-only).
        if desktop is not None and str(getattr(desktop, "launch_mode", "") or "") == REMOTE_TUI_LAUNCH_MODE:
            config_args.extend(codex_runtime_statusline_args(list(passthrough), codex_current_version(codex), env, tui_command=""))
        listen_url = codex_app_server_default_listen_url()
        app_server_args = codex_app_server_launch_args(
            passthrough,
            config_args=config_args,
            default_listen_url=listen_url,
        )
        cmd = [codex, *app_server_args]
    except Exception:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)
        raise
    session_label = str(getattr(desktop, "display_name", "desktop app")) if desktop is not None else "App Server"
    session_mode = str(getattr(desktop, "launch_mode", "codex-desktop-router")) if desktop is not None else ""
    print(f"Launching Codex {session_label} through Ciel Runtime.", flush=True)
    app_server_work_notice = work_mode_launch_notice(
        cfg, native=use_native_codex, router_mcp_attached=app_server_router_mcp)
    if app_server_work_notice:
        print(app_server_work_notice, flush=True)
    actual_listen = next((arg.split("=", 1)[1] for arg in cmd if arg.startswith("--listen=")), "")
    if "--listen" in cmd and cmd.index("--listen") + 1 < len(cmd):
        actual_listen = cmd[cmd.index("--listen") + 1]
    if actual_listen:
        print(f"Codex App Server listen: {actual_listen}", flush=True)
    if not getattr(desktop, "launch_mode", ""):
        # Bare server (no adapter, or the bare session): nothing renders a conversation.
        transport = "WebSocket" if actual_listen.startswith(("ws://", "wss://")) else "stdio"
        print(f"Standalone Codex app-server: no conversation TUI. Waiting for a {transport} JSON-RPC client.", flush=True)
        if transport == "WebSocket":
            from urllib.parse import urlsplit, urlunsplit

            endpoint = urlsplit(actual_listen)
            for path in ("/readyz", "/healthz"):
                status_url = urlunsplit(("https" if endpoint.scheme == "wss" else "http", endpoint.netloc, path, "", ""))
                print(f"HTTP status (not a web chat UI): {status_url}", flush=True)
    cmd = authenticated_codex_command(cmd, env, ROUTER_BASE)
    _log_codex_app_server_command_for_diagnostics(cmd, env)
    record_launch_state_for_cwd(
        current_launch_cwd_key(),
        provider,
        session_mode
        or (provider_mode_label(provider, pcfg) if native_codex_enabled(provider) else "codex-app-server-router"),
        str(pcfg.get("current_model") or ("" if native_codex_enabled(provider) else current_alias(cfg)) or ""),
    )

    def run_server() -> int:
        return _child_session("codex-app-server", "app_server", lambda: subprocess_call_with_child_pid_record(
            cmd,
            env,
            workspace_mcp_launch.child_record_path
            if workspace_mcp_launch is not None and workspace_mcp_launch.active
            else codex_process_record_path("app-server"),
        ), router_log)

    def relaunch(request: Any) -> list[str]:
        """codex-remote restart: a new workspace MCP launch and the restart notice; the next server command."""

        nonlocal cmd, workspace_mcp_launch
        _session_backup_after_exit(restarting=True, log=router_log)
        os.environ[STARTUP_AUTO_ANSWER_ENV] = "1"
        if workspace_mcp is not None:
            previous = workspace_mcp_launch
            workspace_mcp_launch = workspace_mcp.renew(
                previous, "codex-app-server", load_config(), env, native=native_codex_enabled(provider),
            )
            cmd = renew_launch_command(cmd, previous, workspace_mcp_launch)
        if data_path.direct:
            fresh_cfg = load_config()
            fresh_provider, fresh_pcfg = get_current_provider(fresh_cfg)
            route = launch_data_path.resolve(services.data_path, data_path_runtime, fresh_provider, fresh_pcfg,
                                             channel=app_server_channel)
            if route.direct:
                env[launch_data_path.GATEWAY_API_KEY_ENV] = route.api_key
                new_args = codex_runtime_config_args(route.endpoint, env_key=launch_data_path.GATEWAY_API_KEY_ENV,
                                                     provider_id=launch_data_path.DIRECT_PROVIDER_ID,
                                                     request_max_retries=route.request_max_retries)
                new_model = route.model
                catalog_options = {"model_slug": new_model}
                os.environ[launch_data_path.ACTIVE_ENV] = "1"
            else:
                env[CODEX_RUNTIME_API_KEY_ENV] = env.get(CODEX_RUNTIME_API_KEY_ENV) or "ciel-runtime-router-local-key"
                new_args = codex_runtime_config_args()
                new_model = current_alias(fresh_cfg)
                catalog_options = {}
                os.environ.pop(launch_data_path.ACTIVE_ENV, None)
            if new_model and not codex_passthrough_has_model_override(passthrough):
                new_args.extend(["-c", f"model={toml_string(new_model)}"])
            new_args.extend(codex_runtime_model_catalog_args(codex, fresh_cfg, passthrough, **catalog_options))
            cmd = launch_data_path.replace_codex_model_settings(cmd, new_args)
            cmd = authenticated_codex_command(cmd, env, ROUTER_BASE)
        prepare_restart(services.restart, "codex-app-server", router_log)
        queue_restart_notice(services.restart, "codex", request, router_log)
        return cmd

    if getattr(desktop, "relaunches_server", False):
        session_kwargs["relaunch"] = relaunch

    def run_codex_app_server_process() -> int:
        if resume_last_requested():
            queue_restart_notice(services.restart, "codex", ResumeLastRequest(), services.routing.router_log)
        if desktop is not None:
            rc = _child_session(
                "codex-app-server", "desktop",
                lambda: desktop(cmd, env, launch_cwd, run_server=run_server, **session_kwargs),
                router_log,
            )
        else:
            rc = run_server()
        _session_backup_after_exit(restarting=False, log=None)
        return rc

    try:
        return run_with_router_lifetime(lambda: launch_data_path.run_with_delivery_path(data_path, run_codex_app_server_process), manage_router_lifetime)
    finally:
        if workspace_mcp is not None and workspace_mcp_launch is not None:
            workspace_mcp.finish(workspace_mcp_launch)



@dataclass(frozen=True, slots=True)
class AgyLaunchConstants:
    PRELAUNCH_CANCEL: Any
    PRELAUNCH_LAUNCH_AGY: Any
    PRELAUNCH_LAUNCH_CLAUDE: Any
    PRELAUNCH_LAUNCH_CODEX: Any
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER: Any
    PRELAUNCH_LAUNCH_CODEX_REMOTE: Any


def build_default_agy_launch_constants() -> AgyLaunchConstants:
    """Build immutable AGY launch dispatch constants."""
    return AgyLaunchConstants(
        PRELAUNCH_CANCEL=PRELAUNCH_CANCEL,
        PRELAUNCH_LAUNCH_AGY=PRELAUNCH_LAUNCH_AGY,
        PRELAUNCH_LAUNCH_CLAUDE=PRELAUNCH_LAUNCH_CLAUDE,
        PRELAUNCH_LAUNCH_CODEX=PRELAUNCH_LAUNCH_CODEX,
        PRELAUNCH_LAUNCH_CODEX_APP_SERVER=PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
        PRELAUNCH_LAUNCH_CODEX_REMOTE=PRELAUNCH_LAUNCH_CODEX_REMOTE,
    )


@dataclass(frozen=True, slots=True)
class AgyLaunchProcess:
    _codex_channel_wake_submit_delay_seconds: Callable[..., Any]
    _codex_channel_wake_submit_retries: Callable[..., Any]
    _log_agy_command_for_diagnostics: Callable[..., Any]
    path_with_ciel_runtime_user_dirs: Callable[..., Any]
    subprocess_call_with_channel_wake_proxy: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AgyLaunchCliPolicy:
    agy_dangerous_launch_args: Callable[..., Any]
    agy_help_requested: Callable[..., Any]
    agy_passthrough_args_for_launch: Callable[..., Any]
    agy_passthrough_has_command: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AgyLaunchChannel:
    channel_delivery_mode: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AgyLaunchConfig:
    current_launch_cwd_key: Callable[..., Any]
    get_current_provider: Callable[..., Any]
    load_config: Callable[..., Any]
    provider_mode_label: Callable[..., Any]
    record_launch_state_for_cwd: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AgyLaunchInstallation:
    find_executable: Callable[..., Any]
    install_agy_if_missing: Callable[..., Any]
    warn_if_multiple_ciel_runtime_installs: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class AgyLaunchDispatch:
    launch_claude: Callable[..., Any]
    launch_codex: Callable[..., Any]
    launch_codex_app_server: Callable[..., Any]
    log_agy_passthrough_mapping: Callable[..., Any]
    materialize_runtime_command: Callable[..., Any]
    run_agy_update_check: Callable[..., Any]
    run_ciel_runtime_update_check: Callable[..., Any]
    run_prelaunch_menu: Callable[..., Any]
    launch_codex_remote: Callable[..., Any] | None = None


@dataclass(frozen=True, slots=True)
class AgyLaunchRouting:
    agy_routed_enabled: Callable[..., Any]
    cleanup_managed_services_for_provider: Callable[..., Any]
    launch_readiness_errors: Callable[..., Any]
    native_agy_enabled: Callable[..., Any]
    run_with_router_lifetime: Callable[..., Any]
    start_router_if_needed: Callable[..., Any]
    router_log: Callable[[str, str], Any] = lambda _level, _message: None


@dataclass(frozen=True, slots=True)
class AgyLaunchServices:
    constants: AgyLaunchConstants
    process: AgyLaunchProcess
    cli_policy: AgyLaunchCliPolicy
    channel: AgyLaunchChannel
    config: AgyLaunchConfig
    installation: AgyLaunchInstallation
    dispatch: AgyLaunchDispatch
    routing: AgyLaunchRouting


@_launch_lease_guarded("agy")
def run_agy(
    passthrough: list[str],
    skip_menu: bool = False,
    force_menu: bool = False,
    update_check: bool = True,
    self_update_check: bool = True,
    *,
    services: AgyLaunchServices,
) -> int:
    PRELAUNCH_CANCEL = services.constants.PRELAUNCH_CANCEL
    PRELAUNCH_LAUNCH_AGY = services.constants.PRELAUNCH_LAUNCH_AGY
    PRELAUNCH_LAUNCH_CLAUDE = services.constants.PRELAUNCH_LAUNCH_CLAUDE
    PRELAUNCH_LAUNCH_CODEX = services.constants.PRELAUNCH_LAUNCH_CODEX
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER = services.constants.PRELAUNCH_LAUNCH_CODEX_APP_SERVER
    PRELAUNCH_LAUNCH_CODEX_REMOTE = services.constants.PRELAUNCH_LAUNCH_CODEX_REMOTE
    _codex_channel_wake_submit_delay_seconds = services.process._codex_channel_wake_submit_delay_seconds
    _codex_channel_wake_submit_retries = services.process._codex_channel_wake_submit_retries
    _log_agy_command_for_diagnostics = services.process._log_agy_command_for_diagnostics
    agy_dangerous_launch_args = services.cli_policy.agy_dangerous_launch_args
    agy_help_requested = services.cli_policy.agy_help_requested
    agy_passthrough_args_for_launch = services.cli_policy.agy_passthrough_args_for_launch
    agy_passthrough_has_command = services.cli_policy.agy_passthrough_has_command
    agy_routed_enabled = services.routing.agy_routed_enabled
    channel_delivery_mode = services.channel.channel_delivery_mode
    cleanup_managed_services_for_provider = services.routing.cleanup_managed_services_for_provider
    current_launch_cwd_key = services.config.current_launch_cwd_key
    find_executable = services.installation.find_executable
    get_current_provider = services.config.get_current_provider
    install_agy_if_missing = services.installation.install_agy_if_missing
    launch_claude = services.dispatch.launch_claude
    launch_codex = services.dispatch.launch_codex
    launch_codex_app_server = services.dispatch.launch_codex_app_server
    launch_readiness_errors = services.routing.launch_readiness_errors
    load_config = services.config.load_config
    log_agy_passthrough_mapping = services.dispatch.log_agy_passthrough_mapping
    materialize_runtime_command = services.dispatch.materialize_runtime_command
    native_agy_enabled = services.routing.native_agy_enabled
    path_with_ciel_runtime_user_dirs = services.process.path_with_ciel_runtime_user_dirs
    provider_mode_label = services.config.provider_mode_label
    record_launch_state_for_cwd = services.config.record_launch_state_for_cwd
    run_agy_update_check = services.dispatch.run_agy_update_check
    run_ciel_runtime_update_check = services.dispatch.run_ciel_runtime_update_check
    run_prelaunch_menu = services.dispatch.run_prelaunch_menu
    run_with_router_lifetime = services.routing.run_with_router_lifetime
    start_router_if_needed = services.routing.start_router_if_needed
    subprocess_call_with_channel_wake_proxy = services.process.subprocess_call_with_channel_wake_proxy
    warn_if_multiple_ciel_runtime_installs = services.installation.warn_if_multiple_ciel_runtime_installs
    router_log = services.routing.router_log
    _log_router_port_selection("agy", router_log)
    _launch_phase("agy", "install_diagnostics", warn_if_multiple_ciel_runtime_installs, router_log)
    _launch_phase("agy", "self_update_check", lambda: run_ciel_runtime_update_check(enabled=self_update_check), router_log)
    env = os.environ.copy()
    env["CIEL_RUNTIME_CONFIG_DIR"] = str(CONFIG_DIR)
    env["CIEL_RUNTIME_STATE_DIR"] = str(ROUTER_INSTANCE_DIR)
    env["CIEL_RUNTIME_WORKSPACE_STATE_DIR"] = str(WORKSPACE_STATE_DIR)
    env["CIEL_RUNTIME_LAUNCH_CWD"] = str(Path.cwd())
    env["PATH"] = path_with_ciel_runtime_user_dirs(env)
    agy = install_agy_if_missing()
    if not agy:
        raise RuntimeError(
            "agy executable was not found in PATH or the Ciel Runtime/AGY user bin directories, "
            "and automatic install from Google's official AGY manifest did not make it available"
        )
    updated_agy = _launch_phase("agy", "cli_update_check", lambda: run_agy_update_check(agy, enabled=update_check), router_log)
    if isinstance(updated_agy, str) and updated_agy:
        agy = updated_agy
    agy = find_executable("agy") or agy
    agy_passthrough, agy_passthrough_notes = agy_passthrough_args_for_launch(passthrough)
    if agy_help_requested(agy_passthrough):
        log_agy_passthrough_mapping(agy_passthrough_notes)
        return _child_session("agy", "help", lambda: subprocess.call([agy, *agy_passthrough], env=env), router_log)
    if agy_passthrough_has_command(agy_passthrough):
        skip_menu = True
    rc = run_prelaunch_menu(passthrough, skip_menu=skip_menu, force_menu=force_menu)
    if rc == PRELAUNCH_LAUNCH_CLAUDE:
        return launch_claude(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX:
        return launch_codex(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_REMOTE:
        return services.dispatch.launch_codex_remote(
            passthrough, skip_menu=True, force_menu=False,
            update_check=update_check, self_update_check=False,
        )
    if rc == PRELAUNCH_LAUNCH_CODEX_APP_SERVER:
        return launch_codex_app_server(
            passthrough,
            skip_menu=True,
            force_menu=False,
            update_check=update_check,
            self_update_check=False,
        )
    if rc == PRELAUNCH_CANCEL:
        return 0
    if rc not in (0, PRELAUNCH_LAUNCH_AGY):
        return rc
    cfg = load_config()
    provider, pcfg = get_current_provider(cfg)
    if not native_agy_enabled(provider):
        print("Ciel Runtime AGY launch blocked:", flush=True)
        print("- Select AGY or AGY Routed as the provider before launching AGY.", flush=True)
        return 2
    blockers = launch_readiness_errors(cfg)
    if blockers:
        print("Ciel Runtime AGY launch blocked:", flush=True)
        for line in blockers:
            print(f"- {line}", flush=True)
        return 2
    cleanup_managed_services_for_provider(provider, pcfg, cfg, quiet=True)
    use_agy_routed = agy_routed_enabled(provider, pcfg)
    if use_agy_routed and channel_delivery_mode(cfg) == "llm":
        manage_router_lifetime = bool(_launch_phase("agy", "router_start", start_router_if_needed, router_log))
    elif web_backend_start_requested(cfg):
        manage_router_lifetime = bool(_launch_phase(
            "agy", "router_start", lambda: start_router_if_needed(replace_active_clients=True), router_log,
        ))
    else:
        manage_router_lifetime = False
    agy_dangerous_args = agy_dangerous_launch_args(agy_passthrough)
    cmd, env = materialize_runtime_command(
        "agy",
        agy,
        env,
        provider,
        pcfg,
        mode="routed" if use_agy_routed else "native",
        protocol="anthropic_messages",
        cwd=Path.cwd(),
        enable_channels=use_agy_routed,
        passthrough=agy_passthrough,
        options={"dangerous_args": tuple(agy_dangerous_args)},
    )
    log_agy_passthrough_mapping(agy_passthrough_notes)
    _log_agy_command_for_diagnostics(cmd, env)
    record_launch_state_for_cwd(
        current_launch_cwd_key(),
        provider,
        provider_mode_label(provider, pcfg),
        str(pcfg.get("current_model") or ""),
    )

    def run_agy_process() -> int:
        if use_agy_routed:
            return _child_session("agy", "channel_proxy", lambda: subprocess_call_with_channel_wake_proxy(
                cmd,
                env,
                wake_for_llm_delivery=channel_delivery_mode(cfg) == "llm",
                synthetic_enter_bytes=None,
                normalize_bare_cr_for_synthetic_enter=False,
                channel_wake_submit_retries=_codex_channel_wake_submit_retries(),
                channel_wake_confirm_submit=True,
                channel_wake_bracketed_paste=True,
                channel_wake_submit_delay_seconds=_codex_channel_wake_submit_delay_seconds(),
            ), router_log)
        return _child_session("agy", "direct", lambda: subprocess.call(cmd, env=env), router_log)

    return run_with_router_lifetime(run_agy_process, manage_router_lifetime)



__all__ = [
    "AgyLaunchServices",
    "AgyLaunchChannel",
    "AgyLaunchCliPolicy",
    "AgyLaunchConfig",
    "AgyLaunchConstants",
    "AgyLaunchDispatch",
    "AgyLaunchInstallation",
    "AgyLaunchProcess",
    "AgyLaunchRouting",
    "ClaudeLaunchChannelDelivery",
    "ClaudeLaunchConfig",
    "ClaudeLaunchConstants",
    "ClaudeLaunchDispatch",
    "ClaudeLaunchInstallation",
    "ClaudeLaunchMcpConfig",
    "ClaudeLaunchPolicy",
    "ClaudeLaunchProcess",
    "ClaudeLaunchRouting",
    "ClaudeLaunchServices",
    "CodexAppServerLaunchServices",
    "CodexAppServerChannel",
    "CodexAppServerCliPolicy",
    "CodexAppServerConfig",
    "CodexAppServerDispatch",
    "CodexAppServerInstallation",
    "CodexAppServerProcess",
    "CodexAppServerRouting",
    "CodexLaunchChannel",
    "CodexLaunchCliPolicy",
    "CodexLaunchConfig",
    "CodexLaunchConstants",
    "CodexLaunchDispatch",
    "CodexLaunchInstallation",
    "CodexLaunchProcess",
    "CodexLaunchRouting",
    "CodexLaunchServices",
    "run_agy",
    "run_claude",
    "run_codex",
    "run_codex_app_server",
]
