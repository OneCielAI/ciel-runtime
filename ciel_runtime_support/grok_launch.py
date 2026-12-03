"""Native Grok Build launch without modifying user configuration."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any


def launch(passthrough, *, find_executable, load_config, get_current_provider, provider_primary_api_key,
           has_passthrough_option, materialize_runtime_command, record_launch_state_for_cwd,
           current_launch_cwd_key, spawn):
    argv = list(passthrough or [])
    executable = find_executable("grok")
    if not executable:
        print(
            "Grok Build CLI is not installed. Install it with: "
            "irm https://x.ai/cli/install.ps1 | iex",
            flush=True,
        )
        return 127
    cfg = load_config()
    provider, pcfg = get_current_provider(cfg)
    env = os.environ.copy()
    options: dict[str, Any] = {}
    model = ""
    if provider == "xai":
        model = str(pcfg.get("current_model") or "").strip()
        key = str(provider_primary_api_key(provider, pcfg) or "").strip()
        if key:
            env["XAI_API_KEY"] = key
        if model and not has_passthrough_option(argv, "-m", "--model"):
            options["model"] = model
        effort = str(pcfg.get("effort_level") or "").strip()
        if effort and not has_passthrough_option(argv, "--reasoning-effort", "--effort"):
            options["reasoning_effort"] = effort
    command, child_env = materialize_runtime_command(
        "grok",
        str(executable),
        env,
        provider,
        pcfg,
        mode="native",
        protocol="openai_responses",
        cwd=Path.cwd(),
        passthrough=argv,
        options=options,
    )
    non_session_commands = {
        "--version", "-v", "version", "models", "inspect", "completions",
        "login", "logout", "setup", "update", "export", "import", "sessions",
        "mcp", "memory", "plugin", "trace", "worktree", "wrap",
    }
    if not argv or argv[0] not in non_session_commands:
        record_launch_state_for_cwd(
            current_launch_cwd_key(), provider, "grok-native", model
        )
    return spawn(command, env=child_env)
