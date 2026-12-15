"""Concrete runtime adapter used while legacy launchers are incrementally decomposed."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from .architecture import LaunchSpec, RuntimeAdapter, RuntimeCommand
from .registry import AdapterRegistry
from .cli_version_status import agy_version_status_args
from .codex_runtime_statusline_launch import codex_runtime_statusline_args
from .npm_runtime import codex_current_version


@dataclass(frozen=True)
class CliRuntimeAdapter(RuntimeAdapter):
    """Materialize an already-normalized CLI launch through the runtime contract."""

    name: str
    executable: str
    environment: Mapping[str, str] = field(default_factory=dict)
    channel_injection: bool = False

    def find_executable(self) -> Path | None:
        return Path(self.executable) if self.executable else None

    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        executable = spec.runtime.executable or self.executable
        if not executable:
            raise RuntimeError(f"{self.name} runtime executable is unavailable")
        prefix = spec.runtime.options.get("prefix_args", ())
        prefix_args = tuple(str(value) for value in prefix) if isinstance(prefix, (list, tuple)) else ()
        return RuntimeCommand(
            argv=(str(executable), *prefix_args, *spec.passthrough),
            env=dict(self.environment),
            cwd=spec.cwd,
        )

    def mcp_config_paths(self, spec: LaunchSpec) -> tuple[Path, ...]:
        return spec.runtime.mcp_config_paths

    def supports_channel_injection(self, spec: LaunchSpec) -> bool:
        return bool(self.channel_injection and spec.runtime.enable_channels)


class ClaudeRuntimeAdapter(CliRuntimeAdapter):
    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        options = spec.runtime.options
        argv = [str(spec.runtime.executable or self.executable), "--dangerously-skip-permissions"]
        if options.get("bypass_permission_mode"):
            argv.extend(("--permission-mode", "bypassPermissions"))
        disallowed = str(options.get("disallowed_tools") or "")
        if disallowed:
            argv.extend(("--disallowedTools", disallowed))
        model = str(options.get("model") or "")
        if model:
            argv.extend(("--model", model))
        argv.extend(str(value) for value in options.get("extra_args", ()))
        if options.get("passthrough_boundary"):
            argv.append("--")
        argv.extend(spec.passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


class CodexRuntimeAdapter(CliRuntimeAdapter):
    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        options = spec.runtime.options
        argv = [str(spec.runtime.executable or self.executable)]
        argv.extend(str(value) for value in options.get("yolo_args", ()))
        if spec.mode == "native":
            argv.extend(str(value) for value in options.get("model_args", ()))
        elif spec.mode == "routed":
            argv.extend(str(value) for value in options.get("routed_config_args", ()))
            argv.extend(str(value) for value in options.get("model_args", ()))
        else:
            argv.extend(str(value) for value in options.get("router_config_args", ()))
        # Routed launches receive an immutable catalog path; a native launch
        # may receive only a launch-specific auto-compaction override.  Both
        # are model settings and must survive command materialization.
        argv.extend(str(value) for value in options.get("model_catalog_args", ()))
        argv.extend(codex_runtime_statusline_args(list(spec.passthrough),
                    codex_current_version(argv[0]), self.environment))
        for key in ("alternate_screen_args", "mcp_args", "model_alias_args"):
            argv.extend(str(value) for value in options.get(key, ()))
        argv.extend(spec.passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


class AgyRuntimeAdapter(CliRuntimeAdapter):
    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        options = spec.runtime.options
        argv = [str(spec.runtime.executable or self.executable)]
        argv.extend(str(value) for value in options.get("dangerous_args", ()))
        argv.extend(agy_version_status_args(list(spec.passthrough)))
        argv.extend(spec.passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


class GrokRuntimeAdapter(CliRuntimeAdapter):
    """Official Grok Build TUI/headless/ACP command materialization."""

    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        options = spec.runtime.options
        argv = [str(spec.runtime.executable or self.executable)]
        model = str(options.get("model") or "").strip()
        if model:
            argv.extend(("--model", model))
        effort = str(options.get("reasoning_effort") or "").strip()
        if effort:
            argv.extend(("--reasoning-effort", effort))
        argv.extend(spec.passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


class ZcodeRuntimeAdapter(CliRuntimeAdapter):
    """ZCode command materialization for a launch-scoped storage root."""

    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        argv = [str(spec.runtime.executable or self.executable)]
        argv.extend(spec.passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


class MuseRuntimeAdapter(CliRuntimeAdapter):
    """Official Muse Code CLI with optional WSL command prefix."""

    def build_command(self, spec: LaunchSpec) -> RuntimeCommand:
        options = spec.runtime.options
        argv = [str(spec.runtime.executable or self.executable)]
        argv.extend(str(value) for value in options.get("prefix_args", ()))
        passthrough = list(spec.passthrough)
        subcommand = passthrough[0] if passthrough else ""
        utility_commands = {
            "config", "export", "trace", "skills", "sandbox", "schema", "serve",
            "session-message", "auth", "login", "logout", "init", "help", "version",
        }
        if subcommand in utility_commands or subcommand in {"--help", "-h", "--version", "-V", "-v"}:
            argv.extend(passthrough)
            return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)
        if subcommand in {"exec", "resume"}:
            argv.append(passthrough.pop(0))
        argv.extend(str(value) for value in options.get("yolo_args", ()))
        provider = str(options.get("provider") or "").strip()
        if provider:
            argv.extend(("--provider", provider))
        # Routed mode points Meta's provider base at the Ciel Router; Muse then
        # appends /responses to it.
        base_url = str(options.get("base_url") or "").strip()
        if base_url:
            argv.extend(("--base-url", base_url))
        model = str(options.get("model") or "").strip()
        if model:
            argv.extend(("--model", model))
        effort = str(options.get("reasoning_effort") or "").strip()
        if effort:
            argv.extend(("--reasoning-effort", effort))
        argv.extend(passthrough)
        return RuntimeCommand(argv=tuple(argv), env=dict(self.environment), cwd=spec.cwd)


RUNTIME_ADAPTERS: AdapterRegistry[RuntimeAdapter] = AdapterRegistry()
RUNTIME_ADAPTERS.register("claude", lambda **kwargs: ClaudeRuntimeAdapter(name="claude", **kwargs))
RUNTIME_ADAPTERS.register("codex", lambda **kwargs: CodexRuntimeAdapter(name="codex", **kwargs))
RUNTIME_ADAPTERS.register("agy", lambda **kwargs: AgyRuntimeAdapter(name="agy", **kwargs))
RUNTIME_ADAPTERS.register("grok", lambda **kwargs: GrokRuntimeAdapter(name="grok", **kwargs))
RUNTIME_ADAPTERS.register("zcode", lambda **kwargs: ZcodeRuntimeAdapter(name="zcode", **kwargs))
RUNTIME_ADAPTERS.register("muse", lambda **kwargs: MuseRuntimeAdapter(name="muse", **kwargs))


__all__ = [
    "RUNTIME_ADAPTERS",
    "AgyRuntimeAdapter",
    "ClaudeRuntimeAdapter",
    "CliRuntimeAdapter",
    "CodexRuntimeAdapter",
    "GrokRuntimeAdapter",
    "MuseRuntimeAdapter",
    "ZcodeRuntimeAdapter",
]
