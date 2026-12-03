"""Command-line application dispatcher with explicit dependencies."""

from __future__ import annotations

import argparse
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ciel_runtime_support.session_resume_last import RESUME_LAST_FLAG, enable_resume_last, resume_last_passthrough


@dataclass(frozen=True)
class CliCore:
    VERSION: Any
    cli_usage: Any
    find_executable: Any
    get_current_provider: Any
    load_config: Any
    pop_headless_env_file_args: Any
    portable_provider_menu: Any
    run_external_menu: Any
    run_quiet_upgrade_and_exit: Any


@dataclass(frozen=True)
class CliRuntime:
    agy_passthrough_has_command: Any
    codex_passthrough_has_command: Any
    last_launch_runtime: Any
    launch_agy: Any
    launch_claude: Any
    launch_codex: Any
    launch_codex_app_server: Any
    native_agy_enabled: Any
    native_codex_enabled: Any
    launch_grok: Any = lambda *_args, **_kwargs: 127
    launch_zcode: Any = lambda *_args, **_kwargs: 127
    launch_muse: Any = lambda *_args, **_kwargs: 127
    launch_codex_desktop: Any = lambda *_args, **_kwargs: 127
    launch_codex_remote: Any = lambda *_args, **_kwargs: 127


@dataclass(frozen=True)
class CliProviderCommands:
    cmd_advisor_model: Any
    cmd_api_key: Any
    cmd_base_url: Any
    cmd_language: Any
    cmd_log_level: Any
    cmd_model: Any
    cmd_models: Any
    cmd_provider: Any
    cmd_provider_options: Any
    cmd_set_api_key: Any


@dataclass(frozen=True)
class CliSpecialCommands:
    cmd_ollama_catalog: Any
    cmd_ollama_native: Any
    cmd_ollama_options: Any
    cmd_web_fetch: Any
    cmd_web_search: Any


@dataclass(frozen=True)
class CliOperations:
    cmd_status: Any
    cmd_stop: Any
    cmd_test: Any
    cmd_remote_bridge: Any = lambda _args: 0
    cmd_restart_session: Any = lambda _args: None
    cmd_restart_router: Any = lambda _args: 1
    cmd_migrate_work_ledger: Any = lambda _args: 1


@dataclass(frozen=True)
class CliConfiguration:
    apply_auto_llm_options_config: Any
    apply_headless_env_config: Any
    set_advisor_model_config: Any
    set_log_level_config: Any
    cmd_set_api_keys: Any


@dataclass(frozen=True)
class CliServices:
    core: CliCore
    runtime: CliRuntime
    provider_commands: CliProviderCommands
    special_commands: CliSpecialCommands
    operations: CliOperations
    configuration: CliConfiguration


