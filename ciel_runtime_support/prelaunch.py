from __future__ import annotations

import os
import json
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Callable

from ciel_runtime_support.llm_presentation_data import LLM_OPTION_TOGGLE_KEYS
from ciel_runtime_support import (
    claude_stream_recovery_settings,
    dangerous_rm_auto_allow,
    oauth_token_menu,
    runtime_input_retry,
    web_access_menu,
)
from ciel_runtime_support.prelaunch_launch_preference import (
    preferred_launch_panel_index,
    remember_launch_action,
)
from ciel_runtime_support.provider_adapters import PROVIDER_LABELS
from ciel_runtime_support.runtime_constants import (
    LANGUAGES,
    PRELAUNCH_CANCEL,
    PRELAUNCH_LAUNCH_AGY,
    PRELAUNCH_LAUNCH_CLAUDE,
    PRELAUNCH_LAUNCH_CODEX,
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
    PRELAUNCH_LAUNCH_CODEX_REMOTE,
    PRELAUNCH_RELOAD,
)
from ciel_runtime_support.web_endpoints import current_web_workspace, web_backend_settings


MAIN_MENU_ACTIONS: tuple[str, ...] = (
    "language",
    "provider",
    "api-key",
    "base-url",
    "model",
    "advisor-model",
    "options",
    "log-level",
    "test",
    "launch-menu",
    "external-events",
    "remote-instructions",
    "workspace-mcp",
    "request-limits",
    "web-backend",
    "oauth-tokens",
    "web-access",
    "dangerous-rm",
    "session-backup",
    "provider-fallback",
    "unattended-restart",
    "work-settings",
    "session-api-keys",
    "quit",
)


def _workspace_state_dir():
    from ciel_runtime_support.runtime_paths import WORKSPACE_STATE_DIR

    return WORKSPACE_STATE_DIR


def _restart_panel_rows() -> tuple[list[str], list[str]]:
    """The restart panel: the reboot script (unattended restart), then the live
    sessions a safe restart can be queued for, with their input holds."""

    from ciel_runtime_support import runtime_session_restart_menu, unattended_restart_menu

    script_rows, script_values = unattended_restart_menu.panel_rows(_workspace_state_dir(), Path.cwd())
    live_rows, live_values = runtime_session_restart_menu.panel_rows(runtime_session_restart_menu.menu_service())
    # One Back row, at the end.
    rows, values = script_rows[:-1], script_values[:-1]
    return rows + ["Safe restart of a live session"] + live_rows, values + ["__info__"] + live_values


def _stream_recovery_recent() -> list[dict[str, Any]]:
    """This router instance's last stream recovery decisions, read-only."""

    from ciel_runtime_support.claude_stream_recovery_runtime import LEDGER_NAME, StreamRecoveryLedger
    from ciel_runtime_support.runtime_paths import ROUTER_INSTANCE_DIR

    return StreamRecoveryLedger(ROUTER_INSTANCE_DIR / LEDGER_NAME, lambda _level, _message: None).recent()


@dataclass(frozen=True, slots=True)
class PrelaunchConstants:
    LANGUAGES: Any
    LLM_OPTION_TOGGLE_KEYS: Any
    MAIN_MENU_ACTIONS: Any
    PRELAUNCH_CANCEL: Any
    PRELAUNCH_LAUNCH_AGY: Any
    PRELAUNCH_LAUNCH_CLAUDE: Any
    PRELAUNCH_LAUNCH_CODEX: Any
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER: Any
    PRELAUNCH_LAUNCH_CODEX_REMOTE: Any
    PROVIDER_LABELS: Any


def build_default_prelaunch_constants() -> PrelaunchConstants:
    """Build the menu's immutable presentation and dispatch constants."""
    return PrelaunchConstants(
        LANGUAGES=LANGUAGES,
        LLM_OPTION_TOGGLE_KEYS=LLM_OPTION_TOGGLE_KEYS,
        MAIN_MENU_ACTIONS=MAIN_MENU_ACTIONS,
        PRELAUNCH_CANCEL=PRELAUNCH_CANCEL,
        PRELAUNCH_LAUNCH_AGY=PRELAUNCH_LAUNCH_AGY,
        PRELAUNCH_LAUNCH_CLAUDE=PRELAUNCH_LAUNCH_CLAUDE,
        PRELAUNCH_LAUNCH_CODEX=PRELAUNCH_LAUNCH_CODEX,
        PRELAUNCH_LAUNCH_CODEX_APP_SERVER=PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
        PRELAUNCH_LAUNCH_CODEX_REMOTE=PRELAUNCH_LAUNCH_CODEX_REMOTE,
        PROVIDER_LABELS=PROVIDER_LABELS,
    )


@dataclass(frozen=True, slots=True)
class PrelaunchLaunchPolicy:
    agy_launch_enabled_for_provider: Callable[..., Any]
    claude_launch_enabled_for_provider: Callable[..., Any]
    codex_launch_enabled_for_provider: Callable[..., Any]
    launch_blockers_require_api_key: Callable[..., Any]
    launch_readiness_errors: Callable[..., Any]
    launch_kimi: Callable[..., Any]
    launch_grok: Callable[..., Any] = lambda *_args, **_kwargs: 0
    launch_zcode: Callable[..., Any] = lambda *_args, **_kwargs: 0
    launch_muse: Callable[..., Any] = lambda *_args, **_kwargs: 0
    launch_codex_desktop: Callable[..., Any] = lambda *_args, **_kwargs: 0


@dataclass(frozen=True, slots=True)
class PrelaunchConfig:
    clear_model_cache: Callable[..., Any]
    current_provider_panel_choice: Callable[..., Any]
    default_base_url: Callable[..., Any]
    get_current_provider: Callable[..., Any]
    load_config: Callable[..., Any]
    preflight_lines: Callable[..., Any]
    provider_menu_label: Callable[..., Any]
    save_config: Callable[..., Any]
    settings_ready_except_api_key: Callable[..., Any]
    read_model_list_cache: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class PrelaunchTerminal:
    default_prelaunch_action: Callable[..., Any]
    enable_ansi: Callable[..., Any]
    main_menu_rows: Callable[..., Any]
    prelaunch_action_index: Callable[..., Any]
    prompt_menu_multiline_value: Callable[..., Any]
    prompt_menu_value: Callable[..., Any]
    read_clipboard_text: Callable[..., Any]
    read_menu_key: Callable[..., Any]
    render_prelaunch_screen: Callable[..., Any]
    self_cmd: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class PrelaunchPanelRows:
    advisor_model_panel_rows: Callable[..., Any]
    api_key_panel_rows: Callable[..., Any]
    base_url_panel_rows: Callable[..., Any]
    context_setup_panel_rows: Callable[..., Any]
    language_panel_rows: Callable[..., Any]
    llm_option_panel_rows: Callable[..., Any]
    llm_preset_panel_rows: Callable[..., Any]
    log_level_panel_rows: Callable[..., Any]
    model_panel_rows: Callable[..., Any]
    provider_panel_rows: Callable[..., Any]


