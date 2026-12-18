"""Configuration persistence port with atomic JSON file storage."""

from __future__ import annotations

import copy
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .durable_file_lock import exclusive_file_lock


_SHARED_CREDENTIAL_NAMES = frozenset(
    {
        "access_token",
        "api_key",
        "api_keys",
        "authorization",
        "bearer_token",
        "client_secret",
        "cookie",
        "copilot_token",
        "copilot_token_expires_at",
        "github_access_token",
        "oauth_token_record",
        "password",
        "refresh_token",
        "speech_api_key",
        "tailscale_auth_key",
        "token",
        "webhook_secret",
        "x-api-key",
    }
)
_SHARED_CREDENTIAL_SUFFIXES = (
    "_access_token",
    "_api_key",
    "_api_keys",
    "_auth_key",
    "_bearer_token",
    "_client_secret",
    "_password",
    "_refresh_token",
    "_secret",
)


def is_shared_credential_field(name: Any) -> bool:
    normalized = str(name or "").strip().lower()
    return normalized in _SHARED_CREDENTIAL_NAMES or normalized.endswith(
        _SHARED_CREDENTIAL_SUFFIXES
    )


def without_shared_credentials(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: without_shared_credentials(item)
            for key, item in value.items()
            if not is_shared_credential_field(key)
        }
    if isinstance(value, list):
        return [without_shared_credentials(item) for item in value]
    return copy.deepcopy(value)


def shared_credentials(value: Any) -> Any:
    if not isinstance(value, dict):
        return {}
    extracted: dict[str, Any] = {}
    for key, item in value.items():
        if is_shared_credential_field(key):
            extracted[key] = copy.deepcopy(item)
        elif isinstance(item, dict):
            nested = shared_credentials(item)
            if nested:
                extracted[key] = nested
        elif isinstance(item, list):
            nested_items = [shared_credentials(entry) for entry in item]
            if any(nested_items):
                extracted[key] = nested_items
    return extracted


