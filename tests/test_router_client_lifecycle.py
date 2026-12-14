import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

from ciel_runtime_support.router_client_lifecycle import (
    ManagedRouterLifetime,
    ManagedRouterLifetimePorts,
    RoutedLaunchDiagnosticPorts,
    RoutedLaunchDiagnostics,
    RouterClientRegistry,
    RouterClientRegistryPorts,
    RouterClientSupervisor,
    RouterClientSupervisorPorts,
    RouterLifetimeRunner,
    RouterLifetimeRunnerPorts,
)


class RouterClientLifecycleTests(unittest.TestCase):
    def test_registry_never_terminates_a_client_when_no_clients_are_requested(self):
        terminated = []
        registry = RouterClientRegistry(
            Path("unused"),
            4141,
            RouterClientRegistryPorts(
                pid_is_running=lambda _pid: True,
                log=lambda *_args: None,
                terminate_tree=lambda *args, **kwargs: terminated.append((args, kwargs)),
            ),
        )

        self.assertFalse(registry.terminate_active("normal_launch", [], quiet=True))
        self.assertEqual([], terminated)

    def test_registry_terminates_wrapper_root_and_releases_lease(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lease = root / "22.json"
            lease.write_text('{"pid": 22}', encoding="utf-8")
            terminated = []
            registry = RouterClientRegistry(
                root,
                4141,
                RouterClientRegistryPorts(
                    pid_is_running=lambda _pid: True,
                    log=lambda *_args: None,
                    current_pids=lambda: frozenset({1}),
                    wrapper_parent_pids=lambda _pid: [11],
                    terminate_tree=lambda pid, label, quiet: terminated.append(
                        (pid, label, quiet)
                    )
                    or True,
                ),
            )

            self.assertTrue(
                registry.terminate_active("test", [22], quiet=True)
            )
            self.assertEqual(
                [(11, "previous ciel-runtime client", True)], terminated
            )
            self.assertFalse(lease.exists())

    def test_registry_records_active_client_and_removes_stale_lease(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = RouterClientRegistry(
                root,
                4141,
                RouterClientRegistryPorts(pid_is_running=lambda pid: pid == 7, log=lambda *_args: None),
            )
            active_path = registry.register(7)
            stale_path = registry.register(8)
            self.assertEqual([7], registry.active_pids())
            self.assertTrue(active_path.exists())
            self.assertFalse(stale_path.exists())
            registry.release(active_path)
            self.assertFalse(active_path.exists())

    def test_managed_router_reason_prioritizes_owner_death(self):
        lifetime = ManagedRouterLifetime(
            ManagedRouterLifetimePorts(
                active_client_pids=lambda: [],
                pid_is_running=lambda _pid: False,
                stop_router=lambda *_args, **_kwargs: True,
                log=lambda *_args: None,
            )
        )
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_MANAGED_ROUTER": "1"}):
            self.assertEqual("owner_dead_no_clients", lifetime.stop_reason(0, 22, 90))

    def test_managed_router_keeps_active_clients(self):
        lifetime = ManagedRouterLifetime(
            ManagedRouterLifetimePorts(
                active_client_pids=lambda: [7],
                pid_is_running=lambda _pid: False,
                stop_router=lambda *_args, **_kwargs: True,
                log=lambda *_args: None,
            )
        )
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_MANAGED_ROUTER": "1"}):
            self.assertIsNone(lifetime.stop_reason(0, 22, 1))
        self.assertFalse(lifetime.stop_if_idle("test"))

    def test_runner_releases_lease_and_requests_idle_stop(self):
        calls = []
        stop_event = None

        def start_supervisor(event):
            nonlocal stop_event
            stop_event = event
            return threading.Thread()

        runner = RouterLifetimeRunner(
            RouterLifetimeRunnerPorts(
                register_client=lambda: Path("7.json"),
                release_client=lambda path: calls.append(("release", path)),
                start_supervisor=start_supervisor,
                stop_if_idle=lambda reason, quiet=True: calls.append((reason, quiet)) or True,
                log=lambda *_args: None,
            )
        )
        self.assertEqual(3, runner.run(lambda: 3, True))
        self.assertTrue(stop_event.is_set())
        self.assertEqual([("release", Path("7.json")), ("claude_exit", True)], calls)

    def test_exit_cancels_inflight_probe_before_releasing_client(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        calls = []
        stop_events = []

        def health():
            entered.set()
            self.assertTrue(release.wait(3))
            return None

        supervisor = RouterClientSupervisor("fixture", RouterClientSupervisorPorts(
            router_health=health, listener_reachable=lambda: False,
            health_matches_current=lambda _h: False, health_config_matches_current=lambda _h: False,
            health_summary=str, start_router=lambda **_kw: calls.append("spawn") or True, log=lambda *_: None))

        def start(event):
            stop_events.append(event)
            thread = threading.Thread(target=lambda: supervisor.ensure_running(event))
            thread.start()
            return thread

        def native():
            self.assertTrue(entered.wait(3))
            return 0

        runner = RouterLifetimeRunner(RouterLifetimeRunnerPorts(
            register_client=lambda: Path("fixture.json"), release_client=lambda _p: calls.append("release"),
            start_supervisor=start, stop_if_idle=lambda *_a, **_kw: calls.append("stop") or True,
            log=lambda *_: None))
        def launch():
            try:
                runner.run(native, True)
            finally:
                finished.set()
        thread = threading.Thread(target=launch)
        thread.start()
        try:
            self.assertTrue(entered.wait(3))
            self.assertTrue(stop_events[0].wait(3))
            self.assertFalse(finished.is_set())
            self.assertEqual(calls, [])
        finally:
            release.set()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(calls, ["release", "stop"])

    def test_exit_waits_for_an_already_started_restart_before_final_stop(self):
        spawned, release = threading.Event(), threading.Event()
        calls = []
        def start(event):
            def restart():
                calls.append("restart-begin")
                spawned.set()
                release.wait(3)
                calls.append("restart-end")
            thread = threading.Thread(target=restart)
            thread.start()
            return thread
        def native():
            self.assertTrue(spawned.wait(3))
            release.set()
            return 3
        runner = RouterLifetimeRunner(RouterLifetimeRunnerPorts(
            register_client=lambda: Path("fixture.json"), release_client=lambda _p: calls.append("release"),
            start_supervisor=start, stop_if_idle=lambda *_a, **_kw: calls.append("stop") or True,
            log=lambda *_: None))
        self.assertEqual(runner.run(native, True), 3)
        self.assertEqual(calls, ["restart-begin", "restart-end", "release", "stop"])

    def _supervisor(self, *, health, alive, calls, logs):
        return RouterClientSupervisor("fixture", RouterClientSupervisorPorts(
            router_health=health, listener_reachable=lambda: False,
            health_matches_current=lambda _h: False, health_config_matches_current=lambda _h: False,
            health_summary=str, start_router=lambda **_kw: calls.append("spawn") or True,
            log=lambda level, text: logs.append(text), process_alive=alive))

    def test_exited_router_process_restarts_without_the_confirmation_window(self):
        # G:\ciel-Walkie 2026-11-15 07:20:20: python314.dll access violation;
        # the restart came 84 s later and Claude Code had already marked the
        # router MCP failed (five reconnects, 1 s doubling, ~31 s).
        import time
        calls, logs, probes = [], [], []
        supervisor = self._supervisor(health=lambda: probes.append(1), alive=lambda: False, calls=calls, logs=logs)
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_ROUTER_DOWN_CONFIRM_SECONDS": "60"}):
            self.assertTrue(supervisor.ensure_running(threading.Event()))
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(["spawn"], calls)
        self.assertEqual(1, len(probes))
        self.assertTrue(any("reason=router_process_exited" in line for line in logs))

    def test_failed_supervisor_check_keeps_the_watch_thread_and_restarts_later(self):
        # One raised check (MemoryError while Celly's host was out of commit,
        # 2026-12-14 11:46Z) used to end the only supervisor thread, so the
        # router was never restarted again.
        calls, logs, probes = [], [], []

        def health():
            probes.append(1)
            if len(probes) == 1:
                raise MemoryError()
            return None

        supervisor = self._supervisor(health=health, alive=lambda: False, calls=calls, logs=logs)
        stop = threading.Event()
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_ROUTER_SUPERVISOR_SECONDS": "0.5"}):
            thread = supervisor.start(stop)
            try:
                deadline = threading.Event()
                for _ in range(60):
                    if calls:
                        break
                    deadline.wait(0.1)
                self.assertTrue(thread.is_alive())
            finally:
                stop.set()
                thread.join(2)
        self.assertEqual("spawn", calls[0])
        self.assertTrue(any("router_lifetime_supervisor_check_failed error=MemoryError" in line for line in logs))
        self.assertTrue(any("reason=router_process_exited" in line for line in logs))

    def test_down_confirmation_is_wall_clock_time_not_a_probe_count(self):
        # A refused loopback connect takes ~2 s on Windows; 30 counted probes
        # turned the 15 s window into ~78 s.
        import time
        calls, logs = [], []
        def slow_refused():
            time.sleep(0.4)
            return None
        supervisor = self._supervisor(health=slow_refused, alive=lambda: True, calls=calls, logs=logs)
        started = time.monotonic()
        with mock.patch.dict(os.environ, {"CIEL_RUNTIME_ROUTER_DOWN_CONFIRM_SECONDS": "3"}):
            self.assertTrue(supervisor.ensure_running(threading.Event()))
        elapsed = time.monotonic() - started
        # Counted probes: ceil(3 / 0.5) = 6 probes x 0.9 s = 5.4 s plus the first probe.
        self.assertLess(elapsed, 4.9)
        self.assertGreaterEqual(elapsed, 3.0)
        self.assertEqual(["spawn"], calls)
        self.assertTrue(any("reason=router_down_active_client" in line for line in logs))

    def test_unknown_process_state_keeps_the_confirmation_window(self):
        calls, logs = [], []
        answers = iter([None, {"ok": True}])
        supervisor = RouterClientSupervisor("fixture", RouterClientSupervisorPorts(
            router_health=lambda: next(answers), listener_reachable=lambda: False,
            health_matches_current=lambda h: h is not None, health_config_matches_current=lambda _h: True,
            health_summary=str, start_router=lambda **_kw: calls.append("spawn") or True,
            log=lambda level, text: logs.append(text), process_alive=lambda: None))
        self.assertTrue(supervisor.ensure_running(threading.Event()))
        self.assertEqual([], calls)
        self.assertTrue(any("transient_health_miss" in line for line in logs))

    def test_release_failure_still_requests_idle_stop(self):
        stopped = []
        runner = RouterLifetimeRunner(RouterLifetimeRunnerPorts(
            register_client=lambda: Path("fixture.json"),
            release_client=mock.Mock(side_effect=OSError("fixture")),
            start_supervisor=lambda _e: threading.Thread(),
            stop_if_idle=lambda *_a, **_kw: stopped.append(True), log=lambda *_: None))
        with self.assertRaises(OSError):
            runner.run(lambda: 0, True)
        self.assertEqual(stopped, [True])

    def test_diagnostics_filter_reads_only_relevant_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = Path(directory) / "router.log"
            log_path.write_text("noise\n[WARN] retry\nupstream_failed\n", encoding="utf-8")
            diagnostics = RoutedLaunchDiagnostics(
                "http://router",
                log_path,
                RoutedLaunchDiagnosticPorts(
                    router_health=lambda: None,
                    health_summary=lambda _health: "down",
                    provider_summary=lambda _provider, _config: "upstream=test",
                    log=lambda *_args: None,
                ),
            )
            self.assertEqual(["[WARN] retry", "upstream_failed"], diagnostics.recent_lines())
            self.assertTrue(diagnostics.should_print(1, []))
            self.assertFalse(diagnostics.should_print(0, ["router_spawned"]))


if __name__ == "__main__":
    unittest.main()
