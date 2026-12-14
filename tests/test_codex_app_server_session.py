from __future__ import annotations

import dataclasses
import os
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ciel_runtime_support.codex_app_server_session import (
    REMOTE_TOKEN_ENV,
    REMOTE_TUI_LAUNCH_MODE,
    CodexAppServerSessions,
    CodexBareAppServerSession,
    CodexRemoteTuiPorts,
    CodexRemoteTuiSession,
    RemoteTuiResume,
    remote_server_command,
    remote_tui_command,
    split_remote_tui_passthrough,
)
from ciel_runtime_support.codex_app_server_resume import ResumeModel, resume_model_from_command
from ciel_runtime_support.codex_desktop_injection import CodexDesktopChannelPorts
from ciel_runtime_support.codex_desktop_runtime import CodexDesktopPorts, CodexDesktopSession


class _Proc:
    def __init__(self) -> None:
        self.pid = 4242
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        self.alive = False
        return 0


class OwnedServerTests(unittest.TestCase):
    def test_dead_windows_owner_fails_closed(self):
        from ciel_runtime_support.codex_owned_server import OwnedServer, OwnedServerError
        process = mock.Mock(pid=4321)
        process.poll.return_value = 0
        with self.assertRaises(OwnedServerError):
            OwnedServer(process, mock.Mock(), grouped=False).cleanup()
        process.wait.assert_called_once_with(timeout=10)


class _Control:
    def __init__(self, requests: list[Any]) -> None:
        self.requests = list(requests)
        self.request = None

    def reset(self) -> None:
        self.request = None

    def incoming(self):
        return None


SERVER_CMD = [
    "codex",
    "app-server",
    "-c",
    'model="deepseek-chat"',
    "--config=model_provider=\"ciel\"",
    "--listen",
    "ws://127.0.0.1:19961",
]


class ResumeModelTests(unittest.TestCase):
    def test_last_model_and_provider_settings_win(self):
        cmd = [
            "codex", "app-server", "-c", 'model_provider="openai"', "-m", "gpt-x",
            "-c", 'model_provider="ciel-runtime-codex"',
            "-c", 'model_providers.ciel-runtime-codex.name="Ciel Runtime Codex"',
            "--listen", "ws://127.0.0.1:1",
        ]
        self.assertEqual(ResumeModel("gpt-x", "ciel-runtime-codex"), resume_model_from_command(cmd))

    def test_config_forms_and_absence(self):
        self.assertEqual(ResumeModel("deepseek-chat", "ciel"), resume_model_from_command(SERVER_CMD))
        self.assertEqual(ResumeModel(), resume_model_from_command(["codex", "app-server", "--listen", "ws://x"]))

    def test_python_without_tomllib_reads_the_same_values(self):
        # Python 3.10 has no tomllib; CI python-minimum failed to import ciel_runtime (2026-10-07).
        from ciel_runtime_support import codex_app_server_resume

        cmd = ["codex", "app-server", "-c", 'model_provider="ciel-runtime-codex"', "-c", "model=gpt-6.1-sol"]
        with mock.patch.object(codex_app_server_resume, "tomllib", None):
            self.assertEqual(ResumeModel("gpt-6.1-sol", "ciel-runtime-codex"), resume_model_from_command(cmd))
            self.assertEqual(ResumeModel("deepseek-chat", "ciel"), resume_model_from_command(SERVER_CMD))


