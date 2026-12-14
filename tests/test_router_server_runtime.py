import io
from pathlib import Path
import tempfile
import unittest

from ciel_runtime_support.router_server_runtime import (
    RouterServerConfig,
    RouterServerEffects,
    RouterServerRuntime,
    RouterServerStatePorts,
)


class RouterServerRuntimeTests(unittest.TestCase):
    def test_run_starts_dependencies_and_always_cleans_pid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_path = root / "runtime" / "router.pid"
            stderr = io.StringIO()
            events = []

            class Server:
                def serve_forever(self):
                    events.append("serve")
                    raise RuntimeError("stop")

            runtime = RouterServerRuntime(
                RouterServerConfig(
                    config_dir=pid_path.parent,
                    pid_path=pid_path,
                    port=8787,
                    client_base="http://127.0.0.1:8787",
                    log_level_path=root / "missing-level",
                    log_level_names={20: "INFO"},
                    handler=object(),
                ),
                RouterServerStatePorts(
                    load_config=lambda: {"provider": "test"},
                    reset_api_key_cooldowns=lambda: events.append("reset"),
                    bind_host=lambda _config: "127.0.0.1",
                    current_log_level=lambda: 20,
                    current_pid=lambda: 123,
                    env_value=lambda name: "debug" if name == "CIEL_RUNTIME_LOG_LEVEL" else None,
                    administrative_external_access_enabled=lambda _config: True,
                    remote_bridge_enabled=lambda _config: True,
                    ensure_administrative_token=lambda: events.append("admin-token") or "admin-token",
                    ensure_bridge_token=lambda: events.append("bridge-token") or "bridge-token",
                ),
                RouterServerEffects(
                    chmod=lambda path, mode: events.append(("chmod", path, mode)),
                    stderr=stderr,
                    server_factory=lambda address, handler: Server(),
                    start_watchdog=lambda server: events.append(("watchdog", server)),
                    configure_web_endpoints=lambda host: events.append(("web", host)) or ["web: http://local/"],
                ),
            )

            with self.assertRaisesRegex(RuntimeError, "stop"):
                runtime.run()

            self.assertFalse(pid_path.exists())
            self.assertIn("source=env", stderr.getvalue())
            self.assertIn("admin-token", events)
            self.assertIn("bridge-token", events)
            self.assertIn("serve", events)

    def test_bind_failure_preserves_existing_pid_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pid_path = root / 'router.pid'
            pid_path.write_text('42')

            def occupied(_address, _handler):
                raise OSError('port occupied')

            runtime = RouterServerRuntime(
                RouterServerConfig(root, pid_path, 8787, 'base', root / 'level', {}, object()),
                RouterServerStatePorts(dict, lambda: None, lambda _: '127.0.0.1',
                    lambda: 20, lambda: 43, lambda _: None, lambda _: False,
                    lambda _: False, lambda: '', lambda: ''),
                RouterServerEffects(lambda *_: None, io.StringIO(), occupied, lambda _: None, lambda _: []),
            )
            with self.assertRaisesRegex(OSError, 'port occupied'):
                runtime.run()
            self.assertEqual(pid_path.read_text(), '42')

    def test_server_transport_is_configured_before_watchdog_and_services(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            events = []
            raw = object()
            class Wrapped:
                def serve_forever(self):
                    events.append("serve")
                    raise RuntimeError("stop")
            wrapped_server = Wrapped()
            runtime = RouterServerRuntime(
                RouterServerConfig(root, root / "router.pid", 8787, "base", root / "level", {}, object()),
                RouterServerStatePorts(lambda: {"tls": True}, lambda: None, lambda _cfg: "127.0.0.1",
                    lambda: 20, lambda: 1, lambda _name: None, lambda _cfg: False,
                    lambda _cfg: False, lambda: "", lambda: ""),
                RouterServerEffects(lambda _path, _mode: None, io.StringIO(),
                    lambda _address, _handler: raw,
                    lambda server: events.append(("watchdog", server)), lambda _host: [],
                    lambda server, config: events.append(("transport", server, config)) or wrapped_server,
                    lambda: events.append("services"), lambda: events.append("stopped")),
            )
            with self.assertRaisesRegex(RuntimeError, "stop"):
                runtime.run()
            self.assertIn(("transport", raw, {"tls": True}), events)
            self.assertIn(("watchdog", wrapped_server), events)
            self.assertLess(events.index(("transport", raw, {"tls": True})), events.index(("watchdog", wrapped_server)))

    def test_run_generates_only_tokens_for_enabled_external_modes(self):
        scenarios = (
            ({"remote_bridge": True}, ["bridge-token"]),
            ({"router_admin": True}, ["admin-token"]),
        )
        for config, expected in scenarios:
            with self.subTest(config=config), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                events = []

                class Server:
                    def serve_forever(self):
                        raise RuntimeError("stop")

                runtime = RouterServerRuntime(
                    RouterServerConfig(
                        root,
                        root / "router.pid",
                        8787,
                        "http://127.0.0.1:8787",
                        root / "missing-level",
                        {},
                        object(),
                    ),
                    RouterServerStatePorts(
                        load_config=lambda: config,
                        reset_api_key_cooldowns=lambda: None,
                        bind_host=lambda _config: "127.0.0.1",
                        current_log_level=lambda: 20,
                        current_pid=lambda: 123,
                        env_value=lambda _name: None,
                        administrative_external_access_enabled=lambda source: bool(
                            source.get("router_admin")
                        ),
                        remote_bridge_enabled=lambda source: bool(
                            source.get("remote_bridge")
                        ),
                        ensure_administrative_token=lambda: events.append("admin-token") or "",
                        ensure_bridge_token=lambda: events.append("bridge-token") or "",
                    ),
                    RouterServerEffects(
                        chmod=lambda _path, _mode: None,
                        stderr=io.StringIO(),
                        server_factory=lambda _address, _handler: Server(),
                        start_watchdog=lambda _server: None,
                        configure_web_endpoints=lambda _host: [],
                    ),
                )

                with self.assertRaisesRegex(RuntimeError, "stop"):
                    runtime.run()

                self.assertEqual(expected, events)

    def test_log_level_file_takes_precedence_over_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "level"
            path.write_text("INFO")
            runtime = RouterServerRuntime(
                RouterServerConfig(Path(directory), path, 1, "base", path, {}, None),
                RouterServerStatePorts(
                    lambda: {}, lambda: None, lambda _config: "host", lambda: 20,
                    lambda: 1, lambda _name: "debug", lambda _config: False,
                    lambda _config: False, lambda: "", lambda: "",
                ),
                RouterServerEffects(
                    lambda _path, _mode: None, io.StringIO(), lambda *_args: None,
                    lambda _server: None, lambda _host: [],
                ),
            )

            self.assertEqual("file", runtime._log_level_source())

    def test_run_configures_tcp_listen_backlog_before_activate(self):
        # On Windows Winsock, socket.listen(256) called AFTER server_activate()'s
        # default listen(5) returns 0 while keeping the kernel backlog at 5,
        # causing ECONNREFUSED on the 6th concurrent connection (Andy/Celly 2026-11-21).
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import socket

        accepted_count = 0
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            created = []

            class ProbingRuntimeServer(ThreadingHTTPServer):
                def serve_forever(self, poll_interval=0.5):
                    nonlocal accepted_count
                    created.append(self)
                    port = self.server_address[1]
                    clients = []
                    try:
                        for _ in range(24):
                            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                            sock.settimeout(0.5)
                            try:
                                sock.connect(("127.0.0.1", port))
                                clients.append(sock)
                                accepted_count += 1
                            except OSError:
                                sock.close()
                                break
                    finally:
                        for sock in clients:
                            sock.close()
                    raise RuntimeError("probe-done")

            runtime = RouterServerRuntime(
                RouterServerConfig(root, root / "router.pid", 0, "base", root / "level", {}, BaseHTTPRequestHandler),
                RouterServerStatePorts(
                    lambda: {}, lambda: None, lambda _cfg: "127.0.0.1",
                    lambda: 20, lambda: 1, lambda _name: None, lambda _cfg: False,
                    lambda _cfg: False, lambda: "", lambda: "",
                ),
                RouterServerEffects(
                    lambda _path, _mode: None, io.StringIO(), ProbingRuntimeServer,
                    lambda _server: None, lambda _host: [],
                ),
            )
            try:
                with self.assertRaisesRegex(RuntimeError, "probe-done"):
                    runtime.run()
            finally:
                for server in created:
                    server.server_close()

            self.assertGreaterEqual(accepted_count, 24)
            self.assertGreaterEqual(getattr(created[0], "request_queue_size", 0), 256)

    def test_request_error_is_logged_without_source_reads_or_stderr(self):
        import linecache
        import socketserver
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock
        from urllib.error import URLError
        from urllib.request import urlopen

        from ciel_runtime_support.router_server_runtime import _server_factory_with_backlog, logging_request_errors

        lines = []

        class Failing(BaseHTTPRequestHandler):
            def do_GET(self):
                raise ValueError("boom\nsecond line")

            def log_message(self, *_args):
                pass

        factory = _server_factory_with_backlog(
            logging_request_errors(ThreadingHTTPServer, lambda level, text: lines.append((level, text))))
        server = factory(("127.0.0.1", 0), Failing)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(linecache, "getline", side_effect=AssertionError("source read")), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
                with self.assertRaises((URLError, ConnectionError, OSError)):
                    urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=2).read()
                for _ in range(100):
                    if lines:
                        break
                    threading.Event().wait(0.02)
            self.assertEqual("", stderr.getvalue())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)
        self.assertEqual(1, len(lines))
        level, text = lines[0]
        self.assertEqual("ERROR", level)
        self.assertIn("router_request_error", text)
        self.assertIn("ValueError: boom second line", text)
        self.assertIn("in do_GET", text)
        self.assertTrue(issubclass(factory, socketserver.TCPServer))

    def test_server_without_error_log_keeps_default_handle_error(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock
        from ciel_runtime_support.router_server_runtime import _server_factory_with_backlog

        factory = _server_factory_with_backlog(ThreadingHTTPServer)
        server = factory(("127.0.0.1", 0), BaseHTTPRequestHandler)
        try:
            with mock.patch.object(ThreadingHTTPServer, "handle_error") as default:
                server.handle_error(object(), ("127.0.0.1", 1))
            default.assert_called_once()
        finally:
            server.server_close()

if __name__ == "__main__":
    unittest.main()
