"""Router HTTP server startup and shutdown application service."""

from __future__ import annotations

import socket
import socketserver
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# http.server's TCPServer defaults to request_queue_size = 5. On Windows
# Winsock, calling socket.listen(256) AFTER TCPServer.__init__ already ran
# server_activate() -> socket.listen(5) returns 0 while keeping the kernel
# backlog at 5, so bursts of 6+ concurrent MCP calls fail with ECONNREFUSED
# (Andy/Celly 2026-11-21). Set request_queue_size BEFORE server_activate().
ROUTER_REQUEST_QUEUE_SIZE = 256


def _server_factory_with_backlog(factory: Callable[..., Any], backlog: int = ROUTER_REQUEST_QUEUE_SIZE) -> Callable[..., Any]:
    if isinstance(factory, type) and issubclass(factory, socketserver.TCPServer):
        class RouterTCPServer(factory):
            request_queue_size = max(int(factory.request_queue_size), backlog)

            def server_bind(self):
                # Windows SO_REUSEADDR can bind over another listener.
                if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                    self.allow_reuse_address = False
                    self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                super().server_bind()

        return RouterTCPServer
    return factory


@dataclass(frozen=True, slots=True)
class RouterServerConfig:
    config_dir: Path
    pid_path: Path
    port: int
    client_base: str
    log_level_path: Path
    log_level_names: dict[Any, Any]
    handler: Any


@dataclass(frozen=True, slots=True)
class RouterServerStatePorts:
    load_config: Callable[[], dict[str, Any]]
    reset_api_key_cooldowns: Callable[[], None]
    bind_host: Callable[[dict[str, Any]], str]
    current_log_level: Callable[[], Any]
    current_pid: Callable[[], int]
    env_value: Callable[[str], str | None]
    administrative_external_access_enabled: Callable[[dict[str, Any]], bool]
    remote_bridge_enabled: Callable[[dict[str, Any]], bool]
    ensure_administrative_token: Callable[[], str]
    ensure_bridge_token: Callable[[], str]


@dataclass(frozen=True, slots=True)
class RouterServerEffects:
    chmod: Callable[[Path, int], None]
    stderr: Any
    server_factory: Callable[..., Any]
    start_watchdog: Callable[[Any], None]
    configure_web_endpoints: Callable[[str], list[str]]
    configure_server_transport: Callable[[Any, dict[str, Any]], Any] = lambda server, _config: server
    start_services: Callable[[], None] = lambda: None
    stop_services: Callable[[], None] = lambda: None
    # Starts the process's fatal-fault record beside the pid file and returns
    # the previous run's fault in one line (fault_log.enable); off by default.
    enable_fault_log: Callable[[Path], str] = lambda _path: ""
    # Writes every thread's stack to that record while the router stops
    # answering (router_stall_watch); returns its stop. Off by default.
    start_stall_watch: Callable[[], Callable[[], None]] = lambda: (lambda: None)


@dataclass(frozen=True, slots=True)
class RouterServerRuntime:
    config: RouterServerConfig
    state: RouterServerStatePorts
    effects: RouterServerEffects

    def run(self) -> None:
        self.config.config_dir.mkdir(parents=True, exist_ok=True)
        runtime_config = self.state.load_config()
        self.state.reset_api_key_cooldowns()
        bind_host = self.state.bind_host(runtime_config)
        if self.state.administrative_external_access_enabled(runtime_config):
            self.state.ensure_administrative_token()
        if self.state.remote_bridge_enabled(runtime_config):
            self.state.ensure_bridge_token()
        level = self.state.current_log_level()
        source = self._log_level_source()
        self.effects.stderr.write(
            f"ciel-runtime router starting on {bind_host}:{self.config.port} "
            f"(client base {self.config.client_base}, log level "
            f"{self.config.log_level_names.get(level, level)}, source={source})\n"
        )
        self.effects.stderr.flush()
        # Python stacks of every thread on a fatal fault (router crashes of
        # 2026-11-15 died in CPython with no Python-level trace).
        from .fault_log import FILE_NAME
        earlier = self.effects.enable_fault_log(self.config.pid_path.with_name(FILE_NAME))
        if earlier:
            self.effects.stderr.write(f"router_previous_fault {earlier}\n")
            self.effects.stderr.flush()
        factory = _server_factory_with_backlog(self.effects.server_factory, ROUTER_REQUEST_QUEUE_SIZE)
        server = factory((bind_host, self.config.port), self.config.handler)
        # Fallback only for custom non-TCPServer factories whose socket was not
        # activated with request_queue_size >= ROUTER_REQUEST_QUEUE_SIZE.
        if int(getattr(server, "request_queue_size", 0)) < ROUTER_REQUEST_QUEUE_SIZE:
            try:
                server.socket.listen(ROUTER_REQUEST_QUEUE_SIZE)
            except (AttributeError, OSError):
                pass
        server = self.effects.configure_server_transport(server, runtime_config)
        for line in self.effects.configure_web_endpoints(bind_host):
            self.effects.stderr.write(f"{line}\n")
        self.effects.stderr.flush()
        self.effects.start_watchdog(server)
        pid = str(self.state.current_pid())
        self.config.pid_path.write_text(pid)
        self.effects.chmod(self.config.pid_path, 0o600)
        stop_stall_watch = self.effects.start_stall_watch()
        try:
            self.effects.start_services()
            server.serve_forever()
        finally:
            stop_stall_watch()
            self.effects.stop_services()
            try:
                self.config.pid_path.unlink()
            except FileNotFoundError:
                pass

    def _log_level_source(self) -> str:
        if self.config.log_level_path.exists():
            return "file"
        if self.state.env_value("CIEL_RUNTIME_LOG_LEVEL"):
            return "env"
        return "default"


__all__ = [
    "RouterServerConfig",
    "RouterServerEffects",
    "RouterServerRuntime",
    "RouterServerStatePorts",
]