class RemoteTuiCommandTests(unittest.TestCase):
    def test_tui_keeps_the_executable_and_config_overrides(self):
        self.assertEqual(
            ["codex", "-c", 'model="deepseek-chat"', "--config=model_provider=\"ciel\"", "--remote", "ws://127.0.0.1:19961"],
            remote_tui_command(SERVER_CMD, "ws://127.0.0.1:19961"),
        )

    def test_the_status_line_override_reaches_the_remote_tui(self):
        status = 'tui.status_line=["model-with-reasoning", "current-dir", "thread-name", "codex-version"]'
        cmd = ["codex", "app-server", "-c", status, "--listen", "ws://127.0.0.1:1"]
        self.assertEqual(["codex", "-c", status, "--remote", "ws://127.0.0.1:1"], remote_tui_command(cmd, "ws://127.0.0.1:1"))

    def test_wrapped_executable_prefix_is_kept(self):
        cmd = ["node", "codex.js", "app-server", "--listen", "ws://127.0.0.1:1"]
        self.assertEqual(["node", "codex.js", "--remote", "ws://127.0.0.1:1"], remote_tui_command(cmd, "ws://127.0.0.1:1"))

    def test_server_gets_full_access_and_a_token_the_tui_does_not_repeat(self):
        server = remote_server_command(SERVER_CMD, Path("C:/cfg/ws-token"))
        self.assertEqual(
            ["codex", "app-server", "-c", 'approval_policy="never"', "-c", 'sandbox_mode="danger-full-access"'],
            server[:6],
        )
        self.assertEqual(["--ws-auth", "capability-token", "--ws-token-file", str(Path("C:/cfg/ws-token"))], server[-4:])
        tui = remote_tui_command(server, "ws://127.0.0.1:19961")
        # codex 0.160.0 refuses permission overrides from a TUI resuming a remote thread.
        self.assertFalse(any("approval_policy" in arg or "sandbox_mode" in arg for arg in tui))
        self.assertEqual(["--remote-auth-token-env", REMOTE_TOKEN_ENV], tui[-2:])

    def test_an_explicit_ws_auth_is_left_alone(self):
        cmd = [*SERVER_CMD, "--ws-auth", "signed-bearer-token"]
        self.assertEqual(1, remote_server_command(cmd, Path("t")).count("--ws-auth"))