@dataclass(frozen=True, slots=True)
class PrelaunchSecrets:
    clear_api_key_config: Callable[..., Any]
    mask_secret: Callable[..., Any]
    parse_api_key_list: Callable[..., Any]
    secret_fingerprint: Callable[..., Any]
    store_api_key_input_config: Callable[..., Any]
    store_api_keys_config: Callable[..., Any]
    copilot_oauth_action: Callable[..., Any]
    kimi_oauth_action: Callable[..., Any]
    zai_oauth_action: Callable[..., Any] = lambda _action: []
    muse_oauth_action: Callable[..., Any] = lambda _action: []


@dataclass(frozen=True, slots=True)
class PrelaunchMutations:
    apply_context_setup_config: Callable[..., Any]
    apply_llm_preset_config: Callable[..., Any]
    apply_timeout_profile_to_provider: Callable[..., Any]
    set_advisor_model_config: Callable[..., Any]
    set_base_url_config: Callable[..., Any]
    set_llm_option_config: Callable[..., Any]
    set_log_level_config: Callable[..., Any]
    set_model_config: Callable[..., Any]
    set_provider_choice_config: Callable[..., Any]
    request_limits: Any


@dataclass(frozen=True, slots=True)
class PrelaunchOptions:
    llm_option_current_bool: Callable[..., Any]
    llm_option_prompt_default: Callable[..., Any]
    timeout_profile_panel_rows: Callable[..., Any]
    web_backend_panel_rows: Callable[..., Any]
    set_web_backend_config: Callable[..., Any]
    external_event_panel_rows: Callable[..., Any] = lambda _cfg: (["Back"], ["back"])
    set_external_event_config: Callable[..., Any] = lambda _key, _value: []
    launch_panel_rows: Callable[..., Any] = lambda _cfg: (["Back"], ["back"])
    remote_instruction_panel_rows: Callable[..., Any] = lambda _cfg: (["Back"], ["back"])
    set_remote_instruction_config: Callable[..., Any] = lambda _key, _value: []
    workspace_mcp: Any = None
    # () -> session_api_key_client.SessionApiKeyClient for this workspace's router;
    # None hides nothing but makes the panel say no router client is available.
    session_api_key_client: Callable[[], Any] | None = None


@dataclass(frozen=True, slots=True)
class PrelaunchServices:
    constants: PrelaunchConstants
    terminal: PrelaunchTerminal
    config: PrelaunchConfig
    launch_policy: PrelaunchLaunchPolicy
    panel_rows: PrelaunchPanelRows
    mutations: PrelaunchMutations
    secrets: PrelaunchSecrets
    options: PrelaunchOptions


def guarded_zai_oauth_action(action: str, operation: Callable[[str], list[str]]) -> list[str]:
    try:
        return operation(action)
    except RuntimeError as exc:
        return [f"Z.AI OAuth failed: {exc}"]


