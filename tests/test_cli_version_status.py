import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import cli_version_status as status
from ciel_runtime_support.architecture import LaunchSpec, ProviderConfig, RuntimeConfig
from ciel_runtime_support.runtime_adapters import AgyRuntimeAdapter, CodexRuntimeAdapter

PROVIDER = ProviderConfig(name="test", base_url="http://localhost", model="model")
COMMAND = Path(status.__file__).with_name("cli_version_status_command.py")


def codex_items(args):
    assert args[0] == "-c" and args[1].startswith("tui.status_line="), args
    return json.loads(args[1].split("=", 1)[1])


class CodexStatusLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home, self.cwd = root / "codex-home", root / "work" / "repo"
        self.home.mkdir()
        self.cwd.mkdir(parents=True)
        self.env = {"CODEX_HOME": str(self.home)}

    def tearDown(self):
        self.tmp.cleanup()

    def args(self, passthrough=()):
        return status.codex_version_status_args(list(passthrough), self.env, self.cwd)

    def test_codex_defaults_gain_the_builtin_version_item(self):
        self.assertEqual(["model-with-reasoning", "current-dir", "thread-name", "codex-version"],
                         codex_items(self.args()))

    def test_the_users_items_are_kept_and_the_nearest_project_config_wins(self):
        (self.home / "config.toml").write_text('model = "x"\n[tui]\nstatus_line = ["model-name"]\n', encoding="utf-8")
        self.assertEqual(["model-name", "codex-version"], codex_items(self.args()))
        project = self.cwd.parent / ".codex"
        project.mkdir()
        (project / "config.toml").write_text(
            'tui.status_line = [\n  "git-branch", # branch\n  "context-used",\n]\n', encoding="utf-8")
        self.assertEqual(["git-branch", "context-used", "codex-version"], codex_items(self.args()))

    def test_nothing_is_added_when_present_or_overridden_on_the_command_line(self):
        (self.home / "config.toml").write_text('[tui]\nstatus_line = ["codex-version"]\n', encoding="utf-8")
        self.assertEqual([], self.args())
        (self.home / "config.toml").unlink()
        self.assertEqual([], self.args(["-c", 'tui.status_line=["model-name"]']))
        self.assertEqual([], self.args(['--config=tui.status_line=[]']))

    def test_only_launches_that_open_the_tui_get_the_item(self):
        for passthrough in ([], ["resume", "--last"], ["fork"], ["--model", "m"]):
            with self.subTest(passthrough=passthrough):
                self.assertIn("codex-version", codex_items(self.args(passthrough)))
        for passthrough in (["exec", "hi"], ["review"], ["mcp", "list"], ["app-server"], ["login"]):
            with self.subTest(passthrough=passthrough):
                self.assertEqual([], self.args(passthrough))
        # The app-server feeding a --remote TUI names the TUI's command itself.
        remote = status.codex_version_status_args(["--listen", "ws://x"], self.env, self.cwd, tui_command="")
        self.assertIn("codex-version", codex_items(remote))

    def test_other_tables_and_unparsable_values_are_not_the_status_line(self):
        (self.home / "config.toml").write_text(
            '[notice]\nstatus_line = ["nope"]\n[tui]\nstatus_line = "not-a-list"\n', encoding="utf-8")
        self.assertEqual(list(status.CODEX_DEFAULT_STATUS_LINE_ITEMS) + ["codex-version"], codex_items(self.args()))

    def test_codex_adapter_puts_the_override_before_the_passthrough(self):
        spec = LaunchSpec(runtime=RuntimeConfig(name="codex", executable="codex"),
                          provider=PROVIDER, mode="native", protocol="openai_responses",
                          passthrough=("resume", "--last"), cwd=self.cwd)
        argv = list(CodexRuntimeAdapter(name="codex", executable="codex", environment=self.env).build_command(spec).argv)
        index = argv.index("-c")
        self.assertTrue(argv[index + 1].startswith("tui.status_line="))
        self.assertEqual(["resume", "--last"], argv[-2:])


class AgyStatusLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def status_line(self, passthrough=()):
        args = status.agy_version_status_args(list(passthrough), self.settings)
        self.assertEqual("--settings", args[0])
        return json.loads(args[1])["statusLine"]

    def test_version_line_stacks_under_agy_builtin_line(self):
        self.settings.write_text(json.dumps({"statusLine": {"type": "", "command": "", "enabled": False}}), encoding="utf-8")
        line = self.status_line()
        self.assertEqual(("command", True, True), (line["type"], line["enabled"], line["stack_with_default"]))
        self.assertIn("cli_version_status_command", line["command"])
        self.assertNotIn("--then", line["command"])

    def test_a_users_own_command_still_runs(self):
        self.settings.write_text(json.dumps({"statusLine": {"command": "my-line", "padding": 1}}), encoding="utf-8")
        line = self.status_line()
        self.assertFalse(line["stack_with_default"])
        self.assertEqual(1, line["padding"])
        encoded = line["command"].split("--then", 1)[1].split()[0]
        self.assertEqual("my-line", base64.b64decode(encoded).decode())

    def test_no_settings_for_subcommands_print_or_the_users_settings(self):
        for passthrough in (["models"], ["mcp", "list"], ["--print", "hi"], ["--settings", "{}"], ["--settings={}"]):
            with self.subTest(passthrough=passthrough):
                self.assertEqual([], status.agy_version_status_args(passthrough, self.settings))

    def test_agy_adapter_adds_session_settings_before_the_passthrough(self):
        spec = LaunchSpec(runtime=RuntimeConfig(name="agy", executable="agy", options={"dangerous_args": ("--dangerously-skip-permissions",)}),
                          provider=PROVIDER, mode="native", protocol="anthropic_messages", passthrough=("--continue",))
        argv = list(AgyRuntimeAdapter(name="agy", executable="agy").build_command(spec).argv)
        self.assertEqual("--settings", argv[2])
        self.assertEqual("--continue", argv[-1])

    def test_command_prints_the_version_agy_sends(self):
        def run(payload, *extra):
            return subprocess.run([sys.executable, str(COMMAND), "agy", *extra], input=payload.encode(),
                                  capture_output=True, timeout=30, check=True).stdout.decode().splitlines()

        self.assertEqual(["agy 1.5.30"], run(json.dumps({"version": "1.5.30", "product": "antigravity"})))
        self.assertEqual([], run("not json"))
        self.assertEqual([], run(json.dumps({"version": "1.5 30"})))
        own = base64.b64encode(f'"{sys.executable}" -c "print(1+1)"'.encode()).decode()
        self.assertEqual(["2", "agy 1.5.30"], run(json.dumps({"version": "1.5.30"}), "--then", own))


if __name__ == "__main__":
    unittest.main()