def overlay_config(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = overlay_config(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class ConfigReadError(RuntimeError):
    """An existing configuration cannot safely be read or replaced."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            f"Cannot read configuration at {path}. Original file was not replaced. "
            "Back up this file, then repair it to a valid UTF-8 JSON object or restore "
            "a known-good backup at the same path and retry. For access errors, "
            "restore this user's read/write access to that file."
        )


def _read_config_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, UnicodeError) as error:
        raise ConfigReadError(path) from error
    if not isinstance(data, dict):
        raise ConfigReadError(path)
    return data


class StaleCredentialWriteError(RuntimeError):
    """A credential changed after this repository loaded its edit baseline."""


def merge_changed_credentials(
    current: dict[str, Any],
    incoming: dict[str, Any],
    baseline: dict[str, Any] | None,
    *,
    path: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Apply only credentials changed from the caller's last loaded snapshot.

    Missing fields are never deletions. An unchanged credential in a stale full
    config is also not a write, so a rotation committed by another runtime is
    retained. Concurrent edits of the same credential fail rather than choosing
    one value by write order.
    """

    result = copy.deepcopy(current)
    keys = set(incoming)
    if isinstance(baseline, dict):
        keys.update(baseline)
    for key in keys:
        prior_present = isinstance(baseline, dict) and key in baseline
        prior = baseline.get(key) if prior_present else None
        existing_present = key in current
        existing = current.get(key)
        incoming_present = key in incoming
        if not incoming_present:
            # Only a caller that previously loaded this exact field may delete
            # it. This preserves credentials for partial/minimal saves while
            # keeping the existing API-key clear operation (which pops fields).
            if not prior_present:
                continue
            if existing_present and existing != prior:
                raise StaleCredentialWriteError(
                    "credential changed since load: " + ".".join((*path, str(key)))
                )
            result.pop(key, None)
            continue
        value = incoming[key]
        if isinstance(value, dict):
            nested = merge_changed_credentials(
                existing if isinstance(existing, dict) else {},
                value,
                prior if isinstance(prior, dict) else ({} if baseline is None else None),
                path=(*path, str(key)),
            )
            if nested:
                result[key] = nested
            else:
                result.pop(key, None)
            continue
        if baseline is not None and prior_present and value == prior:
            continue
        if (
            baseline is not None
            and prior_present
            and existing_present
            and existing != prior
            and value != existing
        ):
            raise StaleCredentialWriteError(
                "credential changed since load: " + ".".join((*path, str(key)))
            )
        result[key] = copy.deepcopy(value)
    return result


def build_default_config(provider_defaults: dict[str, Any]) -> dict[str, Any]:
    return {
        "current_provider": "nvidia-hosted",
        "last_launch_action": "",
        "language": "en",
        "migrations": {},
        "router_debug_external_access": False,
        "router_debug_external_access_confirmed": False,
        "router_debug_message_preview_chars": 0,
        "claude_feedback_drafts": False,
        "work_mode": True,
        "work_plan_approval_ask": False,
        "work_auto_continue": True,
        "remote_bridge": {
            "enabled": False,
            "host": "0.0.0.0",
        },
        "web_backend": {
            "enabled": False,
            "host": "127.0.0.1",
            "port": 0,
            "tailscale_https": False,
            "workspace": "",
        },
        "web_backends": {},
        "workspace_mcp": {"servers": {}},
        "external_event_receivers": {},
        "transcript_events": {
            "enabled": False,
            "url": "",
            "authorization": "",
            "timeout_seconds": 5,
            "poll_interval_ms": 1000,
            "max_batch_bytes": 1048576,
            "start_mode": "tail",
        },
        "tool_call_events": {
            "enabled": True,
            "poll_interval_ms": 500,
            "max_batch_bytes": 1048576,
            "start_mode": "tail",
            "include_arguments": True,
        },
        "remote_instructions": {
            "enabled": False,
            "claude_url": "",
            "codex_url": "",
            "agy_url": "",
            "kimi_url": "",
            "grok_url": "",
            "authorization": "",
            "timeout_seconds": 5,
            "max_bytes": 1048576,
        },
        "remote_memory": {
            "enabled": False,
            "manifest_url": "",
            "authorization": "",
            "directory": ".ciel/memory",
            "timeout_seconds": 5,
            "max_manifest_bytes": 1048576,
            "max_file_bytes": 4194304,
            "max_total_bytes": 33554432,
            "max_files": 256,
        },
        "remote_provision": {
            "enabled": False,
            "manifest_url": "",
            "authorization": "",
            "timeout_seconds": 30,
            "max_manifest_bytes": 1048576,
            "max_file_bytes": 67108864,
            "max_total_bytes": 268435456,
        },
        "speech": {
            "colab": {
                "enabled": True,
                "distribution": "Ubuntu-26.04",
                "auth": "adc",
                "profile": "default",
                "asr_session": "ciel-asr",
                "tts_session": "ciel-tts",
                "asr_model": "Qwen/Qwen3-ASR-0.6B",
                "asr_accelerator": "T4",
                "tts_accelerator": "T4",
                "tts_backend": "moss",
            },
            "asr": {
                "enabled": False,
                "base_url": "http://ciel-asr:8000",
                "endpoint": "/v1/audio/transcriptions",
                "model": "Qwen/Qwen3-ASR-0.6B",
                "language": "auto",
                "silence_ms": 900,
                "min_speech_ms": 300,
                "vad_threshold": 0.018,
                "api_key": "",
                "timeout_seconds": 300,
            },
            "tts": {
                "enabled": False,
                "base_url": "http://ciel-tts:8091",
                "endpoint": "/v1/audio/speech",
                "voices_endpoint": "/v1/audio/voices",
                "model": "OpenMOSS-Team/MOSS-TTS-Nano",
                "voice": "default",
                "language": "ko",
                "ref_audio": "",
                "ref_text": "",
                "response_format": "wav",
                "speed": 1.0,
                "auto_speak": False,
                "streaming": False,
                "sample_rate": 48000,
                "api_key": "",
                "timeout_seconds": 300,
            },
            "tailscale": {
                "enabled": True,
                "asr_hostname": "ciel-asr",
                "tts_hostname": "ciel-tts",
            },
        },
        "claude_code": {
            "compat_prompt_for_non_anthropic": True,
        },
        "claude_stream_recovery": {
            "enabled": True,
            "max_attempts": 1,
        },
        "cleanup": {"managed_services_on_launch": True},
        "web_search": {
            "auto_for_non_native": True,
            "provider": "duckduckgo",
            "package": "ddg-mcp-search",
            "fetch_enabled": True,
            "fetch_package": "mcp-server-fetch",
            "fetch_ignore_robots_txt": False,
            "fetch_user_agent": "",
        },
        "providers": provider_defaults,
    }


def deep_merge(defaults: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = json.loads(json.dumps(defaults))
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def normalize_loaded_config(
    config: dict[str, Any],
    normalize_model_id: Callable[[str, str], str],
) -> None:
    providers = config["providers"]
    cloud = providers.get("ollama-cloud", {})
    local_key = providers.get("ollama", {}).get("api_key", "")
    if not cloud.get("api_key") and local_key and local_key not in {"ollama", "dummy", "not-used"}:
        cloud["api_key"] = local_key
    for provider_name, provider_config in providers.items():
        if not isinstance(provider_config, dict):
            continue
        normalized = {}
        try:
            if provider_config.get("current_model"):
                normalized["current_model"] = normalize_model_id(
                    provider_name, str(provider_config["current_model"])
                )
            custom_models = provider_config.get("custom_models")
            if isinstance(custom_models, list):
                normalized["custom_models"] = [
                    normalize_model_id(provider_name, str(model_id))
                    for model_id in custom_models
                    if str(model_id).strip()
                ]
        except KeyError as error:
            # A newer build's adapter entry must not disable every unrelated
            # provider or overwrite the unknown entry during a settings save.
            if not str(error.args[0] if error.args else '').startswith('unknown adapter: '):
                raise
            continue
        provider_config.update(normalized)


class JsonConfigRepository:
    """Own configuration caching, persistence, migration, and normalization."""

    def __init__(
        self,
        *,
        path: Path,
        defaults: dict[str, Any],
        merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
        migrate: Callable[[dict[str, Any]], None],
        normalize: Callable[[dict[str, Any]], None],
        fallback_path: Path | None = None,
        bootstrap: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._path = path
        self._defaults = defaults
        self._merge = merge
        self._migrate = migrate
        self._normalize = normalize
        self._fallback_path = fallback_path
        self._bootstrap = bootstrap
        self._cache: dict[str, Any] | None = None
        self._cache_mtime = 0.0

    @property
    def path(self) -> Path:
        return self._path

    @property
    def defaults(self) -> dict[str, Any]:
        return copy.deepcopy(self._defaults)

    def read_persisted(self) -> dict[str, Any]:
        """Read and normalize the current file without consulting the cache."""

        data = _read_config_object(self._path)
        config = self._merge(self._defaults, data)
        self._migrate(config)
        self._normalize(config)
        return config

    def load(self) -> dict[str, Any]:
        try:
            mtime = self._path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if self._cache is not None and mtime == self._cache_mtime:
            return copy.deepcopy(self._cache)
        primary_exists = self._path.exists()
        source_path = self._path
        if not primary_exists and self._fallback_path is not None and self._fallback_path.exists():
            source_path = self._fallback_path
        data = _read_config_object(source_path)
        config = self._merge(self._defaults, data)
        self._migrate(config)
        self._normalize(config)
        if not primary_exists:
            if self._bootstrap is not None:
                self._bootstrap(config)
            try:
                self.save(config)
                return copy.deepcopy(config)
            except OSError:
                pass
        self._cache = config
        self._cache_mtime = mtime
        return copy.deepcopy(config)

    def save(self, config: dict[str, Any]) -> None:
        # Never replace an unreadable or malformed existing file with a caller's
        # defaults (including callers that did not load this repository first).
        _read_config_object(self._path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(f"{self._path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        temporary.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(self._path)
        self._cache = copy.deepcopy(config)
        try:
            self._cache_mtime = self._path.stat().st_mtime
        except OSError:
            self._cache_mtime = 0.0

    def invalidate(self) -> None:
        self._cache = None
        self._cache_mtime = 0.0


class ConfigRepositoryProvider:
    """Path-aware repository factory that owns the mutable cache instance."""

    def __init__(self) -> None:
        self._repository: JsonConfigRepository | None = None

    def get(
        self,
        *,
        path: Path,
        defaults: dict[str, Any],
        merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]],
        migrate: Callable[[dict[str, Any]], None],
        normalize: Callable[[dict[str, Any]], None],
        fallback_path: Path | None = None,
        bootstrap: Callable[[dict[str, Any]], None] | None = None,
    ) -> JsonConfigRepository:
        if self._repository is None or self._repository.path != path:
            self._repository = JsonConfigRepository(
                path=path,
                defaults=defaults,
                merge=merge,
                migrate=migrate,
                normalize=normalize,
                fallback_path=fallback_path,
                bootstrap=bootstrap,
            )
        return self._repository


WORKSPACE_CREDENTIALS_FILE = "config.credentials.json"


def _non_empty(value: Any) -> Any:
    """Credential tree without empty strings, lists or branches."""
    if isinstance(value, dict):
        kept = {key: _non_empty(item) for key, item in value.items()}
        return {key: item for key, item in kept.items() if item not in ("", None, [], {})}
    return copy.deepcopy(value)


class WorkspaceConfigRepository:
    """Workspace settings and credentials, both private to one workspace.

    User requirement 2026-12-18: every setting is independent per workspace,
    credentials included. Choosing SGLang and entering its API key in one
    workspace changed the key of every other workspace, because credentials
    lived only in the global ``config.json``. Credentials now live in this
    workspace's ``config.credentials.json`` (kept out of ``config.json``). The
    global file is read once, to seed a workspace that has no credentials file
    yet, and is never written from a workspace.
    """

    def __init__(
        self,
        *,
        workspace: JsonConfigRepository,
        shared: JsonConfigRepository,
        credentials_path: Path | None = None,
    ) -> None:
        self._workspace = workspace
        self._shared = shared
        self._credentials_path = credentials_path or workspace.path.with_name(WORKSPACE_CREDENTIALS_FILE)
        self._loaded_credentials: dict[str, Any] | None = None
        self._credentials_cache: tuple[tuple[int, int], dict[str, Any]] | None = None

    @property
    def path(self) -> Path:
        return self._workspace.path

    @property
    def credentials_path(self) -> Path:
        return self._credentials_path

    def _lock_target(self) -> Path:
        return self._credentials_path.with_name(self._credentials_path.name + ".lock")

    def _read_credentials(self) -> dict[str, Any] | None:
        """This workspace's stored credentials; None when it has none yet."""
        try:
            stat = self._credentials_path.stat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise ConfigReadError(self._credentials_path) from error
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = self._credentials_cache
        if cached is not None and cached[0] == stamp:
            return copy.deepcopy(cached[1])
        data = shared_credentials(_read_config_object(self._credentials_path))
        self._credentials_cache = (stamp, copy.deepcopy(data))
        return data

    def _write_credentials(self, credentials: dict[str, Any]) -> None:
        path = self._credentials_path
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        temporary.write_text(json.dumps(credentials, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(path)
        self._credentials_cache = None

    def _stored_credentials(self, workspace_config: dict[str, Any]) -> dict[str, Any]:
        """Read this workspace's credentials, seeding them once if absent.

        The seed is the global file's credentials (what this workspace used
        until now) overlaid with any credential persisted in this workspace's
        config.json, so no workspace loses a working key when it upgrades.
        """
        current = self._read_credentials()
        # Only non-empty values persisted in the file count; an empty
        # placeholder from merged defaults must never overwrite a stored key.
        from_config = (_non_empty(shared_credentials(_read_config_object(self._workspace.path)))
                       if shared_credentials(workspace_config) else {})
        if current is not None and not from_config:
            return current
        with exclusive_file_lock(self._lock_target()):
            current = self._read_credentials()
            if current is None:
                current = overlay_config(shared_credentials(self._shared.read_persisted()), from_config)
                self._write_credentials(current)
            elif from_config:
                # A credential written into config.json by hand or an older
                # build belongs to this workspace, not the global file.
                current = overlay_config(current, from_config)
                self._write_credentials(current)
        return current

    def load(self) -> dict[str, Any]:
        workspace_config = self._workspace.load()
        stored = self._stored_credentials(workspace_config)
        sanitized = without_shared_credentials(workspace_config)
        if workspace_config != sanitized:
            self._workspace.save(sanitized)
        # Built-in credential defaults (a local server's placeholder key)
        # still apply to a provider this workspace never stored a key for.
        credentials = overlay_config(shared_credentials(self._shared.defaults), stored)
        self._loaded_credentials = copy.deepcopy(credentials)
        return overlay_config(sanitized, credentials)

    def save(self, config: dict[str, Any]) -> None:
        incoming_credentials = shared_credentials(config)
        with exclusive_file_lock(self._lock_target()):
            # Bypass the cache inside the lock: another process of this
            # workspace may have rotated a key since this repository's load.
            self._credentials_cache = None
            current_credentials = self._read_credentials()
            if current_credentials is None:
                current_credentials = shared_credentials(self._shared.read_persisted())
                self._write_credentials(current_credentials)
            updated_credentials = merge_changed_credentials(
                current_credentials,
                incoming_credentials,
                self._loaded_credentials,
            )
            # Preserve every credential omitted by a partial config. Write the
            # file only when this caller actually changed credentials.
            if updated_credentials != current_credentials:
                self._write_credentials(updated_credentials)
        self._workspace.save(without_shared_credentials(config))
        self._loaded_credentials = copy.deepcopy(
            overlay_config(shared_credentials(self._shared.defaults), updated_credentials))

    def invalidate(self) -> None:
        self._workspace.invalidate()
        self._shared.invalidate()
        self._loaded_credentials = None
        self._credentials_cache = None


__all__ = [
    "ConfigReadError",
    "ConfigRepositoryProvider",
    "JsonConfigRepository",
    "StaleCredentialWriteError",
    "WORKSPACE_CREDENTIALS_FILE",
    "WorkspaceConfigRepository",
    "build_default_config",
    "deep_merge",
    "is_shared_credential_field",
    "merge_changed_credentials",
    "normalize_loaded_config",
    "overlay_config",
    "shared_credentials",
    "without_shared_credentials",
]