def run_prelaunch_menu(passthrough: list[str] | None = None,
    *,
    services: PrelaunchServices,
) -> int:
    LANGUAGES = services.constants.LANGUAGES
    LLM_OPTION_TOGGLE_KEYS = services.constants.LLM_OPTION_TOGGLE_KEYS
    MAIN_MENU_ACTIONS = services.constants.MAIN_MENU_ACTIONS
    PRELAUNCH_CANCEL = services.constants.PRELAUNCH_CANCEL
    PRELAUNCH_LAUNCH_AGY = services.constants.PRELAUNCH_LAUNCH_AGY
    PRELAUNCH_LAUNCH_CLAUDE = services.constants.PRELAUNCH_LAUNCH_CLAUDE
    PRELAUNCH_LAUNCH_CODEX = services.constants.PRELAUNCH_LAUNCH_CODEX
    PRELAUNCH_LAUNCH_CODEX_APP_SERVER = services.constants.PRELAUNCH_LAUNCH_CODEX_APP_SERVER
    PRELAUNCH_LAUNCH_CODEX_REMOTE = services.constants.PRELAUNCH_LAUNCH_CODEX_REMOTE
    PROVIDER_LABELS = services.constants.PROVIDER_LABELS
    advisor_model_panel_rows = services.panel_rows.advisor_model_panel_rows
    agy_launch_enabled_for_provider = services.launch_policy.agy_launch_enabled_for_provider
    api_key_panel_rows = services.panel_rows.api_key_panel_rows
    apply_context_setup_config = services.mutations.apply_context_setup_config
    apply_llm_preset_config = services.mutations.apply_llm_preset_config
    apply_timeout_profile_to_provider = services.mutations.apply_timeout_profile_to_provider
    base_url_panel_rows = services.panel_rows.base_url_panel_rows
    claude_launch_enabled_for_provider = services.launch_policy.claude_launch_enabled_for_provider
    clear_api_key_config = services.secrets.clear_api_key_config
    clear_model_cache = services.config.clear_model_cache
    codex_launch_enabled_for_provider = services.launch_policy.codex_launch_enabled_for_provider
    context_setup_panel_rows = services.panel_rows.context_setup_panel_rows
    current_provider_panel_choice = services.config.current_provider_panel_choice
    default_base_url = services.config.default_base_url
    default_prelaunch_action = services.terminal.default_prelaunch_action
    enable_ansi = services.terminal.enable_ansi
    get_current_provider = services.config.get_current_provider
    language_panel_rows = services.panel_rows.language_panel_rows
    launch_blockers_require_api_key = services.launch_policy.launch_blockers_require_api_key
    launch_readiness_errors = services.launch_policy.launch_readiness_errors
    launch_kimi = services.launch_policy.launch_kimi
    launch_grok = services.launch_policy.launch_grok
    launch_zcode = services.launch_policy.launch_zcode
    launch_muse = services.launch_policy.launch_muse
    launch_codex_desktop = services.launch_policy.launch_codex_desktop
    llm_option_current_bool = services.options.llm_option_current_bool
    llm_option_panel_rows = services.panel_rows.llm_option_panel_rows
    llm_option_prompt_default = services.options.llm_option_prompt_default
    llm_preset_panel_rows = services.panel_rows.llm_preset_panel_rows
    load_config = services.config.load_config
    log_level_panel_rows = services.panel_rows.log_level_panel_rows
    main_menu_rows = services.terminal.main_menu_rows
    mask_secret = services.secrets.mask_secret
    model_panel_rows = services.panel_rows.model_panel_rows
    parse_api_key_list = services.secrets.parse_api_key_list
    preflight_lines = services.config.preflight_lines
    prelaunch_action_index = services.terminal.prelaunch_action_index
    prompt_menu_multiline_value = services.terminal.prompt_menu_multiline_value
    prompt_menu_value = services.terminal.prompt_menu_value
    provider_menu_label = services.config.provider_menu_label
    provider_panel_rows = services.panel_rows.provider_panel_rows
    read_clipboard_text = services.terminal.read_clipboard_text
    read_menu_key = services.terminal.read_menu_key
    read_model_list_cache = services.config.read_model_list_cache
    render_prelaunch_screen = services.terminal.render_prelaunch_screen
    save_config = services.config.save_config
    secret_fingerprint = services.secrets.secret_fingerprint
    self_cmd = services.terminal.self_cmd
    set_advisor_model_config = services.mutations.set_advisor_model_config
    set_base_url_config = services.mutations.set_base_url_config
    set_llm_option_config = services.mutations.set_llm_option_config
    set_log_level_config = services.mutations.set_log_level_config
    set_model_config = services.mutations.set_model_config
    set_provider_choice_config = services.mutations.set_provider_choice_config
    settings_ready_except_api_key = services.config.settings_ready_except_api_key
    store_api_key_input_config = services.secrets.store_api_key_input_config
    store_api_keys_config = services.secrets.store_api_keys_config
    copilot_oauth_action = services.secrets.copilot_oauth_action
    kimi_oauth_action = services.secrets.kimi_oauth_action
    zai_oauth_action = services.secrets.zai_oauth_action
    muse_oauth_action = services.secrets.muse_oauth_action
    timeout_profile_panel_rows = services.options.timeout_profile_panel_rows
    web_backend_panel_rows = services.options.web_backend_panel_rows
    set_web_backend_config = services.options.set_web_backend_config
    external_event_panel_rows = services.options.external_event_panel_rows
    set_external_event_config = services.options.set_external_event_config
    launch_panel_rows = services.options.launch_panel_rows
    remote_instruction_panel_rows = services.options.remote_instruction_panel_rows
    set_remote_instruction_config = services.options.set_remote_instruction_config
    workspace_mcp = services.options.workspace_mcp
    session_api_key_client = services.options.session_api_key_client
    request_limit_panel_rows = services.mutations.request_limits.panel_rows
    request_limit_prompt_default = services.mutations.request_limits.prompt_default
    set_request_limit_config = services.mutations.request_limits.update
    passthrough = list(passthrough or [])
    enable_ansi()
    cfg = load_config()
    provider, _pcfg = get_current_provider(cfg)
    initial_action = default_prelaunch_action(provider)
    main_idx = prelaunch_action_index(initial_action) if settings_ready_except_api_key() else 0
    panel: str | None = None
    settings_key = ''
    settings_parent = 'work-settings'
    # Work settings pin: the fingerprint of the configuration the choice panel
    # showed, and a value refused by a concurrent change, offered again.
    settings_pin: str | None = None
    settings_retry: dict[str, str] = {}
    panel_idx = 0
    panel_rows: list[str] = []
    panel_values: list[str] = []
    panel_last_idx: dict[str, int] = {}
    checks = preflight_lines()
    messages: list[str] = []
    settings_feedback: list[str] | None = None
    first_render = True

    def open_panel(name: str) -> None:
        nonlocal panel, panel_idx, panel_rows, panel_values, messages, first_render
        cfg = load_config()
        provider, pcfg = get_current_provider(cfg)
        panel = name
        panel_idx = panel_last_idx.get(name, 0)
        if name == "language":
            panel_rows, panel_values = language_panel_rows(cfg)
            panel_idx = panel_values.index(cfg.get("language", "en"))
        elif name == "provider":
            panel_rows, panel_values = provider_panel_rows(cfg)
            current_choice = current_provider_panel_choice(provider, pcfg)
            panel_idx = panel_values.index(current_choice) if current_choice in panel_values else 0
        elif name == "api-key":
            panel_rows, panel_values = api_key_panel_rows(provider, pcfg)
        elif name == "base-url":
            panel_rows, panel_values = base_url_panel_rows(provider, pcfg)
        elif name == "model":
            try:
                panel_rows, panel_values = model_panel_rows(
                    provider,
                    pcfg,
                    fetch=provider == "anthropic" and read_model_list_cache(provider, pcfg) is None,
                )
            except Exception as exc:
                panel_rows, panel_values = [f"Model list failed: {type(exc).__name__}: {exc}", "+ Custom model id..."], []
        elif name == "advisor-model":
            try:
                panel_rows, panel_values = advisor_model_panel_rows(
                    provider,
                    pcfg,
                    fetch=provider == "anthropic" and read_model_list_cache(provider, pcfg) is None,
                )
            except Exception as exc:
                panel_rows, panel_values = [f"Advisor model list failed: {type(exc).__name__}: {exc}", "+ Custom advisor model id..."], []
        elif name == "test":
            panel_rows, panel_values = ["Run compatibility test", "Back"], ["run", "back"]
        elif name == "options":
            panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
        elif name == "log-level":
            panel_rows, panel_values = log_level_panel_rows(cfg)
        elif name == "context":
            panel_rows, panel_values = context_setup_panel_rows(provider, pcfg, cfg.get("language", "en"))
        elif name == "preset":
            panel_rows, panel_values = llm_preset_panel_rows(provider, pcfg, cfg.get("language", "en"))
        elif name == "timeout":
            panel_rows, panel_values = timeout_profile_panel_rows(pcfg, cfg.get("language", "en"))
        elif name == "web-backend":
            panel_rows, panel_values = web_backend_panel_rows(cfg)
        elif name == "external-events":
            panel_rows, panel_values = runtime_input_retry.with_panel_rows(*external_event_panel_rows(cfg), cfg)
        elif name == "launch-menu":
            panel_rows, panel_values = launch_panel_rows(cfg)
            if name not in panel_last_idx:
                panel_idx = preferred_launch_panel_index(
                    panel_values, default_prelaunch_action(provider)
                )
        elif name == "remote-instructions":
            panel_rows, panel_values = remote_instruction_panel_rows(cfg)
        elif name == "workspace-mcp":
            panel_rows, panel_values = workspace_mcp.panel_rows(cfg) if workspace_mcp else (["Back"], ["back"])
        elif name == "request-limits":
            panel_rows, panel_values = request_limit_panel_rows(cfg)
        elif name == "oauth-tokens":
            panel_rows, panel_values = oauth_token_menu.panel_rows(_workspace_state_dir())
        elif name == "web-access":
            panel_rows, panel_values = web_access_menu.panel_rows(
                web_access_menu.default_accounts(), web_access_menu.default_token_repository()
            )
        elif name == "dangerous-rm":
            panel_rows, panel_values = claude_stream_recovery_settings.with_panel_rows(
                *dangerous_rm_auto_allow.panel_rows(cfg), cfg, _stream_recovery_recent()
            )
        elif name == "session-backup":
            from ciel_runtime_support import session_backup_menu
            from ciel_runtime_support.runtime_paths import CONFIG_DIR

            panel_rows, panel_values = session_backup_menu.panel_rows(CONFIG_DIR, Path.cwd())
        elif name == "provider-fallback":
            from ciel_runtime_support import provider_failover_menu

            panel_rows, panel_values = provider_failover_menu.panel_rows(load_config())
        elif name in ('work-settings', 'side-settings'):
            from .work_settings_menu import panel_rows as settings_rows
            panel_rows, panel_values = settings_rows(cfg, side=name == 'side-settings')
        elif name == "session-api-keys":
            from ciel_runtime_support import session_api_key_menu

            state, error = session_api_key_menu.load(session_api_key_client)
            panel_rows, panel_values = session_api_key_menu.panel_rows(state, error)
        elif name == "unattended-restart":
            panel_rows, panel_values = _restart_panel_rows()
        if panel_rows:
            panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))

    def close_panel(next_idx: int | None = None) -> None:
        nonlocal panel, panel_idx, panel_rows, panel_values, main_idx
        if panel:
            panel_last_idx[panel] = panel_idx
        panel = None
        panel_idx = 0
        panel_rows = []
        panel_values = []
        if next_idx is not None:
            main_idx = next_idx

    def refresh_checks() -> None:
        nonlocal checks
        checks = preflight_lines()

    def persist_launch_action(action: str) -> None:
        launch_config = load_config()
        if remember_launch_action(launch_config, action):
            save_config(launch_config)

    fd = sys.stdin.fileno()
    old_settings = None
    if os.name != "nt" and os.isatty(fd):
        try:
            import termios
            old_settings = termios.tcgetattr(fd)
            new = termios.tcgetattr(fd)
            new[3] = new[3] & ~(termios.ECHO | termios.ICANON)
            new[6][termios.VMIN] = 1
            new[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, new)
        except Exception:
            fd = -1
    if sys.stdout.isatty():
        sys.stdout.write("\033[?25l")
        sys.stdout.flush()
    def restore_line_mode() -> None:
        if old_settings is not None and fd >= 0:
            try:
                import termios
                termios.tcsetattr(fd, termios.TCSANOW, old_settings)
            except Exception:
                pass

    def restore_raw_mode() -> None:
        if old_settings is not None and fd >= 0:
            try:
                import termios
                new = termios.tcgetattr(fd)
                new[3] = new[3] & ~(termios.ECHO | termios.ICANON)
                new[6][termios.VMIN] = 1
                new[6][termios.VTIME] = 0
                termios.tcsetattr(fd, termios.TCSANOW, new)
            except Exception:
                pass

    try:
        while True:
            if panel in ('work-settings', 'side-settings') and 0 <= panel_idx < len(panel_values):
                from .work_settings_menu import description
                selected_key = panel_values[panel_idx]
                if settings_feedback is not None:
                    messages = settings_feedback
                    settings_feedback = None
                else:
                    messages = [description(load_config(), selected_key)] if selected_key != 'back' else []
            elif panel == 'work-setting-choice' and 0 <= panel_idx < len(panel_values):
                from .work_settings_menu import description
                messages = [description(load_config(), settings_key, panel_values[panel_idx])]
            first_render = render_prelaunch_screen(main_idx, panel, panel_idx, panel_rows, checks, messages, first_render)
            key = read_menu_key(fd) if fd >= 0 else read_menu_key()
            if panel:
                panel_name = panel
                if key in ("up", "k"):
                    panel_idx = (panel_idx - 1) % max(1, len(panel_rows))
                    panel_last_idx[panel_name] = panel_idx
                    continue
                if key in ("down", "j"):
                    panel_idx = (panel_idx + 1) % max(1, len(panel_rows))
                    panel_last_idx[panel_name] = panel_idx
                    continue
                if key in ("pageup", "pagedown", "home", "end"):
                    if key == "home":
                        panel_idx = 0
                    elif key == "end":
                        panel_idx = max(0, len(panel_rows) - 1)
                    else:
                        step = 10 if key == "pagedown" else -10
                        panel_idx = max(0, min(len(panel_rows) - 1, panel_idx + step))
                    panel_last_idx[panel_name] = panel_idx
                    continue
                if key in ("esc", "left", "q"):
                    if panel == 'work-setting-choice':
                        open_panel(settings_parent)
                    else:
                        close_panel()
                    continue
                if key != "enter":
                    continue
                cfg = load_config()
                provider, pcfg = get_current_provider(cfg)
                value = panel_values[panel_idx] if panel_idx < len(panel_values) else ""
                if panel == "launch-menu":
                    if value == "back":
                        close_panel()
                        continue
                    action = value
                    cfg = load_config()
                    provider, pcfg = get_current_provider(cfg)
                    if action == "launch":
                        if not claude_launch_enabled_for_provider(provider):
                            messages = [f"Launch Claude Code is disabled while {provider_menu_label(provider, pcfg)} provider is selected."]
                            continue
                        blockers = launch_readiness_errors()
                        if blockers:
                            messages = blockers
                            if launch_blockers_require_api_key(blockers):
                                main_idx = list(MAIN_MENU_ACTIONS).index("api-key")
                                open_panel("api-key")
                                if "input" in panel_values:
                                    panel_idx = panel_values.index("input")
                                messages = [
                                    *blockers,
                                    f"Opening API key setup for {PROVIDER_LABELS.get(provider, provider)}.",
                                ]
                            continue
                        persist_launch_action(action)
                        return PRELAUNCH_LAUNCH_CLAUDE
                    if action in {"launch-codex", "launch-codex-app-server", "launch-codex-remote"}:
                        if not codex_launch_enabled_for_provider(provider):
                            messages = [f"Launch Codex is disabled while {provider_menu_label(provider, pcfg)} provider is selected."]
                            continue
                        blockers = launch_readiness_errors()
                        if blockers:
                            messages = blockers
                            continue
                        persist_launch_action(action)
                        return {
                            "launch-codex": PRELAUNCH_LAUNCH_CODEX,
                            "launch-codex-app-server": PRELAUNCH_LAUNCH_CODEX_APP_SERVER,
                            "launch-codex-remote": PRELAUNCH_LAUNCH_CODEX_REMOTE,
                        }[action]
                    if action == "launch-agy":
                        if not agy_launch_enabled_for_provider(provider):
                            messages = ["Launch AGY is disabled until you select AGY or AGY Routed as the provider."]
                            continue
                        blockers = launch_readiness_errors()
                        if blockers:
                            messages = blockers
                            continue
                        persist_launch_action(action)
                        return PRELAUNCH_LAUNCH_AGY
                    if action == "launch-kimi":
                        if provider != "kimi":
                            messages = ["Launch Kimi Code is disabled until Kimi Native or Kimi Routed is selected."]
                            continue
                        persist_launch_action(action)
                        launch_kimi([])
                        return PRELAUNCH_CANCEL
                    if action == "launch-grok":
                        persist_launch_action(action)
                        launch_grok([])
                        return PRELAUNCH_CANCEL
                    if action == "launch-zcode":
                        persist_launch_action(action)
                        launch_zcode([])
                        return PRELAUNCH_CANCEL
                    if action == "launch-muse":
                        persist_launch_action(action)
                        launch_muse([])
                        return PRELAUNCH_CANCEL
                    if action == "launch-codex-desktop":
                        if not codex_launch_enabled_for_provider(provider):
                            messages = [f"Launch Codex desktop app is disabled while {provider_menu_label(provider, pcfg)} provider is selected."]
                            continue
                        blockers = launch_readiness_errors()
                        if blockers:
                            messages = blockers
                            continue
                        persist_launch_action(action)
                        launch_codex_desktop([])
                        return PRELAUNCH_CANCEL
                    continue
                if panel == "language" and value:
                    cfg["language"] = value
                    save_config(cfg)
                    messages = [f"Language set to {value} ({LANGUAGES[value]})."]
                    refresh_checks()
                    close_panel(1)
                elif panel == "provider" and value:
                    messages = set_provider_choice_config(value)
                    refresh_checks()
                    cfg = load_config()
                    provider, _pcfg = get_current_provider(cfg)
                    if provider == "codex":
                        close_panel(prelaunch_action_index(default_prelaunch_action(provider)))
                    else:
                        main_idx = 4
                        open_panel("model")
                elif panel == "model":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__refresh_models__":
                        panel_rows, panel_values = ["Refreshing provider model list..."], []
                        first_render = render_prelaunch_screen(main_idx, panel, 0, panel_rows, checks, messages, first_render)
                        try:
                            panel_rows, panel_values = model_panel_rows(provider, pcfg, fetch=True, force_refresh=True)
                            messages = [f"Model list refreshed: {max(0, len(panel_values) - 3)} model(s)."]
                        except Exception as exc:
                            messages = [f"Model list refresh failed: {type(exc).__name__}: {exc}"]
                            panel_rows, panel_values = model_panel_rows(provider, pcfg, fetch=False)
                        panel_idx = 0
                        panel_last_idx["model"] = 0
                        refresh_checks()
                        continue
                    if value == "__custom__" or panel_idx >= len(panel_values):
                        model_value = prompt_menu_value("Model id or alias", restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                    else:
                        model_value = value
                    if model_value:
                        messages = set_model_config(model_value)
                        refresh_checks()
                    close_panel(5)
                elif panel == "advisor-model":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__refresh_models__":
                        panel_rows, panel_values = ["Refreshing provider model list..."], []
                        first_render = render_prelaunch_screen(main_idx, panel, 0, panel_rows, checks, messages, first_render)
                        try:
                            panel_rows, panel_values = advisor_model_panel_rows(provider, pcfg, fetch=True, force_refresh=True)
                            messages = [f"Model list refreshed: {max(0, len(panel_values) - 4)} advisor model(s)."]
                        except Exception as exc:
                            messages = [f"Model list refresh failed: {type(exc).__name__}: {exc}"]
                            panel_rows, panel_values = advisor_model_panel_rows(provider, pcfg, fetch=False)
                        panel_idx = 0
                        panel_last_idx["advisor-model"] = 0
                        refresh_checks()
                        continue
                    if value == "__custom__" or panel_idx >= len(panel_values):
                        advisor_value = prompt_menu_value("Advisor model id", "deepseek-v4-pro", restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                    else:
                        advisor_value = value
                    messages = set_advisor_model_config(advisor_value)
                    refresh_checks()
                    close_panel(6)
                elif panel == "api-key":
                    if value == "back":
                        close_panel()
                    elif value == "kimi-oauth-login":
                        messages = kimi_oauth_action("login")
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel_rows, panel_values = api_key_panel_rows(provider, pcfg)
                        panel_idx = 0
                    elif value.startswith("zai-oauth-"):
                        oauth_value = value.removeprefix("zai-oauth-")
                        profile = "start-plan" if oauth_value.startswith("start-plan-") else "coding-plan"
                        action = oauth_value.removeprefix("start-plan-")
                        messages = guarded_zai_oauth_action(
                            action,
                            (
                                (lambda selected_action: zai_oauth_action(selected_action, profile=profile))
                                if profile == "start-plan"
                                else zai_oauth_action
                            ),
                        )
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel_rows, panel_values = api_key_panel_rows(provider, pcfg)
                        panel_idx = 0
                    elif value.startswith("muse-oauth-"):
                        messages = muse_oauth_action(value.removeprefix("muse-oauth-"))
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel_rows, panel_values = api_key_panel_rows(provider, pcfg)
                        panel_idx = 0
                    elif value.startswith("oauth-"):
                        messages = copilot_oauth_action(
                            value.removeprefix("oauth-")
                        )
                        refresh_checks()
                        close_panel(3)
                    elif value == "input":
                        key_value = prompt_menu_value(f"API key for {provider}", secret=True, restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        if key_value:
                            messages = store_api_key_input_config(provider, key_value)
                            refresh_checks()
                        close_panel(3)
                    elif value == "multi-input":
                        key_value = prompt_menu_multiline_value(
                            f"API keys for {provider} (comma/newline separated)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        if key_value:
                            messages = store_api_keys_config(provider, parse_api_key_list(key_value))
                            refresh_checks()
                        close_panel(3)
                    elif value == "env":
                        default_env = {
                            "anthropic": "ANTHROPIC_API_KEY",
                            "deepseek": "DEEPSEEK_API_KEY",
                            "opencode": "OPENCODE_API_KEY",
                            "opencode-go": "OPENCODE_API_KEY",
                            "kimi": "KIMI_API_KEY",
                            "nvidia-hosted": "NVIDIA_API_KEY",
                            "ollama-cloud": "OLLAMA_API_KEY",
                            "openrouter": "OPENROUTER_API_KEY",
                            "fireworks": "FIREWORKS_API_KEY",
                            "meta": "MODEL_API_KEY",
                        }.get(provider, "API_KEY")
                        env_name = prompt_menu_value("Environment variable name", default_env, restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        key_value = os.environ.get(env_name, "").strip()
                        if key_value:
                            messages = store_api_key_input_config(provider, key_value)
                        else:
                            messages = [f"Environment variable {env_name} is empty or not set."]
                        refresh_checks()
                        close_panel(3)
                    elif value == "multi-env":
                        default_env = {
                            "anthropic": "ANTHROPIC_API_KEYS",
                            "deepseek": "DEEPSEEK_API_KEYS",
                            "opencode": "OPENCODE_API_KEYS",
                            "opencode-go": "OPENCODE_API_KEYS",
                            "kimi": "KIMI_API_KEYS",
                            "nvidia-hosted": "NVIDIA_API_KEYS",
                            "ollama-cloud": "OLLAMA_API_KEYS",
                            "openrouter": "OPENROUTER_API_KEYS",
                            "fireworks": "FIREWORKS_API_KEYS",
                            "meta": "MODEL_API_KEYS",
                        }.get(provider, "API_KEYS")
                        env_name = prompt_menu_value("Environment variable name", default_env, restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        key_value = os.environ.get(env_name, "").strip()
                        if key_value:
                            messages = store_api_keys_config(provider, parse_api_key_list(key_value))
                        else:
                            messages = [f"Environment variable {env_name} is empty or not set."]
                        refresh_checks()
                        close_panel(3)
                    elif value == "clipboard":
                        key_value = read_clipboard_text()
                        if not key_value:
                            messages = ["Clipboard did not contain readable text."]
                        else:
                            confirm = prompt_menu_value(f"Clipboard contains {mask_secret(key_value)}. Store it? y/N", restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                            if confirm.lower().startswith("y"):
                                messages = store_api_key_input_config(provider, key_value)
                            else:
                                messages = ["Clipboard API key was not stored."]
                        refresh_checks()
                        close_panel(3)
                    elif value == "multi-clipboard":
                        key_value = read_clipboard_text()
                        keys = parse_api_key_list(key_value)
                        if not keys:
                            messages = ["Clipboard did not contain readable API keys."]
                        else:
                            primary = f"{mask_secret(keys[0])}; fp {secret_fingerprint(keys[0])}"
                            confirm = prompt_menu_value(
                                f"Clipboard contains {len(keys)} key(s); primary {primary}. Store with round-robin? y/N",
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            )
                            if confirm.lower().startswith("y"):
                                messages = store_api_keys_config(provider, keys)
                            else:
                                messages = ["Clipboard API keys were not stored."]
                        refresh_checks()
                        close_panel(3)
                    elif value == "clear":
                        messages = clear_api_key_config(provider)
                        refresh_checks()
                        close_panel(3)
                elif panel == "base-url":
                    if value == "back":
                        close_panel()
                    elif value == "default":
                        messages = set_base_url_config(provider, default_base_url(provider))
                        refresh_checks()
                        close_panel(4)
                    elif value == "edit":
                        default = pcfg.get("base_url") or default_base_url(provider)
                        url = prompt_menu_value(f"Base URL for {provider}", default, restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        if url:
                            messages = set_base_url_config(provider, url)
                            refresh_checks()
                        close_panel(4)
                elif panel == "test":
                    if value == "back":
                        close_panel()
                    else:
                        panel_rows, panel_values = ["Testing current provider/model..."], []
                        first_render = render_prelaunch_screen(main_idx, panel, 0, panel_rows, checks, messages, first_render)
                        _, out = self_cmd(["test"])
                        lines = [line for line in out.splitlines() if line.strip()]
                        messages = lines[-8:] if lines else ["Test produced no output."]
                        test_ok = "Compatibility: OK" in out
                        refresh_checks()
                        close_panel(9 if test_ok else 4)
                elif panel == "log-level":
                    if value == "back":
                        close_panel()
                    elif value:
                        messages = set_log_level_config(value)
                        refresh_checks()
                        cfg = load_config()
                        panel_rows, panel_values = log_level_panel_rows(cfg)
                        panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "web-backend":
                    if value == "back":
                        close_panel()
                        continue
                    if value == 'router_registry':
                        from .router_registry_recovery import menu_recover
                        from .runtime_paths import WORKSPACE_ROUTER_REGISTRY_PATH
                        messages = menu_recover(WORKSPACE_ROUTER_REGISTRY_PATH,
                            lambda label, default: prompt_menu_value(label, default,
                                restore_tty=restore_line_mode, raw_tty=restore_raw_mode))
                        continue
                    web_config = web_backend_settings(cfg, current_web_workspace())
                    if value == "enabled":
                        messages = set_web_backend_config(
                            "enabled",
                            not web_config.enabled,
                        )
                    elif value == "host":
                        entered = prompt_menu_value(
                            "Web bind address",
                            web_config.host,
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        if not entered:
                            continue
                        messages = set_web_backend_config("host", entered)
                    elif value == "port":
                        entered = prompt_menu_value(
                            "Web port",
                            str(web_config.port or ""),
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        if not entered:
                            continue
                        messages = set_web_backend_config("port", entered)
                    elif value == "tailscale":
                        messages = set_web_backend_config(
                            "tailscale",
                            not web_config.tailscale_https,
                        )
                    elif value in {"tls_mode", "tls_cert_file", "tls_key_file", "tls_server_names",
                                   "acme_directory_url", "acme_profile", "acme_contacts"}:
                        defaults = {
                            "tls_mode": web_config.tls_mode,
                            "tls_cert_file": web_config.tls_cert_file,
                            "tls_key_file": "",
                            "tls_server_names": ",".join(web_config.tls_server_names),
                            "acme_directory_url": web_config.acme_directory_url,
                            "acme_profile": web_config.acme_profile,
                            "acme_contacts": ",".join(web_config.acme_contacts),
                        }
                        entered = prompt_menu_value(
                            value.replace("_", " ").title(), defaults[value],
                            restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        if not entered:
                            continue
                        messages = set_web_backend_config(value, entered)
                    else:
                        continue
                    return PRELAUNCH_RELOAD
                elif panel == "external-events":
                    if value == "back":
                        close_panel()
                        continue
                    if runtime_input_retry.handles(value):
                        entered = prompt_menu_value(
                            runtime_input_retry.prompt_label(value),
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        cfg = load_config()
                        messages = runtime_input_retry.apply(cfg, value, entered)
                        save_config(cfg)
                    elif value in {"enabled", "transport", "discovery_enabled", "test_default_override"}:
                        messages = set_external_event_config(value, "toggle")
                    elif value in {"refresh_receiver", "reconnect_receiver", "recover_sse_delivery"}:
                        messages = set_external_event_config(value, None)
                    elif value == "discovery_instruction":
                        entered = prompt_menu_value(
                            "Work discovery instruction (literal or %ENV%/${ENV}/{ENV})",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value == "idle_timeout_seconds":
                        entered = prompt_menu_value(
                            "SSE idle timeout (1-300 seconds; blank restores automatic)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value == "input_transport":
                        entered = prompt_menu_value(
                            "Runtime input transport (auto/session_socket/tty/router)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered or "auto")
                    elif value == "url":
                        entered = prompt_menu_value(
                            "SSE URL (blank for webhook mode)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value == "event_types":
                        entered = prompt_menu_value(
                            "Allowed CloudEvent types (comma separated; blank allows all)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value == "cursor_json_pointer":
                        entered = prompt_menu_value(
                            "Cursor JSON pointer (blank uses the SSE id field; example: /data/stream_id)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value == "cursor_query_parameter":
                        entered = prompt_menu_value(
                            "Reconnect cursor query parameter (blank uses Last-Event-ID)",
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_external_event_config(value, entered)
                    elif value in {"webhook_secret", "authorization"}:
                        label = "Standard Webhooks whsec_ secret" if value == "webhook_secret" else "SSE bearer token"
                        entered = prompt_menu_value(
                            label,
                            secret=True,
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        if not entered:
                            continue
                        messages = set_external_event_config(value, entered)
                    else:
                        continue
                    cfg = load_config()
                    panel_rows, panel_values = runtime_input_retry.with_panel_rows(*external_event_panel_rows(cfg), cfg)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "remote-instructions":
                    if value == "back":
                        close_panel()
                        continue
                    if value in {"enabled", "auto_reload"}:
                        messages = set_remote_instruction_config(value, "toggle")
                    elif value == "sync":
                        messages = set_remote_instruction_config("sync", "")
                    elif value in {
                        "claude_url",
                        "codex_url",
                        "agy_url",
                        "kimi_url",
                        "grok_url",
                        "authorization",
                        "timeout_seconds",
                    }:
                        entered = prompt_menu_value(
                            "HTTP GET URL (blank clears)" if value.endswith("_url") else (
                                "Authorization header (for example: Bearer %SYSTEM_PROMPT_AUTH%)"
                                if value == "authorization" else "HTTP timeout seconds"
                            ),
                            "" if value == "authorization" else str((cfg.get("remote_instructions") or {}).get(value) or ""),
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        )
                        messages = set_remote_instruction_config(value, entered)
                    else:
                        continue
                    cfg = load_config()
                    panel_rows, panel_values = remote_instruction_panel_rows(cfg)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "workspace-mcp":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    try:
                        if value.startswith("toggle:"):
                            messages = workspace_mcp.update(value)
                        elif value == "remove":
                            name = prompt_menu_value(
                                "MCP module id to remove",
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            )
                            if not name:
                                continue
                            messages = workspace_mcp.update("remove", name)
                        elif value in {"add-stdio", "add-http"}:
                            name = prompt_menu_value(
                                "MCP module id",
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            )
                            if not name:
                                continue
                            runtimes = prompt_menu_value(
                                "Runtimes (comma separated: claude,codex)",
                                "claude,codex",
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            )
                            item: dict[str, Any] = {
                                "name": name,
                                "runtimes": [part.strip() for part in runtimes.split(",") if part.strip()],
                                "protocol": "auto",
                            }
                            if value == "add-stdio":
                                command = prompt_menu_value(
                                    "stdio command",
                                    restore_tty=restore_line_mode,
                                    raw_tty=restore_raw_mode,
                                )
                                if not command:
                                    continue
                                arguments = prompt_menu_value(
                                    "Arguments (JSON array, or blank)",
                                    "[]",
                                    restore_tty=restore_line_mode,
                                    raw_tty=restore_raw_mode,
                                )
                                try:
                                    parsed_args = json.loads(arguments or "[]")
                                except (TypeError, ValueError, json.JSONDecodeError) as exc:
                                    raise ValueError("Arguments must be a JSON array") from exc
                                if not isinstance(parsed_args, list):
                                    raise ValueError("Arguments must be a JSON array")
                                env_vars = prompt_menu_value(
                                    "Environment variable names to forward (comma separated, blank for none)",
                                    restore_tty=restore_line_mode,
                                    raw_tty=restore_raw_mode,
                                )
                                item.update(
                                    command=command,
                                    args=[str(arg) for arg in parsed_args],
                                    env_vars=[
                                        part.strip()
                                        for part in env_vars.split(",")
                                        if part.strip()
                                    ],
                                )
                            else:
                                url = prompt_menu_value(
                                    "Streamable HTTP MCP URL",
                                    restore_tty=restore_line_mode,
                                    raw_tty=restore_raw_mode,
                                )
                                if not url:
                                    continue
                                bearer_env = prompt_menu_value(
                                    "Bearer token environment variable (blank for none)",
                                    restore_tty=restore_line_mode,
                                    raw_tty=restore_raw_mode,
                                )
                                item.update(url=url, bearer_token_env_var=bearer_env.strip())
                            messages = workspace_mcp.update(value, item)
                        else:
                            continue
                    except Exception as exc:
                        messages = [f"Workspace MCP update failed: {type(exc).__name__}: {exc}"]
                    cfg = load_config()
                    panel_rows, panel_values = workspace_mcp.panel_rows(cfg)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "request-limits":
                    if value == "back":
                        close_panel()
                        continue
                    try:
                        if value == "reset":
                            messages = set_request_limit_config("reset", "")
                        elif value:
                            entered = prompt_menu_value(
                                "Limit size (bare numbers are MiB)",
                                request_limit_prompt_default(cfg, value),
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            )
                            if not entered:
                                continue
                            messages = set_request_limit_config(value, entered)
                        else:
                            continue
                    except Exception as exc:
                        messages = [f"Request limit update failed: {type(exc).__name__}: {exc}"]
                    cfg = load_config()
                    panel_rows, panel_values = request_limit_panel_rows(cfg)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "oauth-tokens":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    restore_line_mode()
                    try:
                        messages = oauth_token_menu.apply(
                            value,
                            _workspace_state_dir(),
                            lambda label, default: prompt_menu_value(
                                label,
                                default,
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            ),
                        )
                    finally:
                        restore_raw_mode()
                    panel_rows, panel_values = oauth_token_menu.panel_rows(_workspace_state_dir())
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "web-access":
                    if value == "back":
                        close_panel()
                        continue
                    accounts = web_access_menu.default_accounts()
                    token_repository = web_access_menu.default_token_repository()
                    messages = web_access_menu.apply(
                        value,
                        accounts,
                        token_repository,
                        lambda label, default: prompt_menu_value(
                            label,
                            default,
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        ),
                        lambda label: prompt_menu_value(
                            label,
                            "",
                            secret=True,
                            restore_tty=restore_line_mode,
                            raw_tty=restore_raw_mode,
                        ),
                    )
                    panel_rows, panel_values = web_access_menu.panel_rows(accounts, token_repository)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "session-api-keys":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    from ciel_runtime_support import session_api_key_menu

                    messages = session_api_key_menu.apply(
                        value,
                        session_api_key_client,
                        lambda label, default: prompt_menu_value(
                            label, default, restore_tty=restore_line_mode, raw_tty=restore_raw_mode,
                        ),
                        lambda label: prompt_menu_value(
                            label, "", secret=True, restore_tty=restore_line_mode, raw_tty=restore_raw_mode,
                        ),
                    )
                    state, error = session_api_key_menu.load(session_api_key_client)
                    panel_rows, panel_values = session_api_key_menu.panel_rows(state, error)
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "dangerous-rm":
                    if value == "back":
                        close_panel()
                        continue
                    cfg = load_config()
                    if claude_stream_recovery_settings.handles(value):
                        messages = claude_stream_recovery_settings.apply(cfg, value)
                    else:
                        messages = dangerous_rm_auto_allow.toggle(cfg)
                    save_config(cfg)
                    panel_rows, panel_values = claude_stream_recovery_settings.with_panel_rows(
                        *dangerous_rm_auto_allow.panel_rows(cfg), cfg, _stream_recovery_recent()
                    )
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "session-backup":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    from ciel_runtime_support import session_backup_menu
                    from ciel_runtime_support.runtime_paths import CONFIG_DIR

                    restore_line_mode()
                    try:
                        messages = session_backup_menu.apply(
                            CONFIG_DIR,
                            Path.cwd(),
                            value,
                            lambda label, default, secret=False: prompt_menu_value(
                                label,
                                default,
                                secret,
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            ),
                        )
                    finally:
                        restore_raw_mode()
                    panel_rows, panel_values = session_backup_menu.panel_rows(CONFIG_DIR, Path.cwd())
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel in ('work-settings', 'side-settings'):
                    if value == 'back':
                        close_panel()
                        continue
                    if value == '__info__':
                        continue  # read-only fork watch rows
                    if value == '__discard_failed__':
                        # Confirmation first; Back is the default row.
                        from .work_settings_menu import discard_failed_rows
                        settings_parent = panel
                        panel_rows, panel_values = discard_failed_rows(load_config())
                        panel = 'side-discard-confirm'
                        panel_idx = panel_values.index('back')
                        continue
                    from .work_settings_menu import choices, description, menu_pin
                    shown_config = load_config()
                    messages = [description(shown_config, value)]
                    settings_key = value
                    settings_parent = panel
                    settings_pin = menu_pin(shown_config)
                    panel_rows, panel_values = choices(shown_config, value)
                    panel = 'work-setting-choice'
                    # A value refused by a concurrent change is the default:
                    # the cursor starts on it, or on Edit for a typed value.
                    retry = settings_retry.get(value)
                    panel_idx = (panel_values.index(retry) if retry in panel_values
                                 else panel_values.index('__edit__') if retry is not None and '__edit__' in panel_values
                                 else 0)
                elif panel == 'side-discard-confirm':
                    if value in ('__confirm_discard__', '__confirm_corrupt__'):
                        from .work_settings_menu import run_discard_failed
                        identity = None
                        if value == '__confirm_corrupt__':
                            identity = prompt_menu_value('Exact corrupt Side session identity (required)', '',
                                restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                            if not identity:
                                open_panel(settings_parent)
                                continue
                        text, _ = run_discard_failed(load_config(),
                            category='corrupt_state' if identity else None, session_id=identity)
                        settings_feedback = [text]
                    open_panel(settings_parent)
                    continue
                elif panel == 'work-setting-choice':
                    from .work_settings_menu import apply_choice
                    if value == 'back':
                        open_panel(settings_parent)
                        continue
                    entered = value
                    if value == '__edit__':
                        entered = prompt_menu_value(settings_key, settings_retry.get(settings_key, ''),
                                                    restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                    # Pinned to what the choice panel showed: a change made
                    # elsewhere meanwhile is refused and the panel reloads.
                    feedback, retry = apply_choice(load_config, save_config, settings_key, entered, settings_pin)
                    if retry is None:
                        settings_retry.pop(settings_key, None)
                    else:
                        settings_retry[settings_key] = str(retry)
                    open_panel(settings_parent)
                    settings_feedback = feedback
                elif panel == "unattended-restart":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    if value.startswith("restart:"):
                        from ciel_runtime_support import runtime_session_restart_menu

                        restore_line_mode()
                        try:
                            messages = runtime_session_restart_menu.apply(
                                runtime_session_restart_menu.menu_service(), value,
                                lambda label, default: prompt_menu_value(
                                    label, default, restore_tty=restore_line_mode, raw_tty=restore_raw_mode),
                            )
                        finally:
                            restore_raw_mode()
                    else:
                        from ciel_runtime_support import unattended_restart_menu

                        messages = unattended_restart_menu.apply(_workspace_state_dir(), Path.cwd(), value)
                    panel_rows, panel_values = _restart_panel_rows()
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "provider-fallback":
                    if value == "back":
                        close_panel()
                        continue
                    if value == "__info__":
                        continue
                    from ciel_runtime_support import provider_failover_menu

                    restore_line_mode()
                    try:
                        messages = provider_failover_menu.apply(
                            load_config(),
                            value,
                            lambda label, default: prompt_menu_value(
                                label,
                                default,
                                restore_tty=restore_line_mode,
                                raw_tty=restore_raw_mode,
                            ),
                        )
                    finally:
                        restore_raw_mode()
                    panel_rows, panel_values = provider_failover_menu.panel_rows(load_config())
                    panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                elif panel == "options":
                    if value == "back":
                        close_panel()
                    elif value == "context_setup":
                        open_panel("context")
                    elif value == "preset":
                        open_panel("preset")
                    elif value == "timeout_profile":
                        open_panel("timeout")
                    elif provider == "cielairouter" and value in ("gateway_selection", "gateway_status"):
                        if value == "gateway_selection":
                            from ciel_runtime_support.cielairouter_gateway_overlay import selection_enabled
                            messages = set_llm_option_config(provider, value, "off" if selection_enabled(pcfg) else "auto")
                        else:
                            messages = set_llm_option_config(provider, value, "status")
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                    elif value == "gateway_data_path":
                        # Only providers whose policy shows the row reach here; the setter rejects others.
                        from ciel_runtime_support.launch_data_path import DIRECT, ROUTER, configured_data_path
                        try:
                            messages = set_llm_option_config(
                                provider, value, ROUTER if configured_data_path(pcfg) == DIRECT else DIRECT
                            )
                        except SystemExit as exc:
                            messages = [str(exc)]
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                    elif value in LLM_OPTION_TOGGLE_KEYS:
                        # Boolean toggles flip on Enter — no input prompt.
                        current = llm_option_current_bool(provider, pcfg, value)
                        try:
                            messages = set_llm_option_config(provider, value, "false" if current else "true")
                        except Exception as exc:
                            messages = [f"Option update failed: {type(exc).__name__}: {exc}"]
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        old_idx = panel_idx
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                        panel_idx = max(0, min(old_idx, len(panel_rows) - 1))
                        panel_last_idx["options"] = panel_idx
                    else:
                        default = llm_option_prompt_default(provider, pcfg, value)
                        entered = prompt_menu_value(f"{value} for {provider} (default/unset clears)", default, restore_tty=restore_line_mode, raw_tty=restore_raw_mode)
                        try:
                            messages = set_llm_option_config(provider, value, entered)
                        except (Exception, SystemExit) as exc:
                            messages = [f"Option update failed: {type(exc).__name__}: {exc}"]
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        old_idx = panel_idx
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                        panel_idx = max(0, min(old_idx, len(panel_rows) - 1))
                        panel_last_idx["options"] = panel_idx
                elif panel == "context":
                    if value == "back":
                        open_panel("options")
                    elif value == "__info__":
                        continue
                    else:
                        try:
                            messages = apply_context_setup_config(provider, value)
                        except Exception as exc:
                            messages = [f"Context setup failed: {type(exc).__name__}: {exc}"]
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel = "options"
                        panel_idx = panel_last_idx.get("options", 0)
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                        panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                        panel_last_idx["options"] = panel_idx
                elif panel == "preset":
                    if value == "back":
                        open_panel("options")
                    elif value == "__info__":
                        continue
                    else:
                        try:
                            messages = apply_llm_preset_config(provider, value)
                        except Exception as exc:
                            messages = [f"Preset failed: {type(exc).__name__}: {exc}"]
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel = "options"
                        panel_idx = panel_last_idx.get("options", 0)
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                        panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                        panel_last_idx["options"] = panel_idx
                elif panel == "timeout":
                    if value == "back":
                        open_panel("options")
                    elif value == "__info__":
                        continue
                    else:
                        try:
                            cfg = load_config()
                            provider, pcfg = get_current_provider(cfg)
                            messages = apply_timeout_profile_to_provider(pcfg, value, cfg.get("language", "en"))
                            save_config(cfg)
                            clear_model_cache()
                        except Exception as exc:
                            messages = [f"Timeout preset failed: {type(exc).__name__}: {exc}"]
                        refresh_checks()
                        cfg = load_config()
                        provider, pcfg = get_current_provider(cfg)
                        panel = "options"
                        panel_idx = panel_last_idx.get("options", 0)
                        panel_rows, panel_values = llm_option_panel_rows(provider, pcfg, cfg.get("language", "en"))
                        panel_idx = max(0, min(panel_idx, len(panel_rows) - 1))
                        panel_last_idx["options"] = panel_idx
                continue

            if key in ("up", "k"):
                cfg = load_config()
                provider, pcfg = get_current_provider(cfg)
                main_idx = (main_idx - 1) % len(main_menu_rows(cfg, provider, pcfg, cfg.get("language", "en")))
            elif key in ("down", "j"):
                cfg = load_config()
                provider, pcfg = get_current_provider(cfg)
                main_idx = (main_idx + 1) % len(main_menu_rows(cfg, provider, pcfg, cfg.get("language", "en")))
            elif key in ("esc", "q"):
                return PRELAUNCH_CANCEL
            elif key == "enter":
                actions = list(MAIN_MENU_ACTIONS)
                action = actions[main_idx]
                if action == "quit":
                    return PRELAUNCH_CANCEL
                open_panel(action)
    finally:
        if old_settings is not None:
            try:
                import termios
                termios.tcsetattr(fd, termios.TCSANOW, old_settings)
            except Exception:
                pass
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


__all__ = [
    "PrelaunchConfig",
    "PrelaunchConstants",
    "PrelaunchLaunchPolicy",
    "PrelaunchMutations",
    "PrelaunchOptions",
    "PrelaunchPanelRows",
    "PrelaunchSecrets",
    "PrelaunchServices",
    "PrelaunchTerminal",
    "guarded_zai_oauth_action",
    "run_prelaunch_menu",
]
