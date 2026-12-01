"""Preserve the built-in provider ID without reusing native OpenAI credentials."""
from __future__ import annotations

import ipaddress
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from .codex_config import codex_launch_profiles, toml_string

LOCAL_ROUTER_KEY = "ciel-runtime-router-local-key"


def is_loopback_http(base: str) -> bool:
    url = urlsplit(base)
    if url.scheme != "http" or url.username is not None:
        return False
    if url.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(url.hostname or "").is_loopback
    except ValueError:
        return False


def config_args(router_base: str, sqlite_home: Path) -> list[str]:
    return [
        "-c", 'model_provider="openai"',
        "-c", f"openai_base_url={toml_string(router_base.rstrip('/') + '/v1')}",
        "-c", 'forced_login_method="api"',
        "-c", 'cli_auth_credentials_store="file"',
        "-c", f"sqlite_home={toml_string(str(sqlite_home))}",
    ]


def child_environment(home: Path, env: dict[str, str], passthrough: list[str]) -> dict[str, str]:
    """Use only a disposable router login. The SQLite index locates the original rollout."""
    source = Path(env.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    for name in ["config.toml", *(f"{p}.config.toml" for p in codex_launch_profiles(passthrough)
                                  if re.fullmatch(r"[A-Za-z0-9_-]+", p))]:
        try:
            data = (source / name).read_bytes()
        except FileNotFoundError:
            continue
        (home / name).write_bytes(data)
    with (home / "auth.json").open("x", encoding="utf-8") as auth:
        json.dump({"auth_mode": "apikey", "OPENAI_API_KEY": LOCAL_ROUTER_KEY}, auth)
    launch_env = dict(env)
    for name in ("CODEX_ACCESS_TOKEN", "CODEX_API_KEY", "OPENAI_API_KEY", "OPENAI_ORGANIZATION", "OPENAI_PROJECT"):
        launch_env.pop(name, None)
    launch_env["CODEX_HOME"] = str(home)
    return launch_env