class SplitPassthroughTests(unittest.TestCase):
    def test_no_resume_is_a_new_conversation(self):
        self.assertEqual((["-c", "x=1"], RemoteTuiResume()), split_remote_tui_passthrough(["-c", "x=1", "--yolo"]))

    def test_continue_and_resume_forms(self):
        self.assertEqual(RemoteTuiResume("last"), split_remote_tui_passthrough(["--continue"])[1])
        self.assertEqual(RemoteTuiResume("last"), split_remote_tui_passthrough(["resume", "--last"])[1])
        self.assertEqual(RemoteTuiResume("id", "abc"), split_remote_tui_passthrough(["resume", "abc"])[1])
        self.assertEqual(RemoteTuiResume("id", "abc"), split_remote_tui_passthrough(["--resume", "abc"])[1])
        self.assertEqual(RemoteTuiResume("pick"), split_remote_tui_passthrough(["resume"])[1])
        self.assertEqual(RemoteTuiResume("pick", picker_args=("--all",)), split_remote_tui_passthrough(["resume", "--all"])[1])

    def test_options_after_continue_stay_with_the_server(self):
        # --continue maps to `resume --last` in front of the other arguments.
        self.assertEqual(
            (["-c", "x=1", "--enable", "f"], RemoteTuiResume("last")),
            split_remote_tui_passthrough(["--continue", "-c", "x=1", "--enable", "f", "--yolo"]),
        )

    def test_resume_never_reaches_the_server_command(self):
        server, _ = split_remote_tui_passthrough(["-c", "x=1", "resume", "abc"])
        self.assertEqual(["-c", "x=1"], server)
        self.assertEqual(
            (["-c", "x=1"], {"resume": RemoteTuiResume("id", "abc")}),
            CodexRemoteTuiSession.split_passthrough(["-c", "x=1", "resume", "abc"]),
        )


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs: list[str] = []
        self.popened: list[list[str]] = []
        self.terminated: list[int] = []
        self.server = _Proc()
        self.ready = True
        # Port ownership is a sequence so a test can make the pre-spawn guard
        # pass and the post-exit check (shim gone, native child still bound) fail.
        self.listener_states: list[bool] = []
        self.listener_released = True
        self.authenticates: list[tuple[str, str, str]] = []

        def authenticate(listen_url: str, token: str, version: str) -> None:
            self.authenticates.append((listen_url, token, version))

        def listener_bound(_url: str) -> bool:
            return self.listener_states.pop(0) if self.listener_states else False

        def popen(cmd, **_kw):
            self.popened.append(list(cmd))
            self.server.alive = True
            return self.server

        self.ports = CodexDesktopPorts(
            config_dir=Path(self.tmp.name),
            workspace_id="ws1",
            source_codex_home=Path(self.tmp.name) / "src",
            version="test",
            log=lambda level, message: self.logs.append(f"{level} {message}"),
            terminate_tree=self.terminated.append,
            channel=None,
            popen=popen,
            wait_ready=lambda *_a, **_kw: self.ready,
            listener_bound=listener_bound,
            authenticate=authenticate,
        )
        released = mock.patch(
            "ciel_runtime_support.codex_app_server_session.wait_listener_released",
            lambda _url, **_kw: self.listener_released,
        )
        released.start()
        self.addCleanup(released.stop)
        # Unit doubles exercise the Windows tree callback, not real groups.
        from ciel_runtime_support.codex_owned_server import OwnedServer
        launch = mock.patch(
            "ciel_runtime_support.codex_app_server_session.OwnedServer.launch",
            side_effect=lambda cmd, popen, terminate_tree, **kw: OwnedServer(
                popen(cmd, **kw), terminate_tree, grouped=False),
        )
        launch.start()
        self.addCleanup(launch.stop)
        self.terminal_calls: list[tuple[list[str], dict[str, Any]]] = []
        self.control = _Control([])
        self.restart_after_first: Any = None

        self.scopes: list[dict[str, Any]] = []
        self.terminal_envs: list[dict[str, str]] = []
        self.token_seen: list[str] = []

        def run_terminal(cmd, env, **options):
            self.terminal_calls.append((list(cmd), options))
            self.terminal_envs.append(dict(env))
            token_file = Path(self.tmp.name) / "codex-remote" / "ws1" / "ws-token"
            if token_file.exists():
                self.token_seen.append(token_file.read_text(encoding="utf-8"))
            if self.restart_after_first is not None and len(self.terminal_calls) == 1:
                self.control.request = self.restart_after_first
            return 0

        self.tui_ports = CodexRemoteTuiPorts(
            run_terminal=run_terminal,
            restart_control=lambda: self.control,
            set_transcript_scope=lambda *_a, **kw: self.scopes.append(kw),
        )

    def test_remote_tui_runs_through_the_proxy_with_only_new_session_typed(self):
        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual(0, rc)
        token_file = Path(self.tmp.name) / "codex-remote" / "ws1" / "ws-token"
        self.assertEqual([remote_server_command(SERVER_CMD, token_file)], self.popened)
        cmd, options = self.terminal_calls[0]
        self.assertEqual(
            [
                "codex", "-c", 'model="deepseek-chat"', "--config=model_provider=\"ciel\"",
                "--remote", "ws://127.0.0.1:19961", "--remote-auth-token-env", REMOTE_TOKEN_ENV,
            ],
            cmd,
        )
        self.assertFalse(options["inject_channel_messages"])
        self.assertEqual("codex", options["session_command_runtime"])
        self.assertEqual(frozenset({"new_session"}), options["session_command_actions"])
        self.assertEqual([4242], self.terminated)
        self.assertIsNone(self.scopes[0]["session_id"])

    def test_each_unattended_launch_shares_a_fresh_closed_gate_with_the_injector(self):
        from ciel_runtime_support.terminal_startup_gate import current_terminal_startup_gate
        gates = []
        injector_ready = []
        original = self.tui_ports.run_terminal

        def injector(*args, **kwargs):
            injector_ready.append(kwargs["delivery_ready"])
            self.assertEqual(os.name != "nt", kwargs["delivery_ready"]())
            result = mock.Mock(thread_id="saved")
            result.turn_running.return_value = False
            return result

        def terminal(*args, **kwargs):
            gate = current_terminal_startup_gate()
            self.assertIsNotNone(gate)
            self.assertEqual(os.name != "nt", gate.ready())
            gates.append(gate)
            gate.observe(rendered_ready=True)
            self.assertTrue(injector_ready[-1]())
            return original(*args, **kwargs)

        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        with mock.patch("ciel_runtime_support.codex_app_server_session._channel_injector", side_effect=injector):
            CodexRemoteTuiSession(self.ports, dataclasses.replace(self.tui_ports, run_terminal=terminal))(
                SERVER_CMD, {"CIEL_RUNTIME_STARTUP_AUTO_ANSWER": "1"}, Path(self.tmp.name))
        self.assertEqual(2, len(gates))
        self.assertIsNot(gates[0], gates[1])
        self.assertIsNone(current_terminal_startup_gate())

    def test_parent_startup_flag_is_in_child_environment_before_injector_opens(self):
        seen = []

        def injector(*args, **kwargs):
            seen.append(kwargs["delivery_ready"]())
            return None

        with mock.patch.dict("os.environ", {"CIEL_RUNTIME_STARTUP_AUTO_ANSWER": "1"}), mock.patch(
            "ciel_runtime_support.codex_app_server_session._channel_injector", side_effect=injector,
        ):
            CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual([os.name != "nt"], seen)
        self.assertEqual("1", self.terminal_envs[0]["CIEL_RUNTIME_STARTUP_AUTO_ANSWER"])

    def test_interactive_remote_launch_keeps_delivery_open(self):
        from ciel_runtime_support.terminal_startup_gate import current_terminal_startup_gate
        seen = []

        def terminal(*args, **kwargs):
            seen.append(current_terminal_startup_gate().ready())
            return 0

        CodexRemoteTuiSession(self.ports, dataclasses.replace(self.tui_ports, run_terminal=terminal))(
            SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual([True], seen)

    def test_restart_enables_startup_answers_in_fresh_child_env(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        original = {"A": "1"}
        CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, original, Path(self.tmp.name))
        self.assertNotIn("CIEL_RUNTIME_STARTUP_AUTO_ANSWER", self.terminal_envs[0])
        self.assertEqual("1", self.terminal_envs[1].get("CIEL_RUNTIME_STARTUP_AUTO_ANSWER"))
        self.assertEqual({"A": "1"}, original)

    def test_restart_keeps_the_renewed_outer_launch_environment(self):
        env = {"GATEWAY_KEY": "old"}
        original = self.tui_ports.run_terminal

        def relaunch(_request):
            env["GATEWAY_KEY"] = "renewed"
            return SERVER_CMD

        def terminal(*args, **kwargs):
            if len(self.terminal_envs) == 0:
                self.control.request = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
            return original(*args, **kwargs)

        self.tui_ports = dataclasses.replace(self.tui_ports, run_terminal=terminal)
        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(
            SERVER_CMD, env, Path(self.tmp.name), relaunch=relaunch
        )
        self.assertEqual(0, rc)
        self.assertEqual("renewed", env["GATEWAY_KEY"])
        self.assertEqual("old", self.terminal_envs[0]["GATEWAY_KEY"])
        self.assertEqual("renewed", self.terminal_envs[1]["GATEWAY_KEY"])
        self.assertEqual("1", self.terminal_envs[1]["CIEL_RUNTIME_STARTUP_AUTO_ANSWER"])

    def test_remote_tui_gets_the_launch_token_and_the_file_is_removed_afterwards(self):
        CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {"A": "1"}, Path(self.tmp.name))
        env = self.terminal_envs[0]
        self.assertEqual("1", env["A"])
        self.assertGreaterEqual(len(env[REMOTE_TOKEN_ENV]), 32)
        self.assertEqual(env[REMOTE_TOKEN_ENV], self.token_seen[0])
        self.assertFalse((Path(self.tmp.name) / "codex-remote" / "ws1" / "ws-token").exists())

    def test_remote_tui_resumes_the_requested_conversation(self):
        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(
            SERVER_CMD, {}, Path(self.tmp.name), resume=RemoteTuiResume("id", "01a0-saved")
        )
        self.assertEqual(0, rc)
        self.assertEqual(["resume", "01a0-saved"], self.terminal_calls[0][0][-2:])
        self.assertNotIn("--yolo", self.terminal_calls[0][0])
        # The transcript is found by id even if it began in another folder.
        self.assertEqual("01a0-saved", self.scopes[0]["session_id"])

    def test_continue_picks_the_latest_conversation_of_the_folder(self):
        calls: list[dict[str, Any]] = []

        def select(env, **kw):
            calls.append(kw)
            return "latest-1"

        tui = dataclasses.replace(self.tui_ports, select_resume=select)
        CodexRemoteTuiSession(self.ports, tui)(SERVER_CMD, {}, Path(self.tmp.name), resume=RemoteTuiResume("last"))
        self.assertTrue(calls[0]["select_latest"])
        self.assertEqual(Path(self.tmp.name), calls[0]["cwd"])
        self.assertEqual(["resume", "latest-1"], self.terminal_calls[0][0][-2:])

    def test_nothing_to_resume_ends_before_the_server_starts(self):
        tui = dataclasses.replace(self.tui_ports, select_resume=lambda env, **kw: None)
        rc = CodexRemoteTuiSession(self.ports, tui)(SERVER_CMD, {}, Path(self.tmp.name), resume=RemoteTuiResume("pick"))
        self.assertEqual(0, rc)
        self.assertEqual([], self.popened)
        self.assertEqual([], self.terminal_calls)

    def test_remote_tui_restart_without_a_followed_thread_starts_fresh(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual(2, len(self.terminal_calls))
        self.assertNotIn("resume", self.terminal_calls[1][0])

    def test_remote_restart_relaunches_the_server_on_the_same_thread(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="deploy")
        relaunched: list[Any] = []
        renewed_cmd = [*SERVER_CMD, "-c", "mcp_servers.tools.command=new"]

        def relaunch(request):
            relaunched.append(request)
            return renewed_cmd

        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(
            SERVER_CMD, {}, Path(self.tmp.name), resume=RemoteTuiResume("id", "01a0-saved"), relaunch=relaunch,
        )
        self.assertEqual(0, rc)
        self.assertEqual(["r1"], [request.id for request in relaunched])
        token_file = Path(self.tmp.name) / "codex-remote" / "ws1" / "ws-token"
        # The server itself was stopped and started again, with the renewed command.
        self.assertEqual(
            [remote_server_command(SERVER_CMD, token_file), remote_server_command(renewed_cmd, token_file)],
            self.popened,
        )
        self.assertEqual([4242, 4242], self.terminated)
        self.assertEqual(["resume", "01a0-saved"], self.terminal_calls[1][0][-2:])
        self.assertIn("mcp_servers.tools.command=new", self.terminal_calls[1][0])
        self.assertNotEqual(self.token_seen[0], self.token_seen[1])
        self.assertTrue(any("codex_remote_session_restart" in line for line in self.logs))

    def test_remote_restart_without_resume_starts_a_new_conversation(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=False, source="mcp", reason="")
        CodexRemoteTuiSession(self.ports, self.tui_ports)(
            SERVER_CMD, {}, Path(self.tmp.name), resume=RemoteTuiResume("id", "01a0-saved"),
        )
        self.assertEqual(2, len(self.popened))
        self.assertNotIn("resume", self.terminal_calls[1][0])

    def test_remote_session_declares_it_relaunches_its_server(self):
        self.assertTrue(CodexRemoteTuiSession.relaunches_server)
        self.assertFalse(getattr(CodexDesktopSession, "relaunches_server", False))

    def test_remote_tui_needs_a_websocket_listener(self):
        cmd = ["codex", "app-server", "--listen", "stdio://"]
        self.assertEqual(2, CodexRemoteTuiSession(self.ports, self.tui_ports)(cmd, {}, Path(self.tmp.name)))
        self.assertEqual([], self.popened)

    def test_remote_tui_stops_when_the_server_never_gets_ready(self):
        self.ready = False
        self.assertEqual(1, CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name)))
        self.assertEqual([], self.terminal_calls)
        self.assertEqual([4242], self.terminated)

    def test_remote_tui_refuses_a_port_another_listener_still_owns(self):
        # A draining app-server answers /readyz and then rejects the new token
        # with 401; starting a second server into the port cannot work.
        self.listener_states = [True]
        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual(1, rc)
        self.assertEqual([], self.popened)
        self.assertEqual([], self.terminal_calls)
        self.assertTrue(any("codex_remote_listener_already_bound" in line for line in self.logs))

    def test_remote_restart_refuses_dead_windows_owner(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        original = self.tui_ports.run_terminal
        def exited(*args, **kwargs):
            result = original(*args, **kwargs)
            self.server.alive = False
            return result
        tui = dataclasses.replace(self.tui_ports, run_terminal=exited)
        renewed = mock.Mock()
        rc = CodexRemoteTuiSession(self.ports, tui)(SERVER_CMD, {}, Path(self.tmp.name), relaunch=renewed)
        self.assertEqual(1, rc)
        self.assertEqual([], self.terminated)
        renewed.assert_not_called()

    def test_remote_restart_reports_a_listener_that_never_closes(self):
        self.listener_released = False
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        renewed = mock.Mock()
        rc = CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name), relaunch=renewed)
        self.assertEqual(1, rc)
        renewed.assert_not_called()
        self.assertTrue(any("codex_remote_cleanup_failed" in line for line in self.logs))

    def test_interrupt_with_failed_cleanup_still_returns_failure(self):
        # Cleanup left the finally block (Python 3.14 PEP 765 warns on return
        # in finally); a failed cleanup still overrides an escaping interrupt.
        self.listener_released = False
        def interrupted(*_args, **_kwargs):
            raise KeyboardInterrupt
        tui = dataclasses.replace(self.tui_ports, run_terminal=interrupted)
        rc = CodexRemoteTuiSession(self.ports, tui)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual(1, rc)
        self.assertTrue(any("codex_remote_cleanup_failed" in line for line in self.logs))

    def test_interrupt_with_clean_cleanup_propagates_after_release(self):
        def interrupted(*_args, **_kwargs):
            raise KeyboardInterrupt
        tui = dataclasses.replace(self.tui_ports, run_terminal=interrupted)
        with self.assertRaises(KeyboardInterrupt):
            CodexRemoteTuiSession(self.ports, tui)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual([4242], self.terminated)
        self.assertFalse(any("codex_remote_cleanup_failed" in line for line in self.logs))

    def test_authentication_is_required_without_channel(self):
        def refuse(_url: str, _token: str, _version: str) -> None:
            raise OSError("unauthorized")

        ports = dataclasses.replace(self.ports, authenticate=refuse)
        self.assertEqual(1, CodexRemoteTuiSession(ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name)))
        self.assertEqual([], self.terminal_calls)
        self.assertEqual([4242], self.terminated)
        self.assertFalse((Path(self.tmp.name) / "codex-remote" / "ws1" / "ws-token").exists())

    def test_authentication_uses_the_launch_token(self):
        CodexRemoteTuiSession(self.ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name))
        self.assertEqual("ws://127.0.0.1:19961", self.authenticates[0][0])
        self.assertTrue(self.authenticates[0][1])

    def test_explicit_auth_is_not_mixed_with_minted_token(self):
        self.assertEqual(1, CodexRemoteTuiSession(self.ports, self.tui_ports)(
            [*SERVER_CMD, "--ws-auth=none"], {}, Path(self.tmp.name)))
        self.assertEqual([], self.popened)

    def test_termination_failure_prevents_restart(self):
        self.restart_after_first = SimpleNamespace(id="r1", resume=True, source="mcp", reason="")
        ports = dataclasses.replace(self.ports, terminate_tree=lambda _pid: False)
        renewed = mock.Mock()
        self.assertEqual(1, CodexRemoteTuiSession(ports, self.tui_ports)(SERVER_CMD, {}, Path(self.tmp.name), relaunch=renewed))
        renewed.assert_not_called()

    def test_bare_server_runs_the_default_process_step(self):
        calls: list[str] = []
        rc = CodexBareAppServerSession(self.ports)(SERVER_CMD, {}, Path(self.tmp.name), run_server=lambda: calls.append("run") or 7)
        self.assertEqual(7, rc)
        self.assertEqual(["run"], calls)
        self.assertEqual([], self.popened)

    def test_bare_server_takes_continue_out_of_the_server_command(self):
        server, extra = CodexBareAppServerSession.split_passthrough(["--continue", "-c", "x=1"])
        self.assertEqual(["-c", "x=1"], server)
        self.assertEqual({"resume": RemoteTuiResume("last")}, extra)

    def test_bare_server_with_nothing_to_resume_does_not_start(self):
        ports = dataclasses.replace(self.ports, select_resume=lambda env, **kw: None)
        calls: list[str] = []
        rc = CodexBareAppServerSession(ports)(
            SERVER_CMD, {}, Path(self.tmp.name), run_server=lambda: calls.append("run") or 7, resume=RemoteTuiResume("last")
        )
        self.assertEqual(0, rc)
        self.assertEqual([], calls)

    def test_bare_server_channel_client_opens_the_resumed_conversation(self):
        captured: dict[str, Any] = {}

        class _Injector:
            def __init__(self, *_a, **kw):
                captured.update(kw)

            def start(self):
                pass

            def stop(self):
                pass

        ports = dataclasses.replace(
            self.ports,
            channel=CodexDesktopChannelPorts(lambda *_a: [], lambda: 0, lambda _i: None, None, lambda *_a: None),
        )
        with mock.patch("ciel_runtime_support.codex_app_server_session.CodexAppServerChannelInjector", _Injector):
            rc = CodexBareAppServerSession(ports)(
                SERVER_CMD, {}, Path(self.tmp.name), run_server=lambda: 5, resume=RemoteTuiResume("id", "saved-9")
            )
        self.assertEqual(5, rc)
        self.assertEqual("saved-9", captured["initial_thread_id"])
        self.assertEqual(ResumeModel("deepseek-chat", "ciel"), captured["resume_model"])

    def test_bare_server_exit_ends_the_clients_readiness_wait(self):
        waits: list[str] = []

        def wait_ready(_url, alive=lambda: True):
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if not alive():
                    waits.append("server-gone")
                    return False
                time.sleep(0.01)
            waits.append("timed-out")
            return False

        ports = dataclasses.replace(
            self.ports,
            wait_ready=wait_ready,
            channel=CodexDesktopChannelPorts(
                read_messages=lambda _last, _limit: [],
                read_cursor=lambda: 0,
                commit_cursor=lambda _id: None,
                status=None,
                log=lambda level, message: self.logs.append(f"{level} {message}"),
            ),
        )
        started = time.monotonic()
        rc = CodexBareAppServerSession(ports)(SERVER_CMD, {}, Path(self.tmp.name), run_server=lambda: 0)

        self.assertEqual(0, rc)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(["server-gone"], waits)

    def test_bare_server_on_stdio_skips_the_channel_client(self):
        cmd = ["codex", "app-server", "--listen", "stdio://"]
        rc = CodexBareAppServerSession(self.ports)(cmd, {}, Path(self.tmp.name), run_server=lambda: 3)
        self.assertEqual(3, rc)
        self.assertTrue(any("codex_app_server_channel_unavailable" in line for line in self.logs))

    def test_sessions_name_themselves_for_the_launcher(self):
        sessions = CodexAppServerSessions(self.ports, self.tui_ports)
        self.assertEqual("", sessions.server.launch_mode)
        self.assertEqual(REMOTE_TUI_LAUNCH_MODE, sessions.remote_tui.launch_mode)
        self.assertIsInstance(sessions.desktop, CodexDesktopSession)
        self.assertEqual("codex-desktop-router", sessions.desktop.launch_mode)


if __name__ == "__main__":
    unittest.main()
