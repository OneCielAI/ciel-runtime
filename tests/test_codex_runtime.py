import copy
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ciel_runtime

from ciel_runtime_support.protocols.openai_responses import (
    _CODEX_0150_APPLY_PATCH_LARK,
)



class FakeSSEHandler:
    def __init__(self):
        self.wfile = io.BytesIO()
        self.status = None
        self.headers = []

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.headers.append((key.lower(), value))

    def end_headers(self):
        return None


class FakeUpstreamResponse(io.BytesIO):
    def __init__(self, payload, status=200, headers=None):
        super().__init__(payload)
        self.status = status
        self.headers = headers or {"content-type": "text/event-stream"}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False


class FakeRequestHeaders(list):
    def __init__(self, request_headers=None):
        super().__init__()
        self.request_headers = request_headers or {}

    def items(self):
        return self.request_headers.items()


class CodexRuntimeTests(unittest.TestCase):
    def test_remote_menu_dispatch_preserves_exact_resume_args_from_all_launchers(self):
        from ciel_runtime_support.runtime_constants import PRELAUNCH_LAUNCH_CODEX_REMOTE

        for launcher in ("launch_claude", "launch_codex", "launch_agy", "launch_codex_app_server", "launch_codex_desktop"):
            for argv in (["--continue"], ["resume", "session-id", "--model", "gpt-5"]):
                with self.subTest(launcher=launcher, argv=argv), contextlib.ExitStack() as stack:
                    for name in ("warn_if_multiple_ciel_runtime_installs", "run_ciel_runtime_update_check", "sync_remote_launch_assets"):
                        stack.enter_context(mock.patch.object(ciel_runtime, name))
                    for name in ("install_codex_if_missing", "run_codex_update_check", "find_executable", "install_agy_if_missing", "run_agy_update_check"):
                        stack.enter_context(mock.patch.object(ciel_runtime, name, return_value="fake-cli"))
                    menu = stack.enter_context(mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=PRELAUNCH_LAUNCH_CODEX_REMOTE))
                    remote = stack.enter_context(mock.patch.object(ciel_runtime, "launch_codex_remote", return_value=73))
                    self.assertEqual(73, getattr(ciel_runtime, launcher)(list(argv), force_menu=True, update_check=False))
                    menu.assert_called_once()
                    remote.assert_called_once_with(argv, skip_menu=True, force_menu=False, update_check=False, self_update_check=False)

    def test_remote_bare_switch_banner_and_mode_recording(self):
        from dataclasses import replace
        from ciel_runtime_support import runtime_launch
        from ciel_runtime_support.runtime_constants import PRELAUNCH_LAUNCH_CODEX_APP_SERVER, PRELAUNCH_LAUNCH_CODEX_REMOTE

        for native in (True, False):
            for selection in (0, PRELAUNCH_LAUNCH_CODEX_APP_SERVER, PRELAUNCH_LAUNCH_CODEX_REMOTE):
                with self.subTest(native=native, selection=selection), contextlib.ExitStack() as stack:
                    for name in ("sync_remote_launch_assets", "terminate_existing_codex_processes_for_launch", "terminate_existing_router_clients_for_launch"):
                        stack.enter_context(mock.patch.object(ciel_runtime, name))
                    stack.enter_context(mock.patch.object(runtime_launch, "codex_native_web_tool_overrides", return_value=[]))
                    services = ciel_runtime.codex_app_server_launch_services()
                    cfg = {"current_provider": "codex", "providers": {"codex": {}}}
                    record = mock.Mock()
                    session = mock.Mock(return_value=0)
                    session.launch_mode = "codex-remote-router"
                    session.display_name = "TUI + app-server"
                    session.split_passthrough = mock.Mock(return_value=([], {"tui_args": ["resume", "exact-id"]}))
                    bare = mock.Mock(return_value=0)
                    services = replace(services,
                        installation=replace(services.installation, warn_if_multiple_ciel_runtime_installs=mock.Mock(), install_codex_if_missing=lambda: "codex", find_executable=lambda _: "codex"),
                        dispatch=replace(services.dispatch, run_ciel_runtime_update_check=mock.Mock(), run_codex_update_check=lambda *a, **kw: "codex", run_prelaunch_menu=lambda *a, **kw: selection, launch_codex_remote=mock.Mock(), launch_codex_app_server=mock.Mock(return_value=0)),
                        config=replace(services.config, load_config=lambda: cfg, get_current_provider=lambda _: ("codex", {}), apply_launch_endpoint_policy=lambda *a: [], ensure_model_cache_for_launch=mock.Mock(), current_alias=lambda _: "", codex_runtime_model_catalog_args=lambda *a: [], record_launch_state_for_cwd=record, workspace_mcp=None),
                        routing=replace(services.routing, codex_launch_enabled_for_provider=lambda _: True, launch_readiness_errors=lambda _: [], cleanup_managed_services_for_provider=mock.Mock(), native_codex_enabled=lambda _: native, direct_native_codex_enabled=lambda *a: native, codex_routed_enabled=lambda *a: False, start_router_if_needed=lambda **kw: False, run_with_router_lifetime=lambda runner, _: runner()),
                        channel=replace(services.channel, codex_mcp_native_http_compat_args=lambda *a, **kw: []),
                        process=replace(services.process, subprocess_call_with_child_pid_record=bare),
                    )
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        result = runtime_launch.run_codex_app_server(["--listen", "ws://127.0.0.1:8899"], services=services, desktop=session)
                    self.assertEqual(0, result)
                    services.dispatch.launch_codex_remote.assert_not_called()
                    if selection == PRELAUNCH_LAUNCH_CODEX_APP_SERVER:
                        # Hands over to the bare launcher, which owns resume mapping and channel delivery.
                        session.assert_not_called()
                        session.split_passthrough.assert_not_called()
                        bare.assert_not_called()
                        services.dispatch.launch_codex_app_server.assert_called_once()
                        call = services.dispatch.launch_codex_app_server.call_args
                        self.assertEqual(["--listen", "ws://127.0.0.1:8899"], call.args[0])
                        self.assertTrue(call.kwargs["skip_menu"])
                        self.assertFalse(call.kwargs["self_update_check"])
                    else:
                        session.assert_called_once()
                        self.assertEqual(["resume", "exact-id"], session.call_args.kwargs["tui_args"])
                        self.assertEqual("codex-remote-router", record.call_args.args[2])
                        self.assertNotIn("no conversation TUI", output.getvalue())

    def test_bare_session_prints_the_no_tui_endpoint_notice(self):
        from dataclasses import replace
        from ciel_runtime_support import runtime_launch

        with contextlib.ExitStack() as stack:
            for name in ("sync_remote_launch_assets", "terminate_existing_codex_processes_for_launch", "terminate_existing_router_clients_for_launch"):
                stack.enter_context(mock.patch.object(ciel_runtime, name))
            stack.enter_context(mock.patch.object(runtime_launch, "codex_native_web_tool_overrides", return_value=[]))
            services = ciel_runtime.codex_app_server_launch_services()
            cfg = {"current_provider": "codex", "providers": {"codex": {}}}
            bare_session = mock.Mock(return_value=0)
            bare_session.launch_mode = ""
            bare_session.display_name = "App Server"
            bare_session.split_passthrough = mock.Mock(side_effect=lambda passthrough: (list(passthrough), {}))
            services = replace(services,
                installation=replace(services.installation, warn_if_multiple_ciel_runtime_installs=mock.Mock(), install_codex_if_missing=lambda: "codex", find_executable=lambda _: "codex"),
                dispatch=replace(services.dispatch, run_ciel_runtime_update_check=mock.Mock(), run_codex_update_check=lambda *a, **kw: "codex", run_prelaunch_menu=lambda *a, **kw: 0, launch_codex_app_server=mock.Mock()),
                config=replace(services.config, load_config=lambda: cfg, get_current_provider=lambda _: ("codex", {}), apply_launch_endpoint_policy=lambda *a: [], ensure_model_cache_for_launch=mock.Mock(), current_alias=lambda _: "", codex_runtime_model_catalog_args=lambda *a: [], record_launch_state_for_cwd=mock.Mock(), workspace_mcp=None),
                routing=replace(services.routing, codex_launch_enabled_for_provider=lambda _: True, launch_readiness_errors=lambda _: [], cleanup_managed_services_for_provider=mock.Mock(), native_codex_enabled=lambda _: True, direct_native_codex_enabled=lambda *a: True, codex_routed_enabled=lambda *a: False, start_router_if_needed=lambda **kw: False, run_with_router_lifetime=lambda runner, _: runner()),
                channel=replace(services.channel, codex_mcp_native_http_compat_args=lambda *a, **kw: []),
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                result = runtime_launch.run_codex_app_server(["--listen", "ws://127.0.0.1:8899"], services=services, desktop=bare_session)
        self.assertEqual(0, result)
        bare_session.assert_called_once()
        services.dispatch.launch_codex_app_server.assert_not_called()
        text = output.getvalue()
        self.assertIn("no conversation TUI", text)
        self.assertIn("http://127.0.0.1:8899/readyz", text)
        self.assertIn("http://127.0.0.1:8899/healthz", text)
        self.assertIn("not a web chat UI", text)

    def test_launch_modes_menu_and_remembered_default(self):
        from ciel_runtime_support.prelaunch_launch_preference import preferred_provider_launch_action, remember_launch_action

        cfg = {"current_provider": "codex", "providers": {"codex": {}}}
        rows, actions = ciel_runtime.launch_panel_rows(cfg)
        self.assertIn("plain TUI", rows[actions.index("launch-codex")])
        self.assertIn("TUI + app-server", rows[actions.index("launch-codex-remote")])
        self.assertIn("no TUI", rows[actions.index("launch-codex-app-server")])
        def choose():
            return preferred_provider_launch_action(cfg, "codex", lambda _: False, lambda _: False, lambda _: True)

        self.assertEqual("launch-codex", choose())
        self.assertTrue(remember_launch_action(cfg, "launch-codex-remote"))
        self.assertEqual("launch-codex-remote", choose())
        disabled, disabled_actions = ciel_runtime.launch_panel_rows({"current_provider": "agy", "providers": {"agy": {}}})
        self.assertIn("disabled:", disabled[disabled_actions.index("launch-codex-remote")])

    def test_unisolated_test_process_cannot_terminate_live_router_clients(self):
        with (
            mock.patch.dict(
                os.environ,
                {
                    "CIEL_RUNTIME_TEST_ISOLATED": "",
                    "PYTEST_CURRENT_TEST": "",
                },
            ),
            mock.patch.object(ciel_runtime, "active_router_client_pids") as active,
            mock.patch.object(ciel_runtime, "terminate_active_router_clients") as terminate,
        ):
            stopped = ciel_runtime.terminate_existing_router_clients_for_launch(
                "unit-test"
            )

        self.assertFalse(stopped)
        active.assert_not_called()
        terminate.assert_not_called()

    def test_isolated_test_process_can_exercise_router_client_cleanup(self):
        with (
            mock.patch.dict(
                os.environ,
                {"CIEL_RUNTIME_TEST_ISOLATED": "1"},
            ),
            mock.patch.object(
                ciel_runtime, "active_router_client_pids", return_value=[222]
            ),
            mock.patch.object(ciel_runtime, "router_log"),
            mock.patch.object(
                ciel_runtime, "terminate_active_router_clients", return_value=True
            ) as terminate,
        ):
            stopped = ciel_runtime.terminate_existing_router_clients_for_launch(
                "isolated-unit-test"
            )

        self.assertTrue(stopped)
        terminate.assert_called_once_with("isolated-unit-test", [222], quiet=True)

    def test_codex_ollama_collection_preserves_cloud_provider(self):
        body = {"messages": [{"role": "user", "content": "hello"}]}
        pcfg = {"current_model": "deepseek-v4-flash:0731"}

        with mock.patch.object(
            ciel_runtime, "ollama_chat_request", return_value={"think": "max"}
        ) as build:
            request = ciel_runtime._build_ollama_collection_request(
                "ollama-cloud",
                "deepseek-v4-flash:0731",
                body,
                pcfg,
                stream=False,
            )

        self.assertEqual({"think": "max"}, request)
        build.assert_called_once_with(
            "deepseek-v4-flash:0731",
            body,
            pcfg,
            stream=False,
            provider="ollama-cloud",
        )

    def test_runtime_model_catalog_registers_zai_alias_metadata(self):
        cfg = {
            "current_provider": "zai",
            "providers": {"zai": copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["zai"])},
        }
        bundled = {
            "models": [{
                "slug": "gpt-5.2",
                "display_name": "GPT-5.2",
                "base_instructions": "bundled instructions",
                "supported_reasoning_levels": [{"effort": "medium", "description": "Medium"}],
            }]
        }
        completed = mock.Mock(returncode=0, stdout=json.dumps(bundled), stderr="")

        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.object(ciel_runtime, "CONFIG_DIR", Path(td)),
            mock.patch.object(ciel_runtime.subprocess, "run", return_value=completed) as run,
        ):
            args = ciel_runtime.codex_runtime_model_catalog_args("codex", cfg)
            path = Path(json.loads(args[1].split("=", 1)[1]))
            catalog = json.loads(path.read_text(encoding="utf-8"))

        run.assert_called_once()
        self.assertEqual("-c", args[0])
        model = next(item for item in catalog["models"] if item["slug"] == "ciel-runtime-zai-glm-5.3-1m")
        self.assertEqual(1000000, model["context_window"])
        self.assertEqual(1000000, model["max_context_window"])
        self.assertEqual(900000, model["auto_compact_token_limit"])
        self.assertEqual("max", model["default_reasoning_level"])
        self.assertIn("max", [item["effort"] for item in model["supported_reasoning_levels"]])
        self.assertEqual("bundled instructions", model["base_instructions"])

    def test_runtime_model_catalog_applies_official_qwen38_codex_metadata(self):
        provider_config = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"]["alitoken"])
        ciel_runtime.apply_provider_model_profile("alitoken", provider_config)
        cfg = {
            "current_provider": "alitoken",
            "providers": {"alitoken": provider_config},
        }
        bundled = {"models": [{"slug": "gpt-5.2", "display_name": "GPT-5.2"}]}
        completed = mock.Mock(returncode=0, stdout=json.dumps(bundled), stderr="")

        with (
            tempfile.TemporaryDirectory() as td,
            mock.patch.object(ciel_runtime, "CONFIG_DIR", Path(td)),
            mock.patch.object(ciel_runtime.subprocess, "run", return_value=completed),
        ):
            args = ciel_runtime.codex_runtime_model_catalog_args("codex", cfg)
            path = Path(json.loads(args[1].split("=", 1)[1]))
            catalog = json.loads(path.read_text(encoding="utf-8"))

        alias = ciel_runtime.alias_for("alitoken", "qwen3.8-max")
        model = next(item for item in catalog["models"] if item["slug"] == alias)
        self.assertEqual(983_616, model["context_window"])
        self.assertEqual(95, model["effective_context_window_percent"])
        self.assertFalse(model["supports_parallel_tool_calls"])
        self.assertEqual(
            ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
            [item["effort"] for item in model["supported_reasoning_levels"]],
        )
        self.assertEqual("xhigh", model["default_reasoning_level"])

    def setUp(self):
        super().setUp()
        config_patcher = mock.patch(
            "ciel_runtime_support.managed_tool_injection.run_codex_config_probe",
            return_value=mock.Mock(returncode=0, stdout='[{"name":"duckduckgo"},{"name":"web_fetch"}]'),
        )
        config_patcher.start()
        self.addCleanup(config_patcher.stop)
        # Launches read and prepare CODEX_HOME/config.toml; keep that off the machine's real ~/.codex
        # so the launch arguments do not depend on the runner's own Codex settings.
        codex_home = tempfile.TemporaryDirectory()
        self.addCleanup(codex_home.cleanup)
        env_patcher = mock.patch.dict(os.environ, {"CODEX_HOME": codex_home.name})
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        retired_external_mcp_markers = (
            "_mcp_",
            "channel_capable",
            "channel_sse",
            "channel_owned_mcp",
            "keeps_native_mcp",
        )
        if any(marker in self._testMethodName for marker in retired_external_mcp_markers):
            self.skipTest("retired Ciel-owned external MCP integration")
        patcher = mock.patch.object(ciel_runtime, "terminate_existing_codex_processes_for_launch", return_value=False)
        self.addCleanup(patcher.stop)
        self.terminate_existing_codex_processes_for_launch = patcher.start()

    def test_provider_menu_exposes_native_and_routed_codex_choices(self):
        cfg = {
            "current_provider": "codex",
            "providers": {
                "codex": {
                    "base_url": "https://api.openai.com",
                    "api_key": "",
                    "route_through_router": False,
                },
            },
        }

        rows, values = ciel_runtime.provider_panel_rows(cfg)

        self.assertIn(ciel_runtime.CODEX_NATIVE_PROVIDER_CHOICE, values)
        self.assertIn(ciel_runtime.CODEX_ROUTED_PROVIDER_CHOICE, values)
        self.assertTrue(any("Codex Native" in row and row.startswith("*") for row in rows))
        self.assertTrue(any("Codex routed" in row and "native Codex auth" in row for row in rows))
        labels = [row[2:18].strip() for row in rows]
        self.assertEqual(sorted(labels, key=str.casefold), labels)

    def test_provider_command_lists_codex_choice_labels(self):
        cfg = copy.deepcopy(ciel_runtime.DEFAULT_CONFIG)
        cfg["current_provider"] = "anthropic"

        with (
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            ciel_runtime.cmd_provider(type("Args", (), {"name": ""})())

        output = stdout.getvalue()
        self.assertIn("Codex Native", output)
        self.assertIn("codex-native", output)
        self.assertIn("Codex routed", output)
        self.assertIn("codex-routed", output)

    def test_main_menu_disables_opposite_runtime_for_codex_provider(self):
        cfg = {"language": "en"}
        codex = {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": ""}
        anthropic = {"route_through_router": True, "base_url": "https://api.anthropic.com", "current_model": "claude"}
        zai = {"route_through_router": True, "base_url": "https://api.z.ai/api/anthropic", "current_model": "glm-5.2"}

        codex_rows = ciel_runtime.main_menu_rows(cfg, "codex", codex, "en")
        self.assertTrue(any(row.startswith("9. Launch") for row in codex_rows))
        codex_launch_rows, _ = ciel_runtime.launch_panel_rows({"current_provider": "codex", "providers": {"codex": codex}})
        self.assertTrue(any(row.startswith("Claude [disabled: Codex") for row in codex_launch_rows))
        self.assertIn("Codex (plain TUI)", codex_launch_rows)
        self.assertIn("Codex app-server (standalone / no TUI)", codex_launch_rows)

        claude_rows = ciel_runtime.main_menu_rows(cfg, "anthropic", anthropic, "en")
        self.assertTrue(any(row.startswith("9. Launch") for row in claude_rows))
        claude_launch_rows, _ = ciel_runtime.launch_panel_rows({"current_provider": "anthropic", "providers": {"anthropic": anthropic}})
        self.assertTrue(any(row.startswith("Codex (plain TUI) [disabled: Anthropic") for row in claude_launch_rows))
        self.assertTrue(any(row.startswith("Codex app-server (standalone / no TUI) [disabled: Anthropic") for row in claude_launch_rows))

        zai_rows = ciel_runtime.main_menu_rows(cfg, "zai", zai, "en")
        self.assertTrue(any(row.startswith("9. Launch") for row in zai_rows))
        zai_launch_rows, _ = ciel_runtime.launch_panel_rows({"current_provider": "zai", "providers": {"zai": zai}})
        self.assertIn("Claude", zai_launch_rows)
        self.assertIn("Codex (plain TUI)", zai_launch_rows)
        self.assertIn("Codex app-server (standalone / no TUI)", zai_launch_rows)

    def test_provider_choice_toggles_codex_routing(self):
        cfg = {
            "current_provider": "anthropic",
            "providers": {
                "anthropic": {"route_through_router": False},
                "codex": {"base_url": "https://api.openai.com", "route_through_router": False},
            },
        }
        saved: dict[str, object] = {}

        def fake_save_config(next_cfg):
            saved.clear()
            saved.update(next_cfg)

        with (
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "save_config", side_effect=fake_save_config),
            mock.patch.object(ciel_runtime, "clear_model_cache"),
        ):
            lines = ciel_runtime.set_provider_choice_config(ciel_runtime.CODEX_ROUTED_PROVIDER_CHOICE)

        self.assertEqual("codex", saved["current_provider"])
        self.assertTrue(saved["providers"]["codex"]["route_through_router"])
        self.assertIn("mode: codex-routed", lines)

    def test_openai_responses_input_converts_to_anthropic_messages(self):
        body = {
            "model": "ciel-runtime-ollama-qwen3",
            "instructions": "Be concise.",
            "input": [
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "run pwd"}],
                },
                {
                    "type": "function_call",
                    "call_id": "call_1",
                    "name": "shell_command",
                    "arguments": "{\"command\":\"pwd\"}",
                },
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": "ok",
                },
            ],
            "tools": [
                {
                    "type": "function",
                    "name": "shell_command",
                    "description": "Run a command",
                    "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
                }
            ],
            "tool_choice": "required",
            "max_output_tokens": 123,
            "stream": True,
        }

        out = ciel_runtime.openai_responses_to_anthropic_messages(body, "fallback-model")

        self.assertEqual("ciel-runtime-ollama-qwen3", out["model"])
        self.assertEqual([{"type": "text", "text": "Be concise."}], out["system"])
        self.assertEqual("user", out["messages"][0]["role"])
        self.assertEqual("run pwd", out["messages"][0]["content"][0]["text"])
        tool_use = out["messages"][1]["content"][0]
        self.assertEqual("tool_use", tool_use["type"])
        self.assertEqual("call_1", tool_use["id"])
        self.assertEqual({"command": "pwd"}, tool_use["input"])
        tool_result = out["messages"][2]["content"][0]
        self.assertEqual("tool_result", tool_result["type"])
        self.assertEqual("call_1", tool_result["tool_use_id"])
        self.assertEqual("shell_command", out["tools"][0]["name"])
        self.assertEqual({"type": "any"}, out["tool_choice"])
        self.assertEqual(123, out["max_tokens"])

    def test_anthropic_message_converts_to_openai_response_items(self):
        message = {
            "id": "msg_1",
            "model": "model-a",
            "content": [
                {"type": "text", "text": "hello"},
                {"type": "tool_use", "id": "call_1", "name": "shell_command", "input": {"command": "pwd"}},
            ],
            "usage": {"input_tokens": 3, "output_tokens": 5},
        }

        response = ciel_runtime.anthropic_message_to_openai_response(message, {"tool_choice": "auto", "tools": []})

        self.assertEqual("response", response["object"])
        self.assertEqual("completed", response["status"])
        self.assertEqual("message", response["output"][0]["type"])
        self.assertEqual("output_text", response["output"][0]["content"][0]["type"])
        self.assertEqual("function_call", response["output"][1]["type"])
        self.assertEqual("call_1", response["output"][1]["call_id"])
        self.assertEqual("{\"command\": \"pwd\"}", response["output"][1]["arguments"])
        self.assertEqual(
            {
                "input_tokens": 3,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens": 5,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 8,
            },
            response["usage"],
        )

    def test_custom_tool_roundtrip_uses_required_string_envelope_upstream(self):
        patch = (
            "*** Begin Patch\n"
            "*** Add File: proof.txt\n"
            "+proof\n"
            "*** End Patch\n"
        )
        body = {
            "model": "ciel-runtime-kimi-k3-1m",
            "input": [
                {
                    "type": "custom_tool_call",
                    "call_id": "call_patch_1",
                    "name": "apply_patch",
                    "input": patch,
                },
                {
                    "type": "custom_tool_call_output",
                    "call_id": "call_patch_1",
                    "output": "Done!",
                },
            ],
            "tools": [
                {
                    "type": "custom",
                    "name": "apply_patch",
                    "description": "Apply a patch",
                    "format": {
                        "type": "grammar",
                        "syntax": "lark",
                        "definition": _CODEX_0150_APPLY_PATCH_LARK,
                    },
                }
            ],
        }

        anthropic = ciel_runtime.openai_responses_to_anthropic_messages(body, "fallback")
        repeated = ciel_runtime.openai_responses_to_anthropic_messages(body, "fallback")

        self.assertEqual(anthropic, repeated, "custom-tool projection must be cache-stable")
        schema = anthropic["tools"][0]["input_schema"]
        self.assertEqual(["input"], schema["required"])
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            {"input": patch},
            anthropic["messages"][0]["content"][0]["input"],
        )
        self.assertEqual("tool_result", anthropic["messages"][1]["content"][0]["type"])

        response = ciel_runtime.anthropic_message_to_openai_response(
            {
                "model": "k3",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "call_patch_2",
                        "name": "apply_patch",
                        "input": {"input": patch},
                    }
                ],
            },
            body,
        )

        item = response["output"][0]
        self.assertEqual("custom_tool_call", item["type"])
        self.assertEqual("apply_patch", item["name"])
        self.assertEqual(patch, item["input"])

    def test_responses_roundtrip_preserves_reasoning_before_tool_call(self):
        message = {
            "model": "deepseek-v4-pro",
            "content": [
                {"type": "thinking", "thinking": "inspect the repository first"},
                {"type": "tool_use", "id": "call_1", "name": "shell_command", "input": {"command": "rg TODO"}},
            ],
            "usage": {"input_tokens": 5, "output_tokens": 2},
        }

        response = ciel_runtime.anthropic_message_to_openai_response(message)
        self.assertEqual(["reasoning", "function_call"], [item["type"] for item in response["output"]])

        request = ciel_runtime.openai_responses_to_anthropic_messages(
            {"model": "deepseek-v4-pro", "input": response["output"]},
            "deepseek-v4-pro",
        )
        blocks = request["messages"][0]["content"]
        self.assertEqual("thinking", blocks[0]["type"])
        self.assertEqual("inspect the repository first", blocks[0]["thinking"])
        self.assertEqual("tool_use", blocks[1]["type"])

    def test_responses_usage_preserves_provider_cache_metrics(self):
        response = ciel_runtime.anthropic_message_to_openai_response(
            {
                "model": "deepseek-v4-pro",
                "content": [{"type": "text", "text": "done"}],
                "usage": {
                    "input_tokens": 20,
                    "cache_read_input_tokens": 100,
                    "cache_creation_input_tokens": 10,
                    "output_tokens": 4,
                },
            }
        )

        self.assertEqual(130, response["usage"]["input_tokens"])
        self.assertEqual(
            {"cached_tokens": 100, "cache_write_tokens": 10},
            response["usage"]["input_tokens_details"],
        )

    def test_late_developer_item_stays_inline_to_preserve_cache_prefix(self):
        request = ciel_runtime.openai_responses_to_anthropic_messages(
            {
                "instructions": "stable instructions",
                "input": [
                    {"type": "message", "role": "user", "content": "work"},
                    {"type": "message", "role": "developer", "content": "late reminder"},
                    {"type": "message", "role": "user", "content": "continue"},
                ],
            },
            "deepseek-v4-pro",
        )

        self.assertEqual(["user", "user", "user"], [item["role"] for item in request["messages"]])
        self.assertEqual("stable instructions", request["system"][0]["text"])
        self.assertIn("late reminder", request["messages"][1]["content"][0]["text"])

    def test_responses_sse_includes_codex_required_lifecycle_events(self):
        handler = FakeSSEHandler()
        message = {
            "model": "model-a",
            "content": [
                {"type": "text", "text": "hello"},
                {"type": "tool_use", "id": "call_1", "name": "shell_command", "input": {"command": "pwd"}},
            ],
            "usage": {"input_tokens": 1, "output_tokens": 2},
        }

        ciel_runtime.write_openai_responses_response(handler, message, {"tools": []}, stream=True)

        payload = handler.wfile.getvalue().decode("utf-8")
        self.assertEqual(200, handler.status)
        self.assertIn(("content-type", "text/event-stream"), handler.headers)
        self.assertIn("event: response.created", payload)
        self.assertIn("event: response.output_item.added", payload)
        self.assertIn("event: response.content_part.added", payload)
        self.assertIn("event: response.output_text.delta", payload)
        self.assertIn("event: response.content_part.done", payload)
        self.assertIn("\"type\": \"function_call\"", payload)
        self.assertIn("event: response.completed", payload)

    def test_codex_runtime_config_args_use_responses_provider_without_home_config(self):
        args = ciel_runtime.codex_runtime_config_args("http://127.0.0.1:9876")
        joined = "\n".join(args)

        self.assertIn("model_provider=\"ciel-runtime\"", joined)
        self.assertIn("model_providers.ciel-runtime.base_url=\"http://127.0.0.1:9876/v1\"", joined)
        self.assertIn("model_providers.ciel-runtime.wire_api=\"responses\"", joined)
        self.assertIn("model_providers.ciel-runtime.env_key=\"CIEL_RUNTIME_CODEX_API_KEY\"", joined)

    def test_codex_native_routed_config_args_use_chatgpt_codex_backend_provider(self):
        args = ciel_runtime.codex_native_routed_config_args("http://127.0.0.1:9876")
        joined = "\n".join(args)

        self.assertIn("model_provider=\"ciel-runtime-codex\"", joined)
        self.assertIn("model_providers.ciel-runtime-codex.name=\"Ciel Runtime Codex\"", joined)
        self.assertIn("model_providers.ciel-runtime-codex.base_url=\"http://127.0.0.1:9876/backend-api/codex\"", joined)
        self.assertIn("model_providers.ciel-runtime-codex.wire_api=\"responses\"", joined)
        self.assertIn("model_providers.ciel-runtime-codex.requires_openai_auth=true", joined)
        self.assertIn("model_providers.ciel-runtime-codex.supports_websockets=false", joined)
        self.assertNotIn("env_key", joined)

    def test_codex_alternate_screen_compat_converts_legacy_boolean_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.toml"
            config.write_text("[tui]\nalternate_screen = false\n", encoding="utf-8")
            with mock.patch.object(ciel_runtime, "router_log"), mock.patch("builtins.print"):
                args = ciel_runtime.codex_alternate_screen_compat_args([], env={"CODEX_HOME": tmp}, cwd=Path(tmp))

        self.assertEqual(["-c", "tui.alternate_screen=\"never\""], args)

    def test_codex_alternate_screen_compat_respects_explicit_passthrough(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.toml"
            config.write_text("[tui]\nalternate_screen = false\n", encoding="utf-8")
            env = {"CODEX_HOME": tmp}

            self.assertEqual([], ciel_runtime.codex_alternate_screen_compat_args(["--no-alt-screen"], env=env, cwd=Path(tmp)))
            self.assertEqual([], ciel_runtime.codex_alternate_screen_compat_args(["-c", "tui.alternate_screen=\"never\""], env=env, cwd=Path(tmp)))

    def test_codex_passthrough_maps_claude_session_flags(self):
        args, notes = ciel_runtime.codex_passthrough_args_for_launch(
            [
                "--continue",
                "--channels",
                "server:ai-net",
                "--permission-mode",
                "bypassPermissions",
                "--mcp-config",
                "claude-mcp.json",
                "-c",
                "model=\"gpt-5\"",
                "finish the task",
            ]
        )

        self.assertEqual(
            [
                "resume",
                "--last",
                "--dangerously-bypass-approvals-and-sandbox",
                "-c",
                "model=\"gpt-5\"",
                "finish the task",
            ],
            args,
        )
        self.assertIn("--continue -> resume --last", notes)
        self.assertIn("--channels ignored for Codex launch", notes)
        self.assertIn("--mcp-config ignored for Codex launch", notes)

    def test_codex_passthrough_maps_resume_and_print_forms(self):
        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["--resume", "session-1", "continue work"])
        self.assertEqual(["resume", "session-1", "continue work"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["--print", "summarize"])
        self.assertEqual(["exec", "summarize"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["--fork-session", "--session-id", "session-2", "inspect"])
        self.assertEqual(["fork", "session-2", "inspect"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["exec", "hello", "--continue"])
        self.assertEqual(["exec", "hello"], args)

    def test_run_cli_routes_bare_resume_to_codex_when_codex_provider_selected(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True}}}
        with (
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", cfg["providers"]["codex"])),
            mock.patch.object(ciel_runtime, "launch_codex", return_value=0) as launch_codex,
            mock.patch.object(ciel_runtime, "launch_claude") as launch_claude,
        ):
            rc = ciel_runtime.run_cli(["resume"])

        self.assertEqual(0, rc)
        launch_codex.assert_called_once_with(["resume"])
        launch_claude.assert_not_called()

    def test_run_cli_routes_resume_to_last_codex_runtime_for_other_provider(self):
        cfg = {"current_provider": "kimi", "providers": {"kimi": {}}}
        with (
            mock.patch.object(ciel_runtime, "last_launch_runtime", return_value="codex"),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "launch_codex", return_value=0) as launch_codex,
            mock.patch.object(ciel_runtime, "launch_claude") as launch_claude,
        ):
            rc = ciel_runtime.run_cli(["resume"])

        self.assertEqual(0, rc)
        launch_codex.assert_called_once_with(["resume"])
        launch_claude.assert_not_called()

    def test_launch_codex_skips_prelaunch_menu_for_resume_command(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": False, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0) as prelaunch,
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["resume"])

        self.assertEqual(0, rc)
        prelaunch.assert_called_once_with(["resume"], skip_menu=True, force_menu=False)
        # The version probe is real here; ignore only the provider's own session overrides.
        cmd = captured["cmd"]
        clean = []
        i = 0
        while i < len(cmd):
            if cmd[i] == "-c" and i + 1 < len(cmd) and cmd[i + 1].startswith((
                "features.tui_extensions_statusline=", "mcp_servers.ciel-runtime-statusline.", "tui.status_line_provider=")):
                i += 2
            else:
                clean.append(cmd[i])
                i += 1
        self.assertEqual(["codex", "--yolo", "-c", "mcp_servers.duckduckgo.enabled=false", "-c", "mcp_servers.web_fetch.enabled=false", "resume"], clean)
        self.assertTrue(captured["wake_for_llm_delivery"])

    def test_launch_codex_builds_command_with_router_provider(self):
        cfg = {"providers": {"ollama": {"current_model": "qwen3", "base_url": "http://localhost:11434"}}}
        pcfg = cfg["providers"]["ollama"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            captured["synthetic_enter_bytes"] = kwargs.get("synthetic_enter_bytes")
            captured["normalize_bare_cr_for_synthetic_enter"] = kwargs.get("normalize_bare_cr_for_synthetic_enter")
            captured["channel_wake_submit_retries"] = kwargs.get("channel_wake_submit_retries")
            captured["channel_wake_confirm_submit"] = kwargs.get("channel_wake_confirm_submit")
            captured["channel_wake_bracketed_paste"] = kwargs.get("channel_wake_bracketed_paste")
            captured["channel_wake_display_body"] = kwargs.get("channel_wake_display_body")
            captured["channel_wake_submit_delay_seconds"] = kwargs.get("channel_wake_submit_delay_seconds")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("ollama", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "ensure_model_cache_for_launch"),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex") as install_codex,
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex") as codex_update,
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "current_alias", return_value="ciel-runtime-ollama-qwen3"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["--no-alt-screen"], skip_menu=True)

        self.assertEqual(0, rc)
        install_codex.assert_called_once_with()
        codex_update.assert_called_once_with("codex", enabled=True)
        self.assertTrue(captured["manage_router"])
        self.assertEqual("codex", captured["cmd"][0])
        self.assertEqual("--yolo", captured["cmd"][1])
        self.assertIn("model_provider=\"ciel-runtime\"", captured["cmd"])
        self.assertIn("-m", captured["cmd"])
        self.assertIn("ciel-runtime-ollama-qwen3", captured["cmd"])
        self.assertIn("--no-alt-screen", captured["cmd"])
        self.assertEqual("ciel-runtime-router-local-key", captured["env"]["CIEL_RUNTIME_CODEX_API_KEY"])
        self.assertTrue(captured["wake_for_llm_delivery"])
        self.assertTrue(captured["channel_wake_bracketed_paste"])
        # Windows types only the [ciel-wake] block; the router supplies the body.
        self.assertEqual(os.name != "nt", captured["channel_wake_display_body"])
        self.assertEqual(0.25, captured["channel_wake_submit_delay_seconds"])

    def test_launch_codex_keeps_native_mcp_and_starts_channel_sse(self):
        cfg = {
            "web_backend": {"enabled": True},
            "providers": {
                "ollama": {
                    "current_model": "qwen3",
                    "base_url": "http://localhost:11434",
                }
            },
        }
        pcfg = cfg["providers"]["ollama"]
        codex_mcp_config = Path("codex-mcp.json")
        compat_args = [
            "-c",
            'mcp_servers.ai-net.url="http://127.0.0.1:8800/ca/codex-mcp/ai-net"',
        ]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            return 0

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"))
            stack.enter_context(mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"))
            stack.enter_context(mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0))
            stack.enter_context(mock.patch.object(ciel_runtime, "load_config", return_value=cfg))
            stack.enter_context(mock.patch.object(ciel_runtime, "get_current_provider", return_value=("ollama", pcfg)))
            stack.enter_context(mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]))
            stack.enter_context(mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"))
            stack.enter_context(mock.patch.object(ciel_runtime, "write_codex_mcp_config_for_channel_discovery", return_value=codex_mcp_config))
            compat = stack.enter_context(mock.patch.object(ciel_runtime, "codex_mcp_native_http_compat_args", return_value=compat_args))
            channel_owned = stack.enter_context(mock.patch.object(ciel_runtime, "codex_channel_capable_mcp_server_names", return_value=["ai-net"]))
            terminate_clients = stack.enter_context(mock.patch.object(ciel_runtime, "terminate_existing_router_clients_for_launch", return_value=False))
            start_sse = stack.enter_context(mock.patch.object(ciel_runtime, "start_codex_mcp_channel_sse_for_launch", return_value=[]))
            stack.enter_context(mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True))
            stack.enter_context(mock.patch.object(ciel_runtime, "ensure_model_cache_for_launch"))
            stack.enter_context(mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"))
            stack.enter_context(mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"))
            stack.enter_context(mock.patch.object(ciel_runtime, "find_executable", return_value="codex"))
            stack.enter_context(mock.patch.object(ciel_runtime, "current_alias", return_value="ciel-runtime-ollama-qwen3"))
            stack.enter_context(mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]))
            stack.enter_context(mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"))
            stack.enter_context(mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime))
            stack.enter_context(mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call))
            rc = ciel_runtime.launch_codex(["exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertIn('mcp_servers.ai-net.url="http://127.0.0.1:8800/ca/codex-mcp/ai-net"', captured["cmd"])
        self.assertNotIn("mcp_servers.ai-net.enabled=false", captured["cmd"])
        self.assertNotIn("mcp_servers.ai-net.type=null", captured["cmd"])
        self.assertFalse(any("ciel-runtime-proxy" in str(arg) for arg in captured["cmd"]))
        channel_owned.assert_called_once_with(cfg, codex_mcp_config)
        compat.assert_called_once_with(
            codex_mcp_config,
            split_http_proxy=False,
            channel_owned_server_names=["ai-net"],
            include_builtin_channel=True,
        )
        self.terminate_existing_codex_processes_for_launch.assert_called_once()
        terminate_clients.assert_called_once_with("codex_prelaunch_active_clients", quiet=True)
        start_sse.assert_called_once_with(cfg, codex_mcp_config, allowed_server_names=["ai-net"])

    def test_launch_codex_native_uses_plain_codex_command(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": False, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            captured["synthetic_enter_bytes"] = kwargs.get("synthetic_enter_bytes")
            captured["normalize_bare_cr_for_synthetic_enter"] = kwargs.get("normalize_bare_cr_for_synthetic_enter")
            captured["channel_wake_submit_retries"] = kwargs.get("channel_wake_submit_retries")
            captured["channel_wake_confirm_submit"] = kwargs.get("channel_wake_confirm_submit")
            captured["channel_wake_bracketed_paste"] = kwargs.get("channel_wake_bracketed_paste")
            captured["channel_wake_submit_delay_seconds"] = kwargs.get("channel_wake_submit_delay_seconds")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "terminate_existing_router_clients_for_launch") as terminate_clients,
            mock.patch.object(ciel_runtime, "start_router_if_needed") as start_router,
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertFalse(captured["manage_router"])
        start_router.assert_not_called()
        terminate_clients.assert_not_called()
        self.assertEqual(["codex", "--yolo", "-c", "mcp_servers.duckduckgo.enabled=false", "-c", "mcp_servers.web_fetch.enabled=false", "exec", "hello"], captured["cmd"])
        self.assertNotIn("CIEL_RUNTIME_CODEX_API_KEY", captured["env"])
        self.assertTrue(captured["wake_for_llm_delivery"])
        self.assertEqual(4, captured["channel_wake_submit_retries"])
        self.assertTrue(captured["channel_wake_confirm_submit"])
        self.assertTrue(captured["channel_wake_bracketed_paste"])
        self.assertEqual(0.25, captured["channel_wake_submit_delay_seconds"])

    def test_launch_codex_routed_uses_native_auth_router_provider(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            captured["synthetic_enter_bytes"] = kwargs.get("synthetic_enter_bytes")
            captured["normalize_bare_cr_for_synthetic_enter"] = kwargs.get("normalize_bare_cr_for_synthetic_enter")
            captured["channel_wake_submit_retries"] = kwargs.get("channel_wake_submit_retries")
            captured["channel_wake_confirm_submit"] = kwargs.get("channel_wake_confirm_submit")
            captured["channel_wake_bracketed_paste"] = kwargs.get("channel_wake_bracketed_paste")
            captured["channel_wake_submit_delay_seconds"] = kwargs.get("channel_wake_submit_delay_seconds")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "terminate_existing_router_clients_for_launch") as terminate_clients,
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertTrue(captured["manage_router"])
        terminate_clients.assert_called_once_with("codex_prelaunch_active_clients", quiet=True)
        self.assertEqual(["codex", "--yolo"], captured["cmd"][:2])
        self.assertIn("model_provider=\"ciel-runtime-codex\"", captured["cmd"])
        self.assertIn(f"model_providers.ciel-runtime-codex.base_url=\"{ciel_runtime.ROUTER_BASE}/backend-api/codex\"", captured["cmd"])
        self.assertIn("model_providers.ciel-runtime-codex.requires_openai_auth=true", captured["cmd"])
        self.assertIn("model_providers.ciel-runtime-codex.supports_websockets=false", captured["cmd"])
        self.assertIn("mcp_servers.duckduckgo.enabled=false", captured["cmd"])
        self.assertIn("mcp_servers.web_fetch.enabled=false", captured["cmd"])
        self.assertNotIn("CIEL_RUNTIME_CODEX_API_KEY", captured["env"])
        self.assertNotIn("-m", captured["cmd"])
        self.assertTrue(captured["wake_for_llm_delivery"])
        self.assertEqual(b"\r", captured["synthetic_enter_bytes"])
        self.assertFalse(captured["normalize_bare_cr_for_synthetic_enter"])
        self.assertEqual(4, captured["channel_wake_submit_retries"])
        self.assertTrue(captured["channel_wake_confirm_submit"])
        self.assertTrue(captured["channel_wake_bracketed_paste"])
        self.assertEqual(0.25, captured["channel_wake_submit_delay_seconds"])

    def test_launch_codex_routed_passes_configured_current_model(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": "gpt-5.1-codex"}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertIn("-m", captured["cmd"])
        self.assertIn("gpt-5.1-codex", captured["cmd"])

    def test_launch_codex_routed_respects_explicit_model_passthrough(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": "gpt-5.1-codex"}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["--model", "gpt-explicit", "exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertNotIn("gpt-5.1-codex", captured["cmd"])
        self.assertIn("gpt-explicit", captured["cmd"])

    def test_launch_codex_app_server_routed_uses_native_auth_router_provider(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, pid_path=None):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["pid_path"] = pid_path
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_app_server_default_listen_url", return_value="ws://127.0.0.1:8899"),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_child_pid_record", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex_app_server([], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertTrue(captured["manage_router"])
        self.assertEqual(["codex", "app-server"], captured["cmd"][:2])
        self.assertIn("model_provider=\"ciel-runtime-codex\"", captured["cmd"])
        self.assertIn(f"model_providers.ciel-runtime-codex.base_url=\"{ciel_runtime.ROUTER_BASE}/backend-api/codex\"", captured["cmd"])
        self.assertIn("model_providers.ciel-runtime-codex.requires_openai_auth=true", captured["cmd"])
        self.assertIn("--listen", captured["cmd"])
        self.assertIn("mcp_servers.duckduckgo.enabled=false", captured["cmd"])
        self.assertIn("mcp_servers.web_fetch.enabled=false", captured["cmd"])
        self.assertIn("ws://127.0.0.1:8899", captured["cmd"])
        self.assertNotIn("CIEL_RUNTIME_CODEX_API_KEY", captured["env"])
        self.assertIn("app-server", str(captured["pid_path"]))

    def test_launch_codex_app_server_routes_channel_owned_mcp_through_split_proxy(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        codex_mcp_config = Path("codex-mcp.json")
        compat_args = [
            "-c",
            'mcp_servers.ai-net.url="http://127.0.0.1:8800/ca/codex-mcp/ai-net"',
        ]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, pid_path=None):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["pid_path"] = pid_path
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "write_codex_mcp_config_for_channel_discovery", return_value=codex_mcp_config),
            mock.patch.object(ciel_runtime, "codex_channel_capable_mcp_server_names", return_value=["ai-net"]) as channel_owned,
            mock.patch.object(ciel_runtime, "codex_mcp_native_http_compat_args", return_value=compat_args) as compat,
            mock.patch.object(ciel_runtime, "start_codex_mcp_channel_sse_for_launch", return_value=[]) as start_sse,
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_app_server_default_listen_url", return_value="ws://127.0.0.1:8899"),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_child_pid_record", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex_app_server([], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertIn('mcp_servers.ai-net.url="http://127.0.0.1:8800/ca/codex-mcp/ai-net"', captured["cmd"])
        self.assertNotIn("mcp_servers.ai-net.enabled=false", captured["cmd"])
        self.assertNotIn("mcp_servers.ai-net.type=null", captured["cmd"])
        channel_owned.assert_called_once_with(cfg, codex_mcp_config)
        compat.assert_called_once_with(
            codex_mcp_config,
            split_http_proxy=False,
            channel_owned_server_names=["ai-net"],
            include_builtin_channel=False,
        )
        start_sse.assert_called_once_with(cfg, codex_mcp_config, allowed_server_names=["ai-net"])

    def test_launch_codex_app_server_routed_passes_configured_current_model(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": "gpt-5.1-codex"}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, pid_path=None):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["pid_path"] = pid_path
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_app_server_default_listen_url", return_value="ws://127.0.0.1:8899"),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_child_pid_record", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex_app_server([], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertIn("-c", captured["cmd"])
        self.assertIn('model="gpt-5.1-codex"', captured["cmd"])
        self.assertIn("app-server", str(captured["pid_path"]))

    def test_launch_codex_app_server_builds_router_provider_for_zai(self):
        cfg = {
            "current_provider": "zai",
            "providers": {
                "zai": {
                    "route_through_router": True,
                    "base_url": "https://api.z.ai/api/anthropic",
                    "api_key": "sk-zai-test",
                    "current_model": "glm-5.2",
                }
            },
        }
        pcfg = cfg["providers"]["zai"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, pid_path=None):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["pid_path"] = pid_path
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("zai", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "ensure_model_cache_for_launch"),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_app_server_default_listen_url", return_value="ws://127.0.0.1:8899"),
            mock.patch.object(ciel_runtime, "current_alias", return_value="ciel-runtime-zai-glm-5.2[1m]"),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_child_pid_record", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex_app_server([], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertTrue(captured["manage_router"])
        self.assertEqual(["codex", "app-server"], captured["cmd"][:2])
        self.assertIn("model_provider=\"ciel-runtime\"", captured["cmd"])
        self.assertIn(f"model_providers.ciel-runtime.base_url=\"{ciel_runtime.ROUTER_BASE}/v1\"", captured["cmd"])
        self.assertIn("model_providers.ciel-runtime.wire_api=\"responses\"", captured["cmd"])
        self.assertNotIn("mcp_servers.duckduckgo.enabled=false", captured["cmd"])
        self.assertNotIn("mcp_servers.web_fetch.enabled=false", captured["cmd"])
        self.assertIn("-c", captured["cmd"])
        self.assertIn('model="ciel-runtime-zai-glm-5.2[1m]"', captured["cmd"])
        self.assertEqual("ciel-runtime-router-local-key", captured["env"]["CIEL_RUNTIME_CODEX_API_KEY"])
        self.assertIn("app-server", str(captured["pid_path"]))

    def test_launch_codex_app_server_native_uses_plain_provider_and_default_listen(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": False, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, pid_path=None):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["pid_path"] = pid_path
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed") as start_router,
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_app_server_default_listen_url", return_value="ws://127.0.0.1:8899"),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_child_pid_record", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex_app_server([], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertFalse(captured["manage_router"])
        start_router.assert_not_called()
        self.assertEqual(["codex", "app-server", "-c", "mcp_servers.duckduckgo.enabled=false", "-c", "mcp_servers.web_fetch.enabled=false", "--listen", "ws://127.0.0.1:8899"], captured["cmd"])
        self.assertNotIn("CIEL_RUNTIME_CODEX_API_KEY", captured["env"])
        self.assertIn("app-server", str(captured["pid_path"]))

    def test_launch_codex_maps_routed_continue_to_latest_cwd_session_id(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": True, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed", return_value=True),
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "select_codex_resume_session", return_value="native-session-1") as picker,
            mock.patch.object(ciel_runtime, "_set_channel_transcript_scope") as set_transcript_scope,
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
            mock.patch("builtins.print"),
        ):
            rc = ciel_runtime.launch_codex(["--continue"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertTrue(captured["manage_router"])
        self.assertIn("--yolo", captured["cmd"])
        self.assertNotIn("--continue", captured["cmd"])
        self.assertIn("resume", captured["cmd"])
        self.assertNotIn("--last", captured["cmd"])
        self.assertIn("native-session-1", captured["cmd"])
        picker.assert_called_once()
        self.assertTrue(picker.call_args.kwargs["select_latest"])
        self.assertEqual(Path.cwd(), picker.call_args.kwargs["cwd"])
        self.assertLess(
            captured["cmd"].index("resume"),
            captured["cmd"].index("native-session-1"),
        )
        self.assertTrue(captured["wake_for_llm_delivery"])
        set_transcript_scope.assert_called_once()
        self.assertEqual(
            "native-session-1",
            set_transcript_scope.call_args.kwargs["session_id"],
        )

    def test_codex_resume_picker_preserves_native_codex_behavior(self):
        args, notes = ciel_runtime.codex_passthrough_args_for_launch(["resume"])
        self.assertEqual(["resume"], args)
        self.assertEqual([], notes)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["--resume"])
        self.assertEqual(["resume"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["resume", "--include-non-interactive"])
        self.assertEqual(["resume", "--include-non-interactive"], args)

    def test_codex_resume_explicit_selection_is_preserved(self):
        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["resume", "--last"])
        self.assertEqual(["resume", "--last"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["resume", "--all"])
        self.assertEqual(["resume", "--all"], args)

        args, _ = ciel_runtime.codex_passthrough_args_for_launch(["resume", "session-1"])
        self.assertEqual(["resume", "session-1"], args)

    def test_codex_resume_picker_detection_and_session_id_insertion(self):
        self.assertTrue(ciel_runtime.codex_resume_picker_requested(["resume"]))
        self.assertTrue(ciel_runtime.codex_resume_picker_requested(["resume", "--all"]))
        self.assertFalse(ciel_runtime.codex_resume_picker_requested(["resume", "--last"]))
        self.assertFalse(ciel_runtime.codex_resume_picker_requested(["resume", "session-1"]))
        self.assertEqual(
            ["resume", "session-1", "--include-non-interactive"],
            ciel_runtime.codex_resume_with_session_id(["resume", "--include-non-interactive"], "session-1"),
        )

    def test_codex_local_resume_sessions_include_other_providers(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            codex_home = Path(tmp)
            session_cwd = (codex_home / "work" / "a").resolve()
            stored_session_cwd = str(session_cwd)
            if os.name == "nt":
                stored_session_cwd = "\\\\?\\" + stored_session_cwd
            database = codex_home / "state_5.sqlite"
            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    """
                    CREATE TABLE threads (
                        id TEXT PRIMARY KEY, title TEXT, first_user_message TEXT, cwd TEXT,
                        model_provider TEXT, updated_at INTEGER, updated_at_ms INTEGER,
                        recency_at_ms INTEGER, archived INTEGER, source TEXT
                    )
                    """
                )
                connection.executemany(
                    "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 'cli')",
                    [
                        ("openai-session", "Native session", "", stored_session_cwd, "openai", 1, 1000, 1000),
                        ("routed-session", "Routed session", "", "C:/work/b", "ciel-runtime-codex", 2, 2000, 2000),
                    ],
                )
                connection.commit()
            finally:
                connection.close()

            sessions = ciel_runtime.codex_local_resume_sessions({"CODEX_HOME": str(codex_home)})
            scoped_sessions = ciel_runtime.codex_local_resume_sessions(
                {"CODEX_HOME": str(codex_home)},
                session_cwd=session_cwd,
            )

        self.assertEqual(["routed-session", "openai-session"], [session["id"] for session in sessions])
        self.assertEqual(["ciel-runtime-codex", "openai"], [session["model_provider"] for session in sessions])
        self.assertEqual(["openai-session"], [session["id"] for session in scoped_sessions])

    def test_codex_sqlite_home_matches_codex_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex-home"
            codex_home.mkdir()
            configured_home = root / "configured-state"
            (codex_home / "config.toml").write_text(
                f"sqlite_home = {json.dumps(str(configured_home))}\n",
                encoding="utf-8",
            )
            env = {
                "CODEX_HOME": str(codex_home),
                "CODEX_SQLITE_HOME": str(root / "environment-state"),
            }

            resolved = ciel_runtime.codex_sqlite_home_for_launch([], env=env, cwd=root)

        self.assertEqual(configured_home, resolved)

    def test_codex_sqlite_home_uses_relative_environment_path_from_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            codex_home = root / "codex-home"
            codex_home.mkdir()
            resolved = ciel_runtime.codex_sqlite_home_for_launch(
                [],
                env={"CODEX_HOME": str(codex_home), "CODEX_SQLITE_HOME": "relative-state"},
                cwd=root,
            )

        self.assertEqual(root / "relative-state", resolved)

    def test_launch_codex_does_not_duplicate_explicit_yolo_flag(self):
        cfg = {"current_provider": "codex", "providers": {"codex": {"route_through_router": False, "base_url": "https://api.openai.com", "current_model": ""}}}
        pcfg = cfg["providers"]["codex"]
        captured = {}

        def run_with_router_lifetime(runner, manage_router):
            captured["manage_router"] = manage_router
            return runner()

        def subprocess_call(cmd, env, **kwargs):
            captured["cmd"] = cmd
            captured["env"] = env
            captured["wake_for_llm_delivery"] = kwargs.get("wake_for_llm_delivery")
            return 0

        with (
            mock.patch.object(ciel_runtime, "warn_if_multiple_ciel_runtime_installs"),
            mock.patch.object(ciel_runtime, "run_ciel_runtime_update_check"),
            mock.patch.object(ciel_runtime, "run_prelaunch_menu", return_value=0),
            mock.patch.object(ciel_runtime, "load_config", return_value=cfg),
            mock.patch.object(ciel_runtime, "get_current_provider", return_value=("codex", pcfg)),
            mock.patch.object(ciel_runtime, "launch_readiness_errors", return_value=[]),
            mock.patch.object(ciel_runtime, "cleanup_managed_services_for_provider"),
            mock.patch.object(ciel_runtime, "start_router_if_needed") as start_router,
            mock.patch.object(ciel_runtime, "install_codex_if_missing", return_value="codex"),
            mock.patch.object(ciel_runtime, "run_codex_update_check", return_value="codex"),
            mock.patch.object(ciel_runtime, "find_executable", return_value="codex"),
            mock.patch.object(ciel_runtime, "codex_alternate_screen_compat_args", return_value=[]),
            mock.patch.object(ciel_runtime, "record_launch_state_for_cwd"),
            mock.patch.object(ciel_runtime, "run_with_router_lifetime", side_effect=run_with_router_lifetime),
            mock.patch.object(ciel_runtime, "subprocess_call_with_channel_wake_proxy", side_effect=subprocess_call),
        ):
            rc = ciel_runtime.launch_codex(["--yolo", "exec", "hello"], skip_menu=True)

        self.assertEqual(0, rc)
        self.assertFalse(captured["manage_router"])
        start_router.assert_not_called()
        self.assertEqual(["codex", "-c", "mcp_servers.duckduckgo.enabled=false", "-c", "mcp_servers.web_fetch.enabled=false", "--yolo", "exec", "hello"], captured["cmd"])
        self.assertTrue(captured["wake_for_llm_delivery"])

    def test_terminate_tracked_codex_processes_kills_recorded_child(self):
        with tempfile.TemporaryDirectory() as td:
            process_dir = Path(td) / "codex-processes"
            process_dir.mkdir()
            record = process_dir / "100-client.json"
            record.write_text(json.dumps({"pid": 12345, "cmd": ["codex", "--yolo"]}), encoding="utf-8")

            with (
                mock.patch.object(ciel_runtime, "CODEX_PROCESS_DIR", process_dir),
                mock.patch.object(ciel_runtime, "pid_is_running", return_value=True),
                mock.patch.object(ciel_runtime, "_process_command_line", return_value="/usr/bin/node /usr/bin/codex --yolo"),
                mock.patch.object(ciel_runtime, "_process_environ_contains", return_value=False),
                mock.patch.object(ciel_runtime, "terminate_pid_tree", return_value=True) as terminate_tree,
            ):
                stopped = ciel_runtime.terminate_tracked_codex_processes("test", quiet=True)
            record_exists_after = record.exists()

        self.assertTrue(stopped)
        terminate_tree.assert_called_once_with(12345, "previous Codex", quiet=True)
        self.assertFalse(record_exists_after)

    def test_codex_process_match_includes_app_server_without_yolo(self):
        with mock.patch.object(ciel_runtime, "_process_environ_contains", return_value=False):
            self.assertTrue(
                ciel_runtime._looks_like_ciel_managed_codex_process(
                    12345,
                    "/home/user/.npm-global/bin/codex app-server --listen ws://127.0.0.1:8899",
                )
            )

    def test_child_pid_record_wrapper_terminates_child_on_interrupt(self):
        class FakeProc:
            pid = 23456

            def wait(self, timeout=None):
                if timeout is None:
                    raise KeyboardInterrupt
                return 0

            def poll(self):
                return None

            def kill(self):
                return None

        with tempfile.TemporaryDirectory() as td:
            record = Path(td) / "codex-processes" / "23456-client.json"
            fake_proc = FakeProc()

            with (
                mock.patch.object(ciel_runtime.subprocess, "Popen", return_value=fake_proc),
                mock.patch.object(ciel_runtime, "terminate_pid_tree", return_value=True) as terminate_tree,
            ):
                with self.assertRaises(KeyboardInterrupt):
                    ciel_runtime.subprocess_call_with_child_pid_record(["codex", "--yolo"], {}, record)
            record_exists_after = record.exists()

        terminate_tree.assert_called_once_with(23456, "current Codex", quiet=True)
        self.assertFalse(record_exists_after)

    def test_codex_mcp_config_writer_normalizes_http_servers_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            codex_home.mkdir()
            config = codex_home / "config.toml"
            config.write_text(
                """
[mcp_servers.ai-net]
url = "http://example.test/mcp"
bearer_token_env_var = "AINET_API_KEY"

[mcp_servers.local-stdio]
command = "python3"
args = ["server.py"]
""",
                encoding="utf-8",
            )
            generated = root / "codex-mcp.json"

            with (
                mock.patch.object(ciel_runtime, "CONFIG_DIR", root),
                mock.patch.object(ciel_runtime, "CODEX_MCP_CONFIG", generated),
            ):
                written = ciel_runtime.write_codex_mcp_config_for_channel_discovery(
                    [],
                    env={"CODEX_HOME": str(codex_home)},
                    cwd=root,
                )

            self.assertEqual(generated, written)
            data = json.loads(generated.read_text(encoding="utf-8"))
            self.assertEqual(["ai-net"], sorted(data["mcpServers"]))
            self.assertEqual("http", data["mcpServers"]["ai-net"]["type"])
            self.assertEqual("AINET_API_KEY", data["mcpServers"]["ai-net"]["bearer_token_env_var"])

    def test_codex_mcp_config_writer_preserves_codex_http_headers_for_channel_worker(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                """
[mcp_servers.ai-net]
url = "http://example.test/mcp"

[mcp_servers.ai-net.http_headers]
Authorization = "Bearer session-token"
X-Tenant = "samuel"
""",
                encoding="utf-8",
            )
            generated = root / "codex-mcp.json"

            with (
                mock.patch.object(ciel_runtime, "CONFIG_DIR", root),
                mock.patch.object(ciel_runtime, "CODEX_MCP_CONFIG", generated),
            ):
                written = ciel_runtime.write_codex_mcp_config_for_channel_discovery(
                    [],
                    env={"CODEX_HOME": str(codex_home)},
                    cwd=root,
                )

            self.assertEqual(generated, written)
            server = json.loads(generated.read_text(encoding="utf-8"))["mcpServers"]["ai-net"]
            self.assertEqual(
                {"Authorization": "Bearer session-token", "X-Tenant": "samuel"},
                server["headers"],
            )
            self.assertNotIn("http_headers", server)
            discovered = ciel_runtime._read_mcp_sse_servers_from_json(
                generated,
                root,
            )
            self.assertEqual(1, len(discovered))
            self.assertEqual(server["headers"], discovered[0]["headers"])

    def test_codex_mcp_restore_unwraps_managed_proxy_without_restoring_internal_channel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            config_dir = root / "ciel"
            wrapped = config_dir / "mcp-proxy-servers" / "alpaca.json"
            wrapped.parent.mkdir(parents=True)
            wrapped.write_text(
                json.dumps(
                    {
                        "command": "uvx",
                        "args": ["alpaca-mcp-server"],
                        "env": {"ALPACA_API_KEY": "secret"},
                    }
                ),
                encoding="utf-8",
            )
            proxy = config_dir / "mcp-proxy.json"
            proxy.write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "alpaca": {
                                "command": "python3",
                                "args": [
                                    "ciel_runtime.py",
                                    "mcp-proxy",
                                    "--server-name",
                                    "alpaca",
                                    "--server-config",
                                    str(wrapped),
                                ],
                            },
                            "ciel-runtime-router": {
                                "type": "sse",
                                "url": "http://127.0.0.1/internal",
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            with (
                mock.patch.object(ciel_runtime, "MCP_PROXY_CONFIG", proxy),
                mock.patch.object(
                    ciel_runtime, "WEB_TOOLS_MCP_CONFIG", config_dir / "missing.json"
                ),
            ):
                self.restore_patcher.stop()
                restored = ciel_runtime.restore_codex_mcp_config_from_managed(
                    [], env={"CODEX_HOME": str(codex_home)}, cwd=root
                )

            parsed = __import__("tomllib").loads(
                (codex_home / "config.toml").read_text(encoding="utf-8")
            )

            self.assertEqual(["alpaca"], restored)
            self.assertEqual("uvx", parsed["mcp_servers"]["alpaca"]["command"])
            self.assertNotIn("ciel-runtime-router", parsed["mcp_servers"])

    def test_codex_mcp_native_http_compat_args_can_route_http_through_split_proxy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            codex_home.mkdir()
            config = codex_home / "config.toml"
            config.write_text(
                """
[mcp_servers.ai-net]
type = "http"
url = "http://example.test/mcp"
bearer_token_env_var = "AINET_API_KEY"
""",
                encoding="utf-8",
            )
            generated = root / "codex-mcp.json"

            with (
                mock.patch.object(ciel_runtime, "CONFIG_DIR", root),
                mock.patch.object(ciel_runtime, "CODEX_MCP_CONFIG", generated),
                mock.patch.object(ciel_runtime, "cached_channel_capable_server_names", return_value=[]),
            ):
                codex_mcp_config = ciel_runtime.write_codex_mcp_config_for_channel_discovery(
                    [],
                    env={"CODEX_HOME": str(codex_home)},
                    cwd=root,
                )
                args = ciel_runtime.codex_mcp_native_http_compat_args(codex_mcp_config)

            self.assertNotIn("mcp_servers.ai-net.type=null", args)
            self.assertNotIn("mcp_servers.ai-net.enabled=false", args)
            self.assertFalse(any("ciel-runtime-proxy" in str(arg) for arg in args))

            with mock.patch.object(ciel_runtime, "ROUTER_BASE", "http://127.0.0.1:8800"):
                split_args = ciel_runtime.codex_mcp_native_http_compat_args(codex_mcp_config, split_http_proxy=True)

            self.assertNotIn("mcp_servers.ai-net.type=null", split_args)
            self.assertIn('mcp_servers.ai-net.url="http://127.0.0.1:8800/ca/codex-mcp/ai-net"', split_args)
            self.assertNotIn("mcp_servers.ai-net.enabled=false", split_args)
            self.assertFalse(any("ciel-runtime-proxy" in str(arg) for arg in split_args))

    def test_codex_mcp_native_http_compat_does_not_null_implicit_oauth_type(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            codex_home.mkdir()
            config = codex_home / "config.toml"
            config.write_text(
                """
[mcp_servers.supabase]
url = "https://mcp.supabase.com/mcp"

[mcp_servers.supabase.env_http_headers]
Authorization = "SUPABASE_MCP_AUTHORIZATION"
""",
                encoding="utf-8",
            )
            generated = root / "codex-mcp.json"

            with (
                mock.patch.object(ciel_runtime, "CONFIG_DIR", root),
                mock.patch.object(ciel_runtime, "CODEX_MCP_CONFIG", generated),
            ):
                codex_mcp_config = ciel_runtime.write_codex_mcp_config_for_channel_discovery(
                    [],
                    env={"CODEX_HOME": str(codex_home)},
                    cwd=root,
                )
                args = ciel_runtime.codex_mcp_native_http_compat_args(codex_mcp_config)

                with mock.patch.object(ciel_runtime, "ROUTER_BASE", "http://127.0.0.1:8800"):
                    split_args = ciel_runtime.codex_mcp_native_http_compat_args(codex_mcp_config, split_http_proxy=True)

        self.assertNotIn("mcp_servers.supabase.type=null", args)
        self.assertNotIn("mcp_servers.supabase.type=null", split_args)
        self.assertIn('mcp_servers.supabase.url="http://127.0.0.1:8800/ca/codex-mcp/supabase"', split_args)

    def test_codex_mcp_native_http_compat_routes_implicit_channel_owned_http_server_through_split_proxy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_home = root / ".codex"
            codex_home.mkdir()
            config = codex_home / "config.toml"
            config.write_text(
                """
[mcp_servers.ai-net]
url = "http://example.test/mcp"
bearer_token_env_var = "AINET_API_KEY"
""",
                encoding="utf-8",
            )
            generated = root / "codex-mcp.json"

            with (
                mock.patch.object(ciel_runtime, "CONFIG_DIR", root),
                mock.patch.object(ciel_runtime, "CODEX_MCP_CONFIG", generated),
            ):
                codex_mcp_config = ciel_runtime.write_codex_mcp_config_for_channel_discovery(
                    [],
                    env={"CODEX_HOME": str(codex_home)},
                    cwd=root,
                )
                args = ciel_runtime.codex_mcp_native_http_compat_args(
                    codex_mcp_config,
                    channel_owned_server_names=["ai-net"],
                )

        self.assertTrue(
            any(str(arg).startswith('mcp_servers.ai-net.url="http://127.0.0.1:') and str(arg).endswith('/ca/codex-mcp/ai-net"') for arg in args),
            args,
        )
        self.assertNotIn("mcp_servers.ai-net.enabled=false", args)
        self.assertNotIn("mcp_servers.ai-net.type=null", args)

    def test_codex_mcp_split_proxy_is_opt_in(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(ciel_runtime.codex_mcp_split_proxy_enabled())
        with mock.patch.dict("os.environ", {"CIEL_RUNTIME_CODEX_MCP_SPLIT_PROXY": "1"}, clear=True):
            self.assertTrue(ciel_runtime.codex_mcp_split_proxy_enabled())

    def test_codex_responses_import_session_short_circuits_before_upstream(self):
        handler = object()
        with tempfile.TemporaryDirectory() as td:
            transcript = Path(td) / "claude.jsonl"
            transcript.write_text(
                ciel_runtime.json.dumps(
                    {
                        "type": "user",
                        "message": {
                            "role": "user",
                            "content": [{"type": "text", "text": "claude task"}],
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            cfg = {
                "current_provider": "kimi",
                "providers": {
                    "kimi": {
                        "current_model": "kimi-for-coding",
                        "api_key": "sk-kimi-test",
                    }
                },
            }
            pcfg = cfg["providers"]["kimi"]
            body = {
                "model": "ciel-runtime-kimi-kimi-for-coding",
                "stream": False,
                "input": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": f"CIEL_RUNTIME_IMPORT_SESSION\n\nArguments: Claude {transcript}",
                            }
                        ],
                    }
                ],
            }

            with (
                mock.patch.object(ciel_runtime, "write_openai_responses_response") as write,
                mock.patch.object(ciel_runtime, "collect_provider_message_for_responses") as collect,
            ):
                ciel_runtime.handle_openai_responses_post(handler, cfg, "kimi", pcfg, body)  # type: ignore[arg-type]

        write.assert_called_once()
        collect.assert_not_called()
        message = write.call_args.args[1]
        self.assertIn("User: claude task", message["content"][0]["text"])

    def test_mcp_runtime_headers_resolve_bearer_token_env_var(self):
        with mock.patch.dict("os.environ", {"AINET_API_KEY": "token-123"}, clear=False):
            headers = ciel_runtime.mcp_server_runtime_headers({"bearer_token_env_var": "AINET_API_KEY"})

        self.assertEqual("Bearer token-123", headers["Authorization"])

    def test_codex_channel_sse_starts_only_capable_unowned_codex_servers(self):
        cfg = {"claude_code": {"channel_delivery": "llm", "channels": ["server:already-owned"]}}
        captured = {}

        def fake_auto_start(passthrough, extra_config_paths=None, allowed_server_names=None, include_default_paths=True):
            captured["passthrough"] = passthrough
            captured["extra"] = extra_config_paths
            captured["allowed"] = allowed_server_names
            captured["include_default_paths"] = include_default_paths
            return [{"name": "mcp-ai-net"}]

        with tempfile.TemporaryDirectory() as td:
            config = Path(td) / "codex-mcp.json"
            config.write_text(
                '{"mcpServers": {"ai-net": {"type": "http", "url": "http://example.test/mcp"}}}',
                encoding="utf-8",
            )
            with (
                mock.patch.object(ciel_runtime, "ensure_channel_probe_cache_for_launch") as ensure_probe,
                mock.patch.object(
                    ciel_runtime,
                    "cached_channel_probe_servers",
                    return_value=[
                        {"name": "ai-net", "capable": True, "source_path": str(config)},
                        {"name": "already-owned", "capable": True, "source_path": str(config)},
                        {"name": "ai-net-http", "capable": True, "source_path": str(Path(td) / ".mcp.json")},
                    ],
                ),
                mock.patch.object(ciel_runtime, "auto_start_sse_channels_from_mcp_configs", side_effect=fake_auto_start),
            ):
                started = ciel_runtime.start_codex_mcp_channel_sse_for_launch(cfg, config)

        self.assertEqual([{"name": "mcp-ai-net"}], started)
        ensure_probe.assert_called_once_with(cfg, [], extra_config_paths=[config])
        self.assertEqual([], captured["passthrough"])
        self.assertEqual([config], captured["extra"])
        self.assertEqual(["ai-net"], captured["allowed"])
        self.assertFalse(captured["include_default_paths"])

    def test_codex_channel_capable_names_filter_to_codex_mcp_config_source(self):
        cfg = {"claude_code": {"channel_delivery": "llm", "channels": []}}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            codex_config = root / "codex-mcp.json"
            default_mcp = root / ".mcp.json"
            codex_config.write_text(
                json.dumps({"mcpServers": {"ai-net": {"type": "http", "url": "http://example.test/mcp"}}}),
                encoding="utf-8",
            )
            default_mcp.write_text(
                json.dumps({"mcpServers": {"ai-net-http": {"type": "http", "url": "http://example.test/mcp"}}}),
                encoding="utf-8",
            )
            cache = {
                "servers": [
                    {
                        "name": "ai-net",
                        "capable": True,
                        "transport": "streamable-http",
                        "source_path": str(codex_config),
                        "url": "http://example.test/mcp",
                    },
                    {
                        "name": "ai-net-http",
                        "capable": True,
                        "transport": "streamable-http",
                        "source_path": str(default_mcp),
                        "url": "http://example.test/mcp",
                    },
                ]
            }

            with (
                mock.patch.object(ciel_runtime, "ensure_channel_probe_cache_for_launch"),
                mock.patch.object(ciel_runtime, "cached_channel_probe_servers", return_value=cache["servers"]),
            ):
                names = ciel_runtime.codex_channel_capable_mcp_server_names(cfg, codex_config)

        self.assertEqual(["ai-net"], names)

    def test_codex_backend_upstream_url_maps_local_backend_prefix(self):
        self.assertEqual(
            "https://chatgpt.com/backend-api/codex/responses",
            ciel_runtime.codex_backend_upstream_url("/backend-api/codex/responses"),
        )
        self.assertEqual(
            "https://chatgpt.com/backend-api/codex/models?client_version=0.142.2",
            ciel_runtime.codex_backend_upstream_url("/backend-api/codex/models", "client_version=0.142.2"),
        )
        self.assertEqual(
            "https://chatgpt.com/backend-api/codex/responses",
            ciel_runtime.codex_backend_upstream_url("/v1/responses"),
        )

    def test_codex_routed_headers_forward_native_codex_auth_headers(self):
        headers = ciel_runtime.codex_routed_upstream_headers(
            {"api_key": "sk-ignored"},
            {
                "authorization": "Bearer native-token",
                "ChatGPT-Account-ID": "account_1",
                "X-OpenAI-Fedramp": "true",
                "accept-encoding": "gzip",
                "host": "127.0.0.1:8800",
            },
        )

        self.assertEqual("Bearer native-token", headers["authorization"])
        self.assertEqual("account_1", headers["ChatGPT-Account-ID"])
        self.assertEqual("true", headers["X-OpenAI-Fedramp"])
        self.assertNotIn("accept-encoding", {key.lower(): value for key, value in headers.items()})
        self.assertNotIn("host", {key.lower(): value for key, value in headers.items()})

    def test_codex_routed_auth_error_explains_wrong_platform_endpoint(self):
        message = ciel_runtime.codex_routed_auth_error_message("invalid_request_error: Missing scopes: api.responses.write")

        self.assertIn("ChatGPT Codex backend", message)
        self.assertIn("/backend-api/codex", message)

    def test_codex_routed_retries_capacity_failure_before_output(self):
        capacity = (
            b"event: response.created\n"
            b'data: {"type":"response.created","response":{"id":"failed"}}\n\n'
            b"event: response.failed\n"
            b'data: {"type":"response.failed","response":{"error":{"code":"server_is_overloaded"}}}\n\n'
        )
        success = (
            b"event: response.created\n"
            b'data: {"type":"response.created","response":{"id":"ok"}}\n\n'
            b"event: response.output_text.delta\n"
            b'data: {"type":"response.output_text.delta","delta":"done"}\n\n'
        )
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})

        with (
            mock.patch.object(
                ciel_runtime,
                "provider_urlopen",
                side_effect=[FakeUpstreamResponse(capacity), FakeUpstreamResponse(success)],
            ) as urlopen,
            mock.patch.object(
                ciel_runtime,
                "codex_responses_body_with_channel_context",
                return_value=({"model": "gpt-test"}, {"model": "gpt-test"}),
            ),
            mock.patch.object(ciel_runtime.time, "sleep") as sleep,
        ):
            ciel_runtime.forward_codex_backend_json(
                handler,
                "codex",
                {},
                {"model": "gpt-test"},
                mutate_responses=True,
            )

        self.assertEqual(2, urlopen.call_count)
        sleep.assert_called_once_with(2.0)
        self.assertEqual(success, handler.wfile.getvalue())
        self.assertNotIn(b"server_is_overloaded", handler.wfile.getvalue())

    def test_codex_routed_does_not_retry_after_output_starts(self):
        payload = (
            b"event: response.created\n"
            b'data: {"type":"response.created","response":{"id":"partial"}}\n\n'
            b"event: response.output_text.delta\n"
            b'data: {"type":"response.output_text.delta","delta":"started"}\n\n'
            b"event: response.failed\n"
            b'data: {"type":"response.failed","response":{"error":{"code":"slow_down"}}}\n\n'
        )
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})

        with (
            mock.patch.object(ciel_runtime, "provider_urlopen", return_value=FakeUpstreamResponse(payload)) as urlopen,
            mock.patch.object(
                ciel_runtime,
                "codex_responses_body_with_channel_context",
                return_value=({"model": "gpt-test"}, {"model": "gpt-test"}),
            ),
            mock.patch.object(ciel_runtime.time, "sleep") as sleep,
        ):
            ciel_runtime.forward_codex_backend_json(
                handler,
                "codex",
                {},
                {"model": "gpt-test"},
                mutate_responses=True,
            )

        urlopen.assert_called_once()
        sleep.assert_not_called()
        self.assertEqual(payload, handler.wfile.getvalue())

    def _http_error(self, status, body, headers=None):
        import io
        import urllib.error

        return urllib.error.HTTPError(
            "https://chatgpt.com/backend-api/codex/responses", status, "error",
            dict(headers or {}), io.BytesIO(body),
        )

    def test_codex_routed_waits_out_high_demand_before_the_cli_sees_it(self):
        # Celly 2026-10-05: HTTP 500 "high demand" went straight to Codex, which
        # retried five times in seconds and failed the turn.
        high_demand = json.dumps({"error": {"message": "We’re currently experiencing high demand, which may cause temporary errors."}}).encode()
        success = (
            b"event: response.created\n"
            b'data: {"type":"response.created","response":{"id":"ok"}}\n\n'
        )
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})
        logs: list[tuple[str, str]] = []
        with (
            mock.patch.object(
                ciel_runtime,
                "provider_urlopen",
                side_effect=[self._http_error(500, high_demand), self._http_error(503, high_demand, {"retry-after": "7"}), FakeUpstreamResponse(success)],
            ) as urlopen,
            mock.patch.object(ciel_runtime, "codex_responses_body_with_channel_context", return_value=({"model": "gpt-test"}, {"model": "gpt-test"})),
            mock.patch.object(ciel_runtime, "router_log", side_effect=lambda level, message: logs.append((level, message))),
            mock.patch.object(ciel_runtime.time, "sleep") as sleep,
        ):
            ciel_runtime.forward_codex_backend_json(handler, "codex", {}, {"model": "gpt-test"}, mutate_responses=True)

        self.assertEqual(3, urlopen.call_count)
        self.assertEqual([mock.call(2.0), mock.call(7.0)], sleep.call_args_list)
        self.assertEqual(success, handler.wfile.getvalue())
        retries = [message for level, message in logs if "codex_overload_retry" in message]
        self.assertEqual(2, len(retries))
        self.assertIn("high demand", retries[0])

    def test_codex_routed_overload_error_says_what_was_retried(self):
        import urllib.error

        high_demand = json.dumps({"error": {"message": "We’re currently experiencing high demand."}}).encode()
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})
        logs: list[tuple[str, str]] = []
        with (
            mock.patch.dict("os.environ", {"CIEL_RUNTIME_CODEX_OVERLOAD_RETRY_SECONDS": "6"}),
            mock.patch.object(ciel_runtime, "provider_urlopen", side_effect=lambda *_a, **_k: (_ for _ in ()).throw(self._http_error(500, high_demand))) as urlopen,
            mock.patch.object(ciel_runtime, "codex_responses_body_with_channel_context", return_value=({"model": "gpt-test"}, {"model": "gpt-test"})),
            mock.patch.object(ciel_runtime, "router_log", side_effect=lambda level, message: logs.append((level, message))),
            mock.patch.object(ciel_runtime.time, "sleep") as sleep,
            self.assertRaises(urllib.error.HTTPError) as raised,
        ):
            ciel_runtime.forward_codex_backend_json(handler, "codex", {}, {"model": "gpt-test"}, mutate_responses=True)

        self.assertEqual([mock.call(2.0), mock.call(4.0)], sleep.call_args_list)  # 6 s budget
        self.assertEqual(3, urlopen.call_count)
        message = json.loads(raised.exception.read())["error"]["message"]
        self.assertIn("Ciel Runtime retried this request 2 time(s) over 6s", message)
        self.assertIn("high demand", message)
        self.assertTrue(any(level == "ERROR" and "codex_overload_exhausted" in text for level, text in logs))

    def test_codex_routed_usage_limit_is_not_retried(self):
        import urllib.error

        limit = json.dumps({"error": {"type": "usage_limit_reached", "message": "The usage limit has been reached"}}).encode()
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})
        with (
            mock.patch.object(ciel_runtime, "provider_urlopen", side_effect=[self._http_error(429, limit)]) as urlopen,
            mock.patch.object(ciel_runtime, "codex_responses_body_with_channel_context", return_value=({"model": "gpt-test"}, {"model": "gpt-test"})),
            mock.patch.object(ciel_runtime.time, "sleep") as sleep,
            self.assertRaises(urllib.error.HTTPError) as raised,
        ):
            ciel_runtime.forward_codex_backend_json(handler, "codex", {}, {"model": "gpt-test"}, mutate_responses=True)

        urlopen.assert_called_once()
        sleep.assert_not_called()
        self.assertEqual(limit, raised.exception.read())

    def test_codex_transport_and_overload_limits_from_env(self):
        with mock.patch.dict("os.environ", {}, clear=False):
            os.environ.pop("CIEL_RUNTIME_CODEX_TRANSPORT_RETRIES", None)
            os.environ.pop("CIEL_RUNTIME_CODEX_OVERLOAD_RETRY_SECONDS", None)
            self.assertEqual(4, ciel_runtime._CODEX_BACKEND_API.transport_retry_limit())
            self.assertEqual(60.0, ciel_runtime._CODEX_BACKEND_API.context().overload_budget_seconds())
        with mock.patch.dict("os.environ", {"CIEL_RUNTIME_CODEX_OVERLOAD_RETRY_SECONDS": "0"}):
            self.assertEqual(0.0, ciel_runtime._CODEX_BACKEND_API.context().overload_budget_seconds())

    def test_codex_capacity_retry_limit_is_bounded_and_tolerates_invalid_env(self):
        with mock.patch.dict("os.environ", {"CIEL_RUNTIME_CODEX_CAPACITY_RETRIES": "99"}):
            self.assertEqual(10, ciel_runtime.codex_capacity_retry_limit())
        with mock.patch.dict("os.environ", {"CIEL_RUNTIME_CODEX_CAPACITY_RETRIES": "invalid"}):
            self.assertEqual(3, ciel_runtime.codex_capacity_retry_limit())

    def test_codex_channel_projection_receives_repaired_reasoning_history(self):
        payload = (
            b"event: response.created\n"
            b'data: {"type":"response.created","response":{"id":"ok"}}\n\n'
        )
        handler = FakeSSEHandler()
        handler.path = "/backend-api/codex/responses"
        handler.headers = FakeRequestHeaders({"authorization": "Bearer native-token"})
        body = {
            "model": "gpt-test",
            "input": [
                {"type": "reasoning", "id": "msg_foreign", "summary": []},
                {
                    "type": "function_call",
                    "id": "msg_foreign_call",
                    "name": "shell_command",
                    "arguments": "{}",
                    "call_id": "call_preserved",
                },
                {
                    "type": "function_call_output",
                    "call_id": "call_preserved",
                    "output": "ok",
                },
                {
                    "type": "custom_tool_call",
                    "id": "msg_foreign_custom_call",
                    "name": "apply_patch",
                    "input": "patch",
                    "call_id": "call_custom_preserved",
                },
                {
                    "type": "custom_tool_call_output",
                    "id": "ctco_valid",
                    "call_id": "call_custom_preserved",
                    "output": "done",
                },
                {"type": "message", "role": "user", "content": "continue"},
            ],
        }

        def project(repaired):
            self.assertEqual(
                [
                    "function_call", "function_call_output",
                    "custom_tool_call", "custom_tool_call_output", "message",
                ],
                [item["type"] for item in repaired["input"]],
            )
            self.assertNotIn("id", repaired["input"][0])
            self.assertEqual("call_preserved", repaired["input"][0]["call_id"])
            self.assertEqual("call_preserved", repaired["input"][1]["call_id"])
            self.assertNotIn("id", repaired["input"][2])
            self.assertEqual("ctco_valid", repaired["input"][3]["id"])
            self.assertEqual("call_custom_preserved", repaired["input"][2]["call_id"])
            self.assertEqual("call_custom_preserved", repaired["input"][3]["call_id"])
            return repaired, None

        with (
            mock.patch.object(ciel_runtime, "provider_urlopen", return_value=FakeUpstreamResponse(payload)) as urlopen,
            mock.patch.object(
                ciel_runtime,
                "codex_responses_body_with_channel_context",
                side_effect=project,
            ),
        ):
            ciel_runtime.forward_codex_backend_json(
                handler,
                "codex",
                {},
                body,
                mutate_responses=True,
            )

        forwarded = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(
            [
                "function_call", "function_call_output",
                "custom_tool_call", "custom_tool_call_output", "message",
            ],
            [item["type"] for item in forwarded["input"]],
        )
        self.assertNotIn("msg_foreign", str(forwarded))

    def test_codex_responses_channel_context_appends_responses_input(self):
        body = {"model": "gpt-5.5", "input": "hello"}

        def inject_channel(anthropic_body):
            out = dict(anthropic_body)
            out["messages"] = [
                *anthropic_body["messages"],
                {"role": "user", "content": [{"type": "text", "text": "[channel] wake up"}]},
            ]
            out["metadata"] = {"ciel_runtime_channel_cursor_last_id": "7"}
            return out

        with (
            mock.patch.object(ciel_runtime, "body_with_pending_channel_messages", side_effect=inject_channel),
            mock.patch.object(ciel_runtime, "body_with_channel_tool_result_context", side_effect=lambda value: value),
        ):
            out, delivery = ciel_runtime.codex_responses_body_with_channel_context(body)

        self.assertEqual("7", delivery["metadata"]["ciel_runtime_channel_cursor_last_id"])
        self.assertEqual("hello", out["input"][0]["content"][0]["text"])
        self.assertEqual("[channel] wake up", out["input"][1]["content"][0]["text"])
        self.assertNotIn("metadata", out)

    def test_codex_responses_channel_context_strips_upstream_metadata(self):
        body = {"model": "gpt-5.5", "input": "hello", "metadata": {"client": "native"}}

        with (
            mock.patch.object(ciel_runtime, "body_with_pending_channel_messages", side_effect=lambda value: value),
            mock.patch.object(ciel_runtime, "body_with_channel_tool_result_context", side_effect=lambda value: value),
        ):
            out, delivery = ciel_runtime.codex_responses_body_with_channel_context(body)

        self.assertNotIn("metadata", out)
        self.assertNotIn("metadata", delivery)

    def test_headless_runtime_flag_launches_codex(self):
        with (
            mock.patch.object(
                ciel_runtime,
                "apply_headless_env_config",
                return_value=(True, None, None, None, False),
            ),
            mock.patch.object(ciel_runtime, "launch_codex", return_value=0) as launch_codex,
            mock.patch.object(ciel_runtime, "launch_claude") as launch_claude,
        ):
            rc = ciel_runtime.run_cli(["--ca-runtime", "codex", "--", "exec", "hello"])

        self.assertEqual(0, rc)
        launch_codex.assert_called_once_with(
            ["exec", "hello"],
            skip_menu=True,
            force_menu=False,
            update_check=True,
            self_update_check=True,
        )
        launch_claude.assert_not_called()

    def test_headless_last_runtime_uses_actual_workspace_launch_history(self):
        with (
            mock.patch.object(
                ciel_runtime,
                "apply_headless_env_config",
                return_value=(False, None, None, False, False),
            ),
            mock.patch.object(ciel_runtime, "last_launch_runtime", return_value="claude"),
            mock.patch.object(ciel_runtime, "launch_claude", return_value=0) as launch_claude,
            mock.patch.object(ciel_runtime, "launch_codex") as launch_codex,
        ):
            rc = ciel_runtime.run_cli(["--ca-runtime", "last", "--ca-no-self-update-check"])

        self.assertEqual(0, rc)
        launch_claude.assert_called_once_with(
            [],
            skip_menu=True,
            force_menu=False,
            web_search_override=None,
            update_check=True,
            self_update_check=False,
        )
        launch_codex.assert_not_called()


if __name__ == "__main__":
    unittest.main()
