import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import cli_version_status as status
from ciel_runtime_support.architecture import LaunchSpec, ProviderConfig, RuntimeConfig
from ciel_runtime_support.runtime_adapters import AgyRuntimeAdapter

PROVIDER = ProviderConfig(name="test", base_url="http://localhost", model="model")
COMMAND = Path(status.__file__).with_name("cli_version_status_command.py")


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

    def test_command_prints_ciel_runtime_version_not_agy_version(self):
        from ciel_runtime_support.runtime_constants import VERSION

        def run(payload, *extra):
            return subprocess.run([sys.executable, str(COMMAND), "agy", *extra], input=payload.encode(),
                                  capture_output=True, timeout=30, check=True).stdout.decode().splitlines()

        expected = f"ciel-runtime {VERSION}"
        self.assertEqual([expected], run(json.dumps({"version": "1.5.30", "product": "antigravity"})))
        self.assertEqual([expected], run("not json"))
        self.assertEqual([expected], run(json.dumps({"version": "1.5 30"})))
        own = base64.b64encode(f'"{sys.executable}" -c "print(1+1)"'.encode()).decode()
        self.assertEqual(["2", expected], run(json.dumps({"version": "1.5.30"}), "--then", own))


if __name__ == "__main__":
    unittest.main()