def dispatch_cli(argv: list[str], services: CliServices) -> int:
    VERSION = services.core.VERSION
    agy_passthrough_has_command = services.runtime.agy_passthrough_has_command
    apply_auto_llm_options_config = services.configuration.apply_auto_llm_options_config
    apply_headless_env_config = services.configuration.apply_headless_env_config
    cli_usage = services.core.cli_usage
    cmd_advisor_model = services.provider_commands.cmd_advisor_model
    cmd_api_key = services.provider_commands.cmd_api_key
    cmd_base_url = services.provider_commands.cmd_base_url
    cmd_language = services.provider_commands.cmd_language
    cmd_log_level = services.provider_commands.cmd_log_level
    cmd_model = services.provider_commands.cmd_model
    cmd_models = services.provider_commands.cmd_models
    cmd_ollama_catalog = services.special_commands.cmd_ollama_catalog
    cmd_ollama_native = services.special_commands.cmd_ollama_native
    cmd_ollama_options = services.special_commands.cmd_ollama_options
    cmd_provider = services.provider_commands.cmd_provider
    cmd_provider_options = services.provider_commands.cmd_provider_options
    cmd_set_api_key = services.provider_commands.cmd_set_api_key
    cmd_set_api_keys = services.configuration.cmd_set_api_keys
    cmd_status = services.operations.cmd_status
    cmd_stop = services.operations.cmd_stop
    cmd_test = services.operations.cmd_test
    cmd_remote_bridge = services.operations.cmd_remote_bridge
    cmd_restart_session = services.operations.cmd_restart_session
    cmd_web_fetch = services.special_commands.cmd_web_fetch
    cmd_web_search = services.special_commands.cmd_web_search
    codex_passthrough_has_command = services.runtime.codex_passthrough_has_command
    find_executable = services.core.find_executable
    get_current_provider = services.core.get_current_provider
    last_launch_runtime = services.runtime.last_launch_runtime
    launch_agy = services.runtime.launch_agy
    launch_claude = services.runtime.launch_claude
    launch_codex = services.runtime.launch_codex
    launch_codex_app_server = services.runtime.launch_codex_app_server
    launch_grok = services.runtime.launch_grok
    launch_zcode = services.runtime.launch_zcode
    launch_muse = services.runtime.launch_muse
    launch_codex_desktop = services.runtime.launch_codex_desktop
    launch_codex_remote = services.runtime.launch_codex_remote
    load_config = services.core.load_config
    native_agy_enabled = services.runtime.native_agy_enabled
    native_codex_enabled = services.runtime.native_codex_enabled
    pop_headless_env_file_args = services.core.pop_headless_env_file_args
    portable_provider_menu = services.core.portable_provider_menu
    run_external_menu = services.core.run_external_menu
    run_quiet_upgrade_and_exit = services.core.run_quiet_upgrade_and_exit
    set_advisor_model_config = services.configuration.set_advisor_model_config
    set_log_level_config = services.configuration.set_log_level_config
    if argv and argv[0] in ("help", "--help", "-h"):
        print(cli_usage())
        return 0
    argv = pop_headless_env_file_args(argv)
    if any(arg in ("--ca-upgrade-and-exit", "--ca-quiet-upgrade", "--ca-upgrade-exit") for arg in argv):
        return run_quiet_upgrade_and_exit()
    if argv:
        head, rest = argv[0], argv[1:]
        if head == "tokens":
            from ciel_runtime_support.oauth_token_cli import run_tokens_command
            from ciel_runtime_support.runtime_paths import WORKSPACE_STATE_DIR

            return run_tokens_command(rest, WORKSPACE_STATE_DIR)
        if head == "backup":
            from ciel_runtime_support.runtime_paths import CLI_ASSET_HOME, CONFIG_DIR, HOME
            from ciel_runtime_support.session_backup_cli import BackupContext, run_backup_command

            return run_backup_command(rest, BackupContext(CONFIG_DIR, HOME, CLI_ASSET_HOME, os.environ, {"ciel_runtime": str(VERSION)}))
        if head in ("agy", "launch-agy", "antigravity"):
            return launch_agy(rest)
        if head in ("codex", "launch-codex"):
            return launch_codex(rest)
        if head in ("grok", "grok-build", "launch-grok"):
            return launch_grok(rest)
        if head in ("zcode", "launch-zcode"):
            return launch_zcode(rest)
        if head in ("muse", "muse-code", "launch-muse"):
            return launch_muse(rest)
        if head in ("codex-desktop", "codex-desktop-app", "launch-codex-desktop"):
            return launch_codex_desktop(rest)
        if head in ("codex-remote", "launch-codex-remote"):
            return launch_codex_remote(rest)
        if head in ("version", "--version", "-v"):
            print(f"ciel-runtime {VERSION}")
            return 0
        if head in ("language", "lang"):
            cmd_language(argparse.Namespace(value=rest[0] if rest else None))
            return 0
        if head == "provider":
            if not rest:
                rc = run_external_menu("ciel-runtime-provider")
                return portable_provider_menu() if rc is None else rc
            if rest[0] in ("list", "ls"):
                cmd_provider(argparse.Namespace(name=None))
                return 0
            cmd_provider(argparse.Namespace(name=rest[0]))
            return 0
        if head == "model":
            if not rest:
                raise SystemExit("Missing model id")
            cmd_model(argparse.Namespace(value=rest))
            return 0
        if head in ("advisor-model", "advisormodel", "advisor"):
            cmd_advisor_model(argparse.Namespace(value=rest))
            return 0
        if head == "base-url":
            if len(rest) < 2:
                raise SystemExit("Usage: ciel-runtime base-url PROVIDER URL")
            cmd_base_url(argparse.Namespace(provider=rest[0], url=rest[1]))
            return 0
        if head == "models":
            cmd_models(argparse.Namespace(provider=rest[0] if rest else None))
            return 0
        if head in ("api-key", "apikey"):
            if not rest:
                raise SystemExit("Missing provider")
            cmd_api_key(argparse.Namespace(provider=rest[0], action=rest[1] if len(rest) > 1 else None))
            return 0
        if head in ("set-api-key", "set-apikey"):
            if len(rest) < 2:
                raise SystemExit("Usage: ciel-runtime set-api-key PROVIDER KEY")
            cmd_set_api_key(argparse.Namespace(provider=rest[0], key=rest[1]))
            return 0
        if head in ("set-api-keys", "set-apikeys"):
            if len(rest) < 2:
                raise SystemExit("Usage: ciel-runtime set-api-keys PROVIDER KEY1,KEY2")
            cmd_set_api_keys(argparse.Namespace(provider=rest[0], keys=rest[1:]))
            return 0
        if head in ("web-search", "websearch"):
            cmd_web_search(argparse.Namespace(value=rest[0] if rest else None))
            return 0
        if head in ("web-fetch", "webfetch"):
            cmd_web_fetch(argparse.Namespace(value=rest[0] if rest else None))
            return 0
        if head in ("log-level", "loglevel", "logging"):
            cmd_log_level(argparse.Namespace(value=rest[0] if rest else None))
            return 0
        if head in ("ollama-native", "ollama-compat"):
            cmd_ollama_native(argparse.Namespace(value=rest[0] if rest else None))
            return 0
        if head in ("ollama-options", "ollama-option", "ollama-opts"):
            cmd_ollama_options(argparse.Namespace(values=rest))
            return 0
        if head in ("provider-options", "provider-option", "provider-opts", "vllm-options", "nim-options"):
            cmd_provider_options(argparse.Namespace(values=rest))
            return 0
        if head in ("ollama-catalog", "ollama-catalog-refresh"):
            no_contexts = "--no-contexts" in rest
            timeout = 10.0
            for item in rest:
                if item.startswith("--timeout="):
                    try:
                        timeout = float(item.split("=", 1)[1])
                    except ValueError:
                        raise SystemExit("Usage: ciel-runtime ollama-catalog [--no-contexts] [--timeout=SECONDS]")
            cmd_ollama_catalog(argparse.Namespace(no_contexts=no_contexts, timeout=timeout))
            return 0
        if head in ("test", "compat", "compatibility"):
            timeout = 60.0
            mode = "auto"
            if rest and rest[0] in ("auto", "quick", "smoke", "full"):
                mode = rest[0]
                rest = rest[1:]
            if rest:
                try:
                    timeout = float(rest[0])
                except ValueError:
                    raise SystemExit("Usage: ciel-runtime test [timeout_seconds] [auto|quick|smoke|full]")
                if len(rest) > 1:
                    mode = rest[1]
            if mode not in ("auto", "quick", "smoke", "full"):
                raise SystemExit("Usage: ciel-runtime test [timeout_seconds] [auto|quick|smoke|full]")
            cmd_test(argparse.Namespace(timeout=timeout, mode=mode))
            return 0
        if head == "status":
            cmd_status(argparse.Namespace())
            return 0
        if head in ("bridge", "remote-bridge"):
            action = "status"
            host = None
            index = 0
            if rest and not rest[0].startswith("--"):
                action = rest[0]
                index = 1
            while index < len(rest):
                item = rest[index]
                if item.startswith("--host="):
                    host = item.split("=", 1)[1]
                    index += 1
                    continue
                if item == "--host" and index + 1 < len(rest):
                    host = rest[index + 1]
                    index += 2
                    continue
                raise SystemExit(
                    "Usage: ciel-runtime bridge [status|enable|disable|token|serve] [--host HOST]"
                )
            return int(
                cmd_remote_bridge(argparse.Namespace(action=action, host=host)) or 0
            )
        if head == "restart-router":
            parser = argparse.ArgumentParser(prog="ciel-runtimectl restart-router")
            parser.add_argument("--reason", required=True)
            return int(services.operations.cmd_restart_router(parser.parse_args(rest)))
        if head == "migrate-work-ledger":
            parser = argparse.ArgumentParser(prog="ciel-runtimectl migrate-work-ledger")
            return int(services.operations.cmd_migrate_work_ledger(parser.parse_args(rest)))
        if head == "stop":
            cmd_stop(argparse.Namespace())
            ncp = find_executable("ncp")
            if ncp:
                subprocess.run([ncp, "kill"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 0
        if head in ("restart-session", "restart"):
            reason = ""
            runtime = ""
            workspace = ""
            pid = 0
            resume = True
            index = 0
            while index < len(rest):
                item = rest[index]
                if item == "--reason" and index + 1 < len(rest):
                    reason = rest[index + 1]
                    index += 2
                    continue
                if item.startswith("--reason="):
                    reason = item.split("=", 1)[1]
                    index += 1
                    continue
                if item == "--runtime" and index + 1 < len(rest):
                    runtime = rest[index + 1]
                    index += 2
                    continue
                if item.startswith("--runtime="):
                    runtime = item.split("=", 1)[1]
                    index += 1
                    continue
                if item == "--workspace" and index + 1 < len(rest):
                    workspace = rest[index + 1]
                    index += 2
                    continue
                if item.startswith("--workspace="):
                    workspace = item.split("=", 1)[1]
                    index += 1
                    continue
                if item == "--pid" and index + 1 < len(rest):
                    try:
                        pid = int(rest[index + 1])
                    except ValueError:
                        raise SystemExit("Usage: ciel-runtime restart-session [--pid N] [--workspace PATH] [--runtime NAME] [--reason TEXT] [--no-resume]")
                    index += 2
                    continue
                if item.startswith("--pid="):
                    try:
                        pid = int(item.split("=", 1)[1])
                    except ValueError:
                        raise SystemExit("Usage: ciel-runtime restart-session [--pid N] [--workspace PATH] [--runtime NAME] [--reason TEXT] [--no-resume]")
                    index += 1
                    continue
                if item == "--no-resume":
                    resume = False
                    index += 1
                    continue
                raise SystemExit("Usage: ciel-runtime restart-session [--pid N] [--workspace PATH] [--runtime NAME] [--reason TEXT] [--no-resume]")
            cmd_restart_session(
                argparse.Namespace(
                    reason=reason,
                    runtime=runtime,
                    workspace=workspace,
                    pid=pid,
                    no_resume=not resume,
                )
            )
            return 0
        if argv[0] == "resume":
            runtime = last_launch_runtime()
            if runtime == "codex":
                return launch_codex(argv)
            if runtime == "agy":
                return launch_agy(argv)
            if runtime == "muse":
                return launch_muse(argv)
        if codex_passthrough_has_command(argv):
            cfg = load_config()
            provider, _ = get_current_provider(cfg)
            if native_codex_enabled(provider):
                return launch_codex(argv)
        if argv[0] == "resume":
            cfg = load_config()
            provider, _ = get_current_provider(cfg)
            if native_agy_enabled(provider):
                return launch_agy(argv)
        if agy_passthrough_has_command(argv):
            cfg = load_config()
            provider, _ = get_current_provider(cfg)
            if native_agy_enabled(provider):
                return launch_agy(argv)

    passthrough: list[str] = []
    configure_only = False
    auto_llm_options = False
    auto_llm_model: str | None = None
    runtime = "claude"
    resume_last = False
    skip_menu, web_search_override, update_check_override, self_update_check_override, force_menu = apply_headless_env_config()
    update_check = True
    if update_check_override is not None:
        update_check = update_check_override
    self_update_check = True
    if self_update_check_override is not None:
        self_update_check = self_update_check_override
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--ca-menu", "--ca-interactive", "--show_config", "--show-config"):
            # --continue/--resume normally skip the settings menu; --show_config
            # shows it anyway. Ciel consumes it; the runtime CLI never sees it.
            force_menu = True
            i += 1
        elif arg == "--ca-runtime" or arg.startswith("--ca-runtime="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing runtime for --ca-runtime")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            runtime = str(value or "").strip().lower()
            if runtime in ("codex-app", "codex-appserver"):
                runtime = "codex-app-server"
            if runtime in ("muse-code", "musecode"):
                runtime = "muse"
            if runtime == "codex-desktop-app":
                runtime = "codex-desktop"
            if runtime not in ("claude", "codex", "codex-app-server", "codex-desktop", "codex-remote", "agy", "grok", "zcode", "muse", "last"):
                raise SystemExit("--ca-runtime must be claude, codex, codex-app-server, codex-desktop, codex-remote, agy, grok, zcode, muse, or last")
        elif arg in ("--ca-no-launch", "--ca-configure-only", "--ca-setup-only"):
            configure_only = True
            skip_menu = True
            i += 1
        elif arg == "--ca-language" or arg.startswith("--ca-language="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing language for --ca-language")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_language(argparse.Namespace(value=value))
            skip_menu = True
        elif arg == "--ca-provider" or arg.startswith("--ca-provider="):
            provider_value = arg.split("=", 1)[1] if "=" in arg else None
            if provider_value:
                cmd_provider(argparse.Namespace(name=provider_value))
                skip_menu = True
                i += 1
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                cmd_provider(argparse.Namespace(name=argv[i + 1]))
                skip_menu = True
                i += 2
            else:
                rc = run_external_menu("ciel-runtime-provider")
                if rc is None:
                    rc = portable_provider_menu()
                if rc != 0:
                    return rc
                skip_menu = True
                i += 1
        elif arg == "--ca-base-url" or arg.startswith("--ca-base-url="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing URL for --ca-base-url")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            provider, _ = get_current_provider(load_config())
            cmd_base_url(argparse.Namespace(provider=provider, url=value))
            skip_menu = True
        elif arg == "--ca-model" or arg.startswith("--ca-model="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing model id for --ca-model")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_model(argparse.Namespace(value=[value]))
            skip_menu = True
        elif arg == "--ca-advisor-model" or arg.startswith("--ca-advisor-model="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing model id for --ca-advisor-model")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            for line in set_advisor_model_config(value):
                print(line)
            skip_menu = True
        elif arg in ("--ca-auto-llm-options", "--ca-auto-llm", "--ca-recommended-llm") or arg.startswith(
            ("--ca-auto-llm-options=", "--ca-auto-llm=", "--ca-recommended-llm=")
        ):
            auto_llm_options = True
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None and i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            if value:
                auto_llm_model = value
            skip_menu = True
        elif arg == "--ca-models":
            cmd_models(argparse.Namespace(provider=None))
            return 0
        elif arg == "--ca-api-key" or arg.startswith("--ca-api-key="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing key for --ca-api-key")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            provider, _ = get_current_provider(load_config())
            cmd_set_api_key(argparse.Namespace(provider=provider, key=value))
            skip_menu = True
        elif arg == "--ca-api-key-env" or arg.startswith("--ca-api-key-env="):
            env_name = arg.split("=", 1)[1] if "=" in arg else None
            if env_name is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing env var name for --ca-api-key-env")
                env_name = argv[i + 1]
                i += 2
            else:
                i += 1
            value = os.environ.get(env_name, "")
            if not value:
                raise SystemExit(f"Environment variable {env_name} is empty or not set")
            provider, _ = get_current_provider(load_config())
            cmd_set_api_key(argparse.Namespace(provider=provider, key=value))
            skip_menu = True
        elif arg == "--ca-api-keys" or arg.startswith("--ca-api-keys="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing key list for --ca-api-keys")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            provider, _ = get_current_provider(load_config())
            cmd_set_api_keys(argparse.Namespace(provider=provider, keys=[value]))
            skip_menu = True
        elif arg == "--ca-api-keys-env" or arg.startswith("--ca-api-keys-env="):
            env_name = arg.split("=", 1)[1] if "=" in arg else None
            if env_name is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing env var name for --ca-api-keys-env")
                env_name = argv[i + 1]
                i += 2
            else:
                i += 1
            value = os.environ.get(env_name, "")
            if not value:
                raise SystemExit(f"Environment variable {env_name} is empty or not set")
            provider, _ = get_current_provider(load_config())
            cmd_set_api_keys(argparse.Namespace(provider=provider, keys=[value]))
            skip_menu = True
        elif arg == "--ca-set-api-key":
            if i + 2 >= len(argv):
                raise SystemExit("Usage: --ca-set-api-key PROVIDER KEY")
            cmd_set_api_key(argparse.Namespace(provider=argv[i + 1], key=argv[i + 2]))
            skip_menu = True
            i += 3
        elif arg == "--ca-set-api-key-env":
            if i + 2 >= len(argv):
                raise SystemExit("Usage: --ca-set-api-key-env PROVIDER ENVVAR")
            value = os.environ.get(argv[i + 2], "")
            if not value:
                raise SystemExit(f"Environment variable {argv[i + 2]} is empty or not set")
            cmd_set_api_key(argparse.Namespace(provider=argv[i + 1], key=value))
            skip_menu = True
            i += 3
        elif arg == "--ca-set-api-keys":
            if i + 2 >= len(argv):
                raise SystemExit("Usage: --ca-set-api-keys PROVIDER KEY1,KEY2")
            cmd_set_api_keys(argparse.Namespace(provider=argv[i + 1], keys=[argv[i + 2]]))
            skip_menu = True
            i += 3
        elif arg == "--ca-set-api-keys-env":
            if i + 2 >= len(argv):
                raise SystemExit("Usage: --ca-set-api-keys-env PROVIDER ENVVAR")
            value = os.environ.get(argv[i + 2], "")
            if not value:
                raise SystemExit(f"Environment variable {argv[i + 2]} is empty or not set")
            cmd_set_api_keys(argparse.Namespace(provider=argv[i + 1], keys=[value]))
            skip_menu = True
            i += 3
        elif arg in ("--ca-provider-option", "--ca-provider-options") or arg.startswith(
            ("--ca-provider-option=", "--ca-provider-options=")
        ):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing KEY=VALUE for --ca-provider-option")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[value]))
            skip_menu = True
        elif arg == "--ca-set-provider-option":
            if i + 2 >= len(argv):
                raise SystemExit("Usage: --ca-set-provider-option PROVIDER KEY=VALUE")
            cmd_provider_options(argparse.Namespace(values=[argv[i + 1], argv[i + 2]]))
            skip_menu = True
            i += 3
        elif arg == "--ca-ollama-num-ctx" or arg.startswith("--ca-ollama-num-ctx="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-ollama-num-ctx")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_ollama_options(argparse.Namespace(values=[f"num_ctx={value}"]))
            skip_menu = True
        elif arg == "--ca-ollama-ctx-range" or arg.startswith("--ca-ollama-ctx-range="):
            if "=" in arg:
                raw = arg.split("=", 1)[1]
                sep = ":" if ":" in raw else "-"
                parts = [p.strip() for p in raw.split(sep, 1)]
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    raise SystemExit("Usage: --ca-ollama-ctx-range MIN MAX")
                min_value, max_value = parts
                i += 1
            else:
                if i + 2 >= len(argv):
                    raise SystemExit("Usage: --ca-ollama-ctx-range MIN MAX")
                min_value, max_value = argv[i + 1], argv[i + 2]
                i += 3
            cmd_ollama_options(
                argparse.Namespace(values=[f"min={min_value}", f"max={max_value}", "num_ctx=auto"])
            )
            skip_menu = True
        elif arg == "--ca-ollama-option" or arg.startswith("--ca-ollama-option="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing KEY=VALUE for --ca-ollama-option")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_ollama_options(argparse.Namespace(values=[value]))
            skip_menu = True
        elif arg == "--ca-max-output-tokens" or arg.startswith("--ca-max-output-tokens="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-max-output-tokens")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"max_output_tokens={value}"]))
            skip_menu = True
        elif arg == "--ca-context-window" or arg.startswith("--ca-context-window="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-context-window")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"context_window={value}"]))
            skip_menu = True
        elif arg == "--ca-request-timeout-ms" or arg.startswith("--ca-request-timeout-ms="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-request-timeout-ms")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"request_timeout_ms={value}"]))
            skip_menu = True
        elif arg == "--ca-stream-idle-timeout-ms" or arg.startswith("--ca-stream-idle-timeout-ms="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-stream-idle-timeout-ms")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"stream_idle_timeout_ms={value}"]))
            skip_menu = True
        elif arg == "--ca-rate-limit-rpm" or arg.startswith("--ca-rate-limit-rpm="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing value for --ca-rate-limit-rpm")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"rate_limit_rpm={value}"]))
            skip_menu = True
        elif arg == "--ca-rate-limit-status" or arg.startswith("--ca-rate-limit-status="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing on/off for --ca-rate-limit-status")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"rate_limit_status={value}"]))
            skip_menu = True
        elif arg == "--ca-stream" or arg.startswith("--ca-stream="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing on/off for --ca-stream")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"stream_enabled={value}"]))
            skip_menu = True
        elif arg == "--ca-stream-word-chunking" or arg.startswith("--ca-stream-word-chunking="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing on/off for --ca-stream-word-chunking")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            cmd_provider_options(argparse.Namespace(values=[f"stream_word_chunking={value}"]))
            skip_menu = True
        elif arg == "--ca-log-level" or arg.startswith("--ca-log-level="):
            value = arg.split("=", 1)[1] if "=" in arg else None
            if value is None:
                if i + 1 >= len(argv):
                    raise SystemExit("Missing level for --ca-log-level")
                value = argv[i + 1]
                i += 2
            else:
                i += 1
            for line in set_log_level_config(value):
                print(line)
            skip_menu = True
        elif arg == "--ca-web-search":
            web_search_override = True
            skip_menu = True
            i += 1
        elif arg == "--ca-no-web-search":
            web_search_override = False
            skip_menu = True
            i += 1
        elif arg == "--ca-web-fetch":
            cmd_web_fetch(argparse.Namespace(value="on"))
            skip_menu = True
            i += 1
        elif arg == "--ca-no-web-fetch":
            cmd_web_fetch(argparse.Namespace(value="off"))
            skip_menu = True
            i += 1
        elif arg == "--ca-no-update-check":
            update_check = False
            skip_menu = True
            i += 1
        elif arg == "--ca-no-self-update-check":
            self_update_check = False
            skip_menu = True
            i += 1
        elif arg == RESUME_LAST_FLAG:
            # Unattended start (reboot script): last runtime and settings of
            # this folder, no menu or update prompts, last conversation.
            resume_last = True
            runtime = "last"
            update_check = False
            self_update_check = False
            skip_menu = True
            enable_resume_last()
            i += 1
        elif arg == "--ca-status":
            cmd_status(argparse.Namespace())
            return 0
        elif arg == "--ca-stop":
            cmd_stop(argparse.Namespace())
            return 0
        elif arg == "--":
            passthrough.extend(argv[i + 1 :])
            break
        else:
            passthrough.append(arg)
            i += 1
    if auto_llm_options:
        for line in apply_auto_llm_options_config(auto_llm_model):
            print(line)
    if configure_only:
        return 0
    if runtime == "last":
        remembered_runtime = str(last_launch_runtime() or "").strip().lower()
        runtime = remembered_runtime if remembered_runtime in {"claude", "codex", "codex-desktop", "codex-remote", "agy", "grok", "zcode", "muse"} else "claude"
    if resume_last:
        passthrough = resume_last_passthrough(passthrough, runtime, cwd=Path.cwd(), environ=os.environ, home=Path.home())
    if runtime == "agy":
        return launch_agy(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "codex":
        return launch_codex(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "codex-app-server":
        return launch_codex_app_server(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "codex-desktop":
        return launch_codex_desktop(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "codex-remote":
        return launch_codex_remote(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "grok":
        return launch_grok(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "zcode":
        return launch_zcode(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    if runtime == "muse":
        return launch_muse(
            passthrough,
            skip_menu=skip_menu,
            force_menu=force_menu,
            update_check=update_check,
            self_update_check=self_update_check,
        )
    return launch_claude(
        passthrough,
        skip_menu=skip_menu,
        force_menu=force_menu,
        web_search_override=web_search_override,
        update_check=update_check,
        self_update_check=self_update_check,
    )


__all__ = [
    "CliConfiguration",
    "CliCore",
    "CliOperations",
    "CliProviderCommands",
    "CliRuntime",
    "CliServices",
    "CliSpecialCommands",
    "dispatch_cli",
]
