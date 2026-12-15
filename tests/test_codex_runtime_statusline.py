"""Standalone tests for the Codex MCP provider and its session-only launch configuration."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from ciel_runtime_support import codex_runtime_statusline as provider
from ciel_runtime_support import codex_runtime_statusline_launch as launch


def snapshot(**thread_overrides):
    thread = {
        "id": "thread-one", "name": "first thread", "agent": {"state": "working"},
        "model": {"display_name": "stub-model", "id": "stub-id", "provider": "stub", "reasoning_level": "high"},
        "workspace": {"cwd": "/workspace/alpha"},
        "usage": {"context": {"context_window_size": 128000, "used_tokens": 32000, "used_percentage": 25}},
    }
    thread.update(thread_overrides)
    return {"app": {"cli_version": "0.177.4", "display_mode": "standard"}, "account": {},
            "config": {"statusline_items": ["model-with-reasoning", "current-dir", "thread-name"]}, "thread": thread}


def tree_labels(tree):
    return [child["children"][0] for child in tree["children"] if child["children"][0] != provider.SEPARATOR]


class ProviderTests(unittest.TestCase):
    def test_official_metadata_entrypoint_and_resource_envelope(self):
        tool = provider.respond("tools/list", {})["tools"][0]
        self.assertEqual([{"type": "statusline", "resourceUri": provider.RESOURCE_URI}],
                         tool["_meta"]["openai/ui"]["entrypoints"])
        self.assertEqual(provider.TOOL_NAME, tool["name"])
        with mock.patch.object(provider, "runtime_version", return_value="0.2.51-theta.20261215.abcdef"):
            result = provider.respond("resources/read", {"uri": provider.RESOURCE_URI,
                "_meta": {provider.STATE_META_KEY: snapshot()}})
        self.assertEqual(1, len(result["contents"]))
        resource = result["contents"][0]
        self.assertEqual(provider.RESOURCE_URI, resource["uri"])
        self.assertEqual("application/json", resource["mimeType"])
        tree = json.loads(resource["text"])
        self.assertEqual("row", tree["type"])
        self.assertEqual({"gap": 1, "rowGap": 0, "wrap": "wrap"}, tree["props"])
        self.assertEqual(["stub-model high", "/workspace/alpha", "Context 25% used", "working", "first thread",
                          "ciel-runtime 0.2.51-theta.20261215.abcdef"], tree_labels(tree))
        self.assertNotIn("0.177.4", resource["text"])

    def test_snapshot_changes_are_per_read_not_cached(self):
        a = provider.render(snapshot(), "0.2.51-theta.1")
        b = provider.render(snapshot(name="other thread", agent={"state": "ready"},
                            model={"display_name": "other-model"}, workspace={"cwd": "/beta"}, usage={"context": {}}), "0.2.51-theta.2")
        self.assertIn("stub-model high", tree_labels(a))
        self.assertEqual(["other-model", "/beta", "ready", "other thread", "ciel-runtime 0.2.51-theta.2"], tree_labels(b))

    def test_missing_optional_data_does_not_invent_values(self):
        tree = provider.render({"thread": {"model": {"display_name": "stub"}, "workspace": {"cwd": "/x"},
                               "usage": {"context": {}}, "agent": {"state": "ready"}}}, "0.2.51")
        self.assertEqual(["stub", "/x", "ready", "ciel-runtime 0.2.51"], tree_labels(tree))
        self.assertEqual(["ciel-runtime 0.2.51"], tree_labels(provider.render(None, "0.2.51")))

    def test_full_installed_version_is_read_again_after_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime_constants.py"
            path.write_text('VERSION = "0.2.51-theta.20261215.abcdef"\n', encoding="utf-8")
            self.assertEqual("0.2.51-theta.20261215.abcdef", provider.runtime_version(path))
            path.write_text('VERSION = "0.2.52-beta.20261216.123456"\n', encoding="utf-8")
            self.assertEqual("0.2.52-beta.20261216.123456", provider.runtime_version(path))
            path.write_text('VERSION = "not a valid version"\n', encoding="utf-8")
            self.assertEqual("", provider.runtime_version(path))
            path.unlink()
            self.assertEqual("", provider.runtime_version(path))

    def test_labels_stay_below_official_leaf_and_tree_limits(self):
        huge = "한" * 30000
        tree = provider.render(snapshot(name=huge, model={"display_name": huge, "reasoning_level": huge},
                               workspace={"cwd": huge}, agent={"state": huge}), "0.2.51")
        encoded = json.dumps(tree, ensure_ascii=False).encode("utf-8")
        self.assertLess(len(encoded), 64 * 1024)
        text_bytes = sum(len(child["children"][0].encode("utf-8")) for child in tree["children"])
        self.assertLess(text_bytes, 16 * 1024)
        self.assertLess(1 + 2 * len(tree["children"]), 256)
        self.assertTrue(all(child["type"] == "text" for child in tree["children"]))

    def test_directory_home_abbreviation_does_not_abbreviate_an_unrelated_prefix(self):
        self.assertEqual("~/alpha", provider.directory_label("/home/demo/alpha", "/home/demo"))
        self.assertEqual("/home/demo-other/alpha", provider.directory_label("/home/demo-other/alpha", "/home/demo"))
        self.assertEqual("~", provider.directory_label("/home/demo", "/home/demo"))

    def test_initialize_negotiation_and_ping(self):
        for version in provider.SUPPORTED_PROTOCOL_VERSIONS:
            self.assertEqual(version, provider.respond("initialize", {"protocolVersion": version})["protocolVersion"])
        self.assertEqual({}, provider.respond("ping", {}))

    def test_jsonrpc_errors_and_notifications(self):
        for raw, expected in [(b"{", -32700), (b"[]", -32600), (b'{}', -32600),
                              (b'{"id":1,"method":"unknown"}', -32601),
                              (b'{"id":2,"method":"resources/read","params":{"uri":"ui://other/footer"}}', -32602)]:
            self.assertEqual(expected, provider.handle_line(raw)["error"]["code"])
        self.assertIsNone(provider.handle_line(b'{"method":"notifications/initialized"}'))
        self.assertIsNone(provider.handle_line(b"\n"))
        self.assertEqual(42, provider.handle_line(b'{"id":42,"method":"ping"}')["id"])

    def test_real_stdio_process_handles_multiple_messages_and_utf8(self):
        commands = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {
                "uri": provider.RESOURCE_URI, "_meta": {provider.STATE_META_KEY: snapshot(name="한글 thread")}}},
        ]
        result = subprocess.run([sys.executable, "-I", "-u", str(Path(provider.__file__))],
                                input="".join(json.dumps(c, ensure_ascii=False) + "\n" for c in commands).encode("utf-8"),
                                capture_output=True, timeout=15, check=True)
        self.assertEqual(b"", result.stderr)
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual([1, 2, 3], [reply["id"] for reply in replies])
        tree = json.loads(replies[2]["result"]["contents"][0]["text"])
        self.assertIn("한글 thread", tree_labels(tree))
        self.assertIn("ciel-runtime " + provider.runtime_version(), tree_labels(tree))

    def test_serve_flushes_one_line_per_request(self):
        output = io.BytesIO()
        provider.serve(io.BytesIO(b'{"id":1,"method":"ping"}\n{"id":2,"method":"ping"}\n'), output)
        self.assertEqual([1, 2], [json.loads(line)["id"] for line in output.getvalue().splitlines()])


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = {"CODEX_HOME": str(self.home)}
        self.system_patch = mock.patch.object(launch, "_system_config", return_value=self.home / "system.toml")
        self.system_patch.start()

    def tearDown(self):
        self.system_patch.stop()
        self.tmp.cleanup()

    def args(self, passthrough=(), version="0.177.4", **kwargs):
        return launch.codex_runtime_statusline_args(list(passthrough), version, self.env, **kwargs)

    def test_supported_tui_gets_only_official_mcp_and_statusline_overrides(self):
        args = self.args(python="C:/Python/python.exe")
        pairs = dict(part.split("=", 1) for part in args[1::2])
        self.assertEqual({"features.tui_extensions_statusline", "tui.status_line_provider",
                          "mcp_servers.ciel-runtime-statusline.command", "mcp_servers.ciel-runtime-statusline.args"}, set(pairs))
        self.assertEqual("true", pairs[launch.FEATURE_KEY])
        self.assertEqual('"C:/Python/python.exe"', pairs["mcp_servers.ciel-runtime-statusline.command"])
        self.assertEqual(["-I", "-u", str(launch.PROVIDER_SCRIPT)], json.loads(pairs["mcp_servers.ciel-runtime-statusline.args"]))
        self.assertIn('server = "ciel-runtime-statusline"', pairs[launch.PROVIDER_KEY])
        self.assertIn('tool = "statusline"', pairs[launch.PROVIDER_KEY])

    def test_no_settings_on_unsupported_or_unknown_codex(self):
        for version in ("0.158.0", "0.175.0", "", "unknown"):
            self.assertEqual([], self.args(version=version), version)
        self.assertTrue(self.args(version="0.177.3"))

    def test_only_tui_subcommands_and_remote_tui_are_supported(self):
        for command in ("exec", "review", "mcp", "app-server", "features", "login", "logout"):
            self.assertEqual([], self.args([command]))
        for command in ("resume", "fork"):
            self.assertTrue(self.args([command]))
        self.assertTrue(self.args(["--listen", "ws://127.0.0.1:1"], tui_command=""))

    def test_cli_selection_is_not_overwritten(self):
        for args in (["-c", 'tui.status_line_provider={server="other",tool="footer"}'],
                     ["--config=tui.status_line_provider.server='other'"],
                     ["-c", 'tui={status_line_provider={server="other",tool="footer"}}'],
                     ["-c", 'tui.status_line_provider="default"']):
            self.assertEqual([], self.args(args), args)

    def test_user_selection_is_not_overwritten_and_default_is_not_a_custom_provider(self):
        for text in ('[tui]\nstatus_line_provider = {server="other",tool="footer"}\n',
                     'tui.status_line_provider = { server = "other", tool = "footer" }\n',
                     '[tui.status_line_provider]\nserver="other"\ntool="footer"\n'):
            (self.home / "config.toml").write_text(text, encoding="utf-8")
            self.assertEqual([], self.args(), text)
        (self.home / "config.toml").write_text('[tui]\nstatus_line_provider="default"\n', encoding="utf-8")
        self.assertTrue(self.args())

    def test_selected_profile_and_system_selection_are_preserved(self):
        (self.home / "work.config.toml").write_text('[tui]\nstatus_line_provider={server="other",tool="footer"}\n', encoding="utf-8")
        self.assertEqual([], self.args(["--profile", "work"]))
        (self.home / "config.toml").write_text('profile="work"\n', encoding="utf-8")
        self.assertEqual([], self.args())
        (self.home / "config.toml").unlink()
        (self.home / "system.toml").write_text('[tui]\nstatus_line_provider={server="other",tool="footer"}\n', encoding="utf-8")
        self.assertEqual([], self.args())

    def test_unselected_profile_does_not_disable_provider(self):
        (self.home / "other.config.toml").write_text('[tui]\nstatus_line_provider={server="other",tool="footer"}\n', encoding="utf-8")
        self.assertTrue(self.args())

    def test_existing_server_cli_registration_is_not_overwritten(self):
        self.assertEqual([], self.args(["-c", 'mcp_servers.ciel-runtime-statusline.command="other"']))

    def test_no_user_files_are_written(self):
        before = list(self.home.iterdir())
        self.args()
        self.assertEqual(before, list(self.home.iterdir()))


if __name__ == "__main__":
    unittest.main()
