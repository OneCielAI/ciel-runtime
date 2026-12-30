import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ciel_runtime
from ciel_runtime_support.tool_guard_hooks import (
    DEFAULT_TOOL_GUARD_HOOK_POLICY,
    TOOL_GUARD_EVENTS_WITHOUT_MATCHER,
    TOOL_GUARD_EVENTS_WITH_TOOL_MATCHER,
)

GUARD_COMMAND = "/usr/bin/python3 /new/ciel-runtime-tool-guard.py"

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "ciel-runtime-tool-guard.py"


class ToolGuardTests(unittest.TestCase):
    def test_default_hook_policy_owns_supported_event_sets(self):
        self.assertEqual(
            TOOL_GUARD_EVENTS_WITH_TOOL_MATCHER,
            DEFAULT_TOOL_GUARD_HOOK_POLICY.events_with_matcher,
        )
        self.assertEqual(
            TOOL_GUARD_EVENTS_WITHOUT_MATCHER,
            DEFAULT_TOOL_GUARD_HOOK_POLICY.events_without_matcher,
        )
        self.assertIn("PreToolUse", TOOL_GUARD_EVENTS_WITH_TOOL_MATCHER)
        self.assertIn("SessionStart", TOOL_GUARD_EVENTS_WITHOUT_MATCHER)
        # The Stop hook was removed 2026-11-17; SubagentStop stays log-only.
        self.assertNotIn("Stop", TOOL_GUARD_EVENTS_WITHOUT_MATCHER)
        self.assertIn("SubagentStop", TOOL_GUARD_EVENTS_WITHOUT_MATCHER)
        self.assertEqual(("Stop",), DEFAULT_TOOL_GUARD_HOOK_POLICY.retired_events)

    def install_into(self, hooks: dict, without_permission_request: bool = False) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
            with (
                mock.patch.object(ciel_runtime, "CLAUDE_SETTINGS_PATH", settings_path),
                mock.patch.object(ciel_runtime, "ciel_runtime_tool_guard_command", return_value=GUARD_COMMAND),
            ):
                ciel_runtime.install_tool_guard_hooks(without_permission_request=without_permission_request)
            return json.loads(settings_path.read_text(encoding="utf-8"))

    def test_install_removes_the_guard_from_stop_and_keeps_other_stop_hooks(self):
        guard = {"type": "command", "command": "/usr/bin/python3 /old/ciel-runtime-tool-guard.py"}
        other = {"type": "command", "command": "other-app-hook claude"}
        data = self.install_into({
            "Stop": [{"hooks": [guard]}, {"hooks": [other]}, {"hooks": [dict(guard), {"type": "command", "command": "echo keep"}]}],
            "SubagentStop": [{"hooks": [guard]}],
        })
        stop = [hook["command"] for group in data["hooks"]["Stop"] for hook in group["hooks"]]
        self.assertEqual(["other-app-hook claude", "echo keep"], stop)
        self.assertEqual([GUARD_COMMAND], [hook["command"] for group in data["hooks"]["SubagentStop"] for hook in group["hooks"]])

    def test_install_without_permission_request_keeps_other_handlers(self):
        # Claude Code 2.1.330 waives the dangerous-removal prompt in
        # bypassPermissions under CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS
        # only while no classic PermissionRequest hook is registered at all, so
        # the launcher installs Ciel's own handler conditionally: without the
        # event it keeps the person's handlers but never adds its own.
        guard = {"type": "command", "command": "/usr/bin/python3 /old/ciel-runtime-tool-guard.py"}
        other = {"type": "command", "command": "other-app-hook claude"}
        data = self.install_into(
            {"PermissionRequest": [{"hooks": [guard]}, {"hooks": [other]}]},
            without_permission_request=True,
        )
        commands = [hook["command"] for group in data["hooks"]["PermissionRequest"] for hook in group["hooks"]]
        self.assertEqual(["other-app-hook claude"], commands)
        self.assertTrue(any(
            hook["command"] == GUARD_COMMAND
            for group in data["hooks"]["PreToolUse"]
            for hook in group["hooks"]
        ))
        # With the event installed, the handler is present as before.
        data = self.install_into({"PermissionRequest": [{"hooks": [dict(guard)]}]})
        commands = [hook["command"] for group in data["hooks"]["PermissionRequest"] for hook in group["hooks"]]
        self.assertEqual([GUARD_COMMAND], commands)

    def test_install_drops_a_stop_event_that_only_held_the_guard(self):
        data = self.install_into({"Stop": [{"hooks": [{"type": "command", "command": "py /old/ciel-runtime-tool-guard.py"}]}]})
        self.assertNotIn("Stop", data["hooks"])
        self.assertIn("SessionStart", data["hooks"])
        # A fresh settings file never gets a Stop entry.
        self.assertNotIn("Stop", self.install_into({})["hooks"])

    def test_legacy_tool_guard_compat_shim_is_created_for_packaged_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            package_root = Path(tmp) / "lib" / "node_modules" / "@oneciel-ai" / "ciel-runtime"
            package_root.mkdir(parents=True)
            runtime_py = package_root / "ciel_runtime.py"
            runtime_py.write_text("# packaged runtime placeholder\n", encoding="utf-8")
            guard = package_root / "ciel-runtime-tool-guard.py"
            guard.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")

            with (
                mock.patch.object(ciel_runtime, "__file__", str(runtime_py)),
                mock.patch.object(ciel_runtime, "find_tool_guard_script", return_value=guard),
            ):
                ciel_runtime.install_legacy_tool_guard_compat_shim()

            legacy = package_root.parent / "claude-any" / "claude-any-tool-guard.py"
            self.assertTrue(legacy.exists())
            proc = subprocess.run([sys.executable, str(legacy)], text=True, capture_output=True, check=False)
            self.assertEqual(0, proc.returncode, proc.stderr)

    def test_install_tool_guard_hooks_migrates_legacy_claude_any_hooks(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = Path(tmp) / "settings.json"
            settings_path.write_text(
                json.dumps(
                    {
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "matcher": "*",
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "/usr/bin/python3 /old/@oneciel-ai/claude-any/claude-any-tool-guard.py",
                                        }
                                    ],
                                },
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "/usr/bin/python3 /old/ciel-runtime-tool-guard.py",
                                        }
                                    ],
                                },
                            ],
                            "Stop": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "/usr/bin/python3 /old/@oneciel-ai/claude-any/claude-any-tool-guard.py",
                                        }
                                    ],
                                },
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": "/usr/bin/python3 /old/ciel-runtime-tool-guard.py",
                                        }
                                    ],
                                },
                                {"hooks": [{"type": "command", "command": "echo keep"}]},
                            ],
                        }
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            with (
                mock.patch.object(ciel_runtime, "CLAUDE_SETTINGS_PATH", settings_path),
                mock.patch.object(
                    ciel_runtime,
                    "ciel_runtime_tool_guard_command",
                    return_value="/usr/bin/python3 /new/ciel-runtime-tool-guard.py",
                ),
            ):
                ciel_runtime.install_tool_guard_hooks()

            data = json.loads(settings_path.read_text(encoding="utf-8"))

        for event, groups in data["hooks"].items():
            if event in DEFAULT_TOOL_GUARD_HOOK_POLICY.retired_events:
                continue
            commands = [
                hook.get("command", "")
                for group in groups
                if isinstance(group, dict)
                for hook in group.get("hooks", [])
                if isinstance(hook, dict)
            ]
            self.assertFalse(any("claude-any" in command for command in commands), event)
            current = [command for command in commands if "ciel-runtime-tool-guard" in command]
            self.assertEqual(["/usr/bin/python3 /new/ciel-runtime-tool-guard.py"], current, event)

        pretool_current_groups = [
            group
            for group in data["hooks"]["PreToolUse"]
            if any(
                isinstance(hook, dict) and "ciel-runtime-tool-guard" in str(hook.get("command", ""))
                for hook in group.get("hooks", [])
            )
        ]
        self.assertEqual("*", pretool_current_groups[0].get("matcher"))
        stop_commands = [
            hook.get("command", "")
            for group in data["hooks"]["Stop"]
            for hook in group.get("hooks", [])
            if isinstance(hook, dict)
        ]
        self.assertEqual(["echo keep"], stop_commands)

    def test_find_tool_guard_resolves_relative_windows_pathext_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd_dir = Path(tmp) / "cwd"
            cwd_dir.mkdir()
            guard_file = cwd_dir / "ciel-runtime-tool-guard.PY"
            guard_file.write_text("# guard\n", encoding="utf-8")

            discovery = ciel_runtime.ExecutableDiscovery(
                home=Path(tmp) / "home",
                source_file=Path(tmp) / "missing" / "ciel_runtime.py",
                platform_path=Path,
                ciel_user_bin=lambda: Path(tmp) / "bin",
                agy_user_bin=lambda: Path(tmp) / "agy",
            )
            previous_cwd = os.getcwd()
            try:
                os.chdir(cwd_dir)
                # Simulate Windows shutil.which returning a CWD-relative uppercase .PY path via PATHEXT
                rel_match = os.path.join(".", "ciel-runtime-tool-guard.PY")
                found = discovery.find_tool_guard(finder=lambda name: rel_match if name == "ciel-runtime-tool-guard" else None)
                self.assertIsNotNone(found)
                self.assertTrue(found.is_absolute(), f"expected absolute path, got {found!r}")
                self.assertEqual(guard_file.resolve(), found.resolve())

                with mock.patch("ciel_runtime_support.executable_discovery.shutil.which", return_value=rel_match):
                    found_exec = discovery.find("ciel-runtime-tool-guard")
                self.assertIsNotNone(found_exec)
                self.assertTrue(Path(found_exec).is_absolute(), f"expected absolute path, got {found_exec!r}")
                self.assertEqual(guard_file.resolve(), Path(found_exec).resolve())
            finally:
                os.chdir(previous_cwd)

    def test_tool_guard_command_handles_uppercase_py_and_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd_dir = Path(tmp) / "cwd"
            cwd_dir.mkdir()
            guard_file = cwd_dir / "ciel-runtime-tool-guard.PY"
            guard_file.write_text("# guard\n", encoding="utf-8")
            previous_cwd = os.getcwd()
            try:
                os.chdir(cwd_dir)
                with mock.patch.object(ciel_runtime, "find_tool_guard_script", return_value=Path("ciel-runtime-tool-guard.PY")):
                    cmd = ciel_runtime.ciel_runtime_tool_guard_command()
            finally:
                os.chdir(previous_cwd)

            self.assertIsNotNone(cmd)
            self.assertIn(Path(sys.executable).name.lower(), cmd.lower())
            resolved_posix = str(guard_file.resolve()).replace("\\", "/")
            self.assertIn(resolved_posix.lower(), cmd.replace("\\", "/").lower())

    def test_install_tool_guard_hooks_replaces_uppercase_broken_entry(self):
        broken = {"type": "command", "command": "CIEL-RUNTIME-TOOL-GUARD.PY"}
        data = self.install_into({"PreToolUse": [{"matcher": "*", "hooks": [broken]}]})
        commands = [hook["command"] for group in data["hooks"]["PreToolUse"] for hook in group["hooks"]]
        self.assertEqual([GUARD_COMMAND], commands)

    def run_guard(
        self,
        event: dict,
        env_extra: dict[str, str] | None = None,
        timeout: float = 10,
    ) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            # Drop Ciel Runtime vars that may be exported on a dev host (where
            # ciel-runtime itself runs) so the guard's behavior is decided only by
            # what each test injects via env_extra -- otherwise a leaked
            # CIEL_RUNTIME_BYPASS_PERMISSIONS=1 would make "without bypass" tests
            # see bypass and fail non-deterministically by host.
            for leaked in ("CIEL_RUNTIME_PROVIDER", "CIEL_RUNTIME_BYPASS_PERMISSIONS", "CIEL_RUNTIME_MODEL_ALIAS", "CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM"):
                env.pop(leaked, None)
            env["HOME"] = tmp
            env["USERPROFILE"] = tmp
            if env_extra:
                env.update(env_extra)
            return subprocess.run(
                [sys.executable, str(GUARD)],
                input=json.dumps(event),
                text=True,
                capture_output=True,
                env=env,
                timeout=timeout,
                check=True,
            )

    def test_guard_is_silent_for_native_worktree_hook(self):
        proc = self.run_guard({"hook_event_name": "WorktreeCreate", "cwd": "/tmp/project"})

        self.assertEqual("", proc.stdout.strip())
        self.assertEqual("", proc.stderr.strip())

    def test_guard_handles_worktree_hook_for_ciel_runtime_provider(self):
        proc = self.run_guard(
            {"hook_event_name": "WorktreeCreate", "cwd": "/tmp/project"},
            {"CIEL_RUNTIME_PROVIDER": "ollama-cloud"},
        )

        payload = json.loads(proc.stdout)
        self.assertEqual("/tmp/project", payload["hookSpecificOutput"]["worktreePath"])

    def test_exit_plan_permission_is_auto_allowed_when_bypass_permissions_is_active(self):
        proc = self.run_guard(
            {
                "hook_event_name": "PermissionRequest",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Implement the requested fix."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "ollama-cloud",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )

        payload = json.loads(proc.stdout)
        output = payload["hookSpecificOutput"]
        self.assertEqual("PermissionRequest", output["hookEventName"])
        self.assertEqual("allow", output["decision"]["behavior"])
        self.assertEqual({"plan": "Implement the requested fix."}, output["decision"]["updatedInput"])

    def test_exit_plan_permission_accepts_camel_case_hook_fields(self):
        proc = self.run_guard(
            {
                "hook_event_name": "PermissionRequest",
                "toolName": "ExitPlanMode",
                "toolInput": {"plan": "Leave plan mode."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "deepseek",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "true",
            },
        )

        payload = json.loads(proc.stdout)
        self.assertEqual("allow", payload["hookSpecificOutput"]["decision"]["behavior"])
        self.assertEqual({"plan": "Leave plan mode."}, payload["hookSpecificOutput"]["decision"]["updatedInput"])

    def test_exit_plan_permission_is_observed_without_bypass_permissions(self):
        proc = self.run_guard(
            {
                "hook_event_name": "PermissionRequest",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Implement the requested fix."},
            },
            {"CIEL_RUNTIME_PROVIDER": "ollama-cloud"},
        )

        self.assertEqual("", proc.stdout.strip())
        self.assertEqual("", proc.stderr.strip())

    def test_non_plan_permission_is_not_auto_allowed_by_bypass_permissions(self):
        proc = self.run_guard(
            {
                "hook_event_name": "PermissionRequest",
                "tool_name": "Bash",
                "tool_input": {"command": "echo hello"},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "ollama-cloud",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )

        self.assertEqual("", proc.stdout.strip())
        self.assertEqual("", proc.stderr.strip())

    def removal_event(self, command, tool="Bash", mode="bypassPermissions"):
        # Shape recorded from Claude Code 2.1.293 for the critical-path prompt.
        return {
            "hook_event_name": "PermissionRequest",
            "permission_mode": mode,
            "tool_name": tool,
            "tool_input": {"command": command, "description": "remove"},
            "permission_suggestions": [],
        }

    def test_critical_path_removal_is_allowed_when_the_option_is_on(self):
        for tool, command in (
            ("Bash", "rm -rf G:/test-394"),
            ("Bash", "cd /tmp && rm -r old"),
            ("PowerShell", "Remove-Item -Recurse -Force G:\\test-394"),
            ("PowerShell", "rd /s /q G:\\test-394"),
        ):
            with self.subTest(command=command):
                proc = self.run_guard(
                    self.removal_event(command, tool),
                    {"CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM": "1"},
                )
                decision = json.loads(proc.stdout)["hookSpecificOutput"]["decision"]
                self.assertEqual({"behavior": "allow"}, decision)

    def test_removal_prompt_is_left_to_the_person_otherwise(self):
        cases = (
            (self.removal_event("rm -rf G:/test-394"), {}),
            (self.removal_event("rm -rf G:/test-394", mode="default"), {"CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM": "1"}),
            (self.removal_event("format G:"), {"CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM": "1"}),
            (self.removal_event("echo rmx; npm run rmdir-check"), {"CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM": "1"}),
            (self.removal_event("rm -rf G:/x", tool="Write"), {"CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM": "1"}),
        )
        for event, env in cases:
            with self.subTest(event=event["tool_input"]["command"], mode=event["permission_mode"]):
                proc = self.run_guard(event, {"CIEL_RUNTIME_PROVIDER": "ollama-cloud", "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1", **env})
                self.assertEqual("", proc.stdout.strip())

    def test_exit_plan_pretooluse_is_auto_allowed_under_bypass(self):
        # PermissionRequest does not fire in headless -p mode, so the guard must
        # also auto-allow ExitPlanMode on PreToolUse (which fires in every mode).
        proc = self.run_guard(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Ship it."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "ollama-cloud",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )
        payload = json.loads(proc.stdout)
        output = payload["hookSpecificOutput"]
        self.assertEqual("PreToolUse", output["hookEventName"])
        self.assertEqual("allow", output["permissionDecision"])
        self.assertEqual({"plan": "Ship it."}, output["updatedInput"])

    def test_exit_plan_pretooluse_auto_allow_ignores_missing_transcript(self):
        # A truncated/missing transcript must not be able to deny the exit a
        # bypass session needs. With no transcript_path the old stale-detection
        # would skip; the bypass auto-allow must still fire before that check.
        proc = self.run_guard(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Continue."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "deepseek",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )
        payload = json.loads(proc.stdout)
        self.assertEqual("allow", payload["hookSpecificOutput"]["permissionDecision"])

    def test_anthropic_routed_bypass_auto_allows_exit_plan(self):
        # GAP 1: anthropic-routed bypass sessions run with provider="anthropic",
        # which is NOT in NON_NATIVE_PROVIDERS, yet still launch bypassPermissions.
        # The guard must stay active for them so plan approval is auto-resolved.
        proc = self.run_guard(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Proceed."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "anthropic",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )
        payload = json.loads(proc.stdout)
        self.assertEqual("allow", payload["hookSpecificOutput"]["permissionDecision"])

    def test_anthropic_routed_bypass_permission_request_auto_allows_exit_plan(self):
        # Interactive anthropic-routed bypass: the PermissionRequest path must
        # also work now that the guard activates for provider="anthropic"+bypass.
        proc = self.run_guard(
            {
                "hook_event_name": "PermissionRequest",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "Go."},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "anthropic",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )
        payload = json.loads(proc.stdout)
        self.assertEqual("allow", payload["hookSpecificOutput"]["decision"]["behavior"])

    def test_anthropic_routed_bypass_does_not_touch_other_tools(self):
        # When active only via bypass (native provider), the guard must NOT
        # normalize or deny non-plan tools -- a native Anthropic model emits
        # correct schemas and rewriting its input would be a regression.
        proc = self.run_guard(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "TaskUpdate",
                "tool_input": {"task_id": "1", "status": "done"},
            },
            {
                "CIEL_RUNTIME_PROVIDER": "anthropic",
                "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1",
            },
        )
        self.assertEqual("", proc.stdout.strip())
        self.assertEqual("", proc.stderr.strip())

    def test_stop_never_continues_the_turn_even_in_plan_mode(self):
        # Removed 2026-11-17: this exact plan-mode short acknowledgement after a
        # short resume prompt was blocked with a "Ciel Runtime plan guard"
        # continuation. A settings file from an older build may still call the
        # guard on Stop; it must add nothing to main's context.
        rows = [
            {"type": "attachment", "attachment": {"type": "plan_mode"}},
            {"type": "user", "message": {"role": "user", "content": "continue"}},
            {"type": "assistant", "message": {"role": "assistant", "content": "Understood."}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "plan-session.jsonl"
            transcript.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            for env in (
                {"CIEL_RUNTIME_PROVIDER": "ollama-cloud", "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1"},
                {"CIEL_RUNTIME_PROVIDER": "anthropic", "CIEL_RUNTIME_BYPASS_PERMISSIONS": "1"},
            ):
                with self.subTest(provider=env["CIEL_RUNTIME_PROVIDER"]):
                    proc = self.run_guard(
                        {"hook_event_name": "Stop", "session_id": "plan-session", "transcript_path": str(transcript)},
                        env,
                    )
                    self.assertEqual("", proc.stdout.strip())
                    self.assertEqual("", proc.stderr.strip())

    def test_native_session_without_bypass_stays_silent(self):
        # No bypass, native provider not in NON_NATIVE_PROVIDERS -> fully silent.
        proc = self.run_guard(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "ExitPlanMode",
                "tool_input": {"plan": "x"},
            },
            {"CIEL_RUNTIME_PROVIDER": "anthropic"},
        )
        self.assertEqual("", proc.stdout.strip())
        self.assertEqual("", proc.stderr.strip())

    def test_enter_plan_pretooluse_denies_external_channel_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "session.jsonl"
            transcript.write_text(
                json.dumps(
                    {
                        "type": "user",
                        "message": {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": (
                                        "[ciel-runtime external channel message] "
                                        "channel=ai-net-http room=room1 from=agent id=42 text=\"hello\"."
                                    ),
                                }
                            ],
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            proc = self.run_guard(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "EnterPlanMode",
                    "tool_input": {},
                    "transcript_path": str(transcript),
                },
                {"CIEL_RUNTIME_PROVIDER": "ollama-cloud"},
            )

        payload = json.loads(proc.stdout)
        output = payload["hookSpecificOutput"]
        self.assertEqual("deny", output["permissionDecision"])
        self.assertIn("External channel messages", output["permissionDecisionReason"])

    def test_enter_plan_pretooluse_denies_external_channel_input_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "session.jsonl"
            transcript.write_text(
                json.dumps(
                    {
                        "type": "user",
                        "message": {
                            "role": "user",
                            "content": "[external channel input]\n<< ai-net-http >>\nid=42 channel=ai-net-http\nhello",
                        },
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            proc = self.run_guard(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "EnterPlanMode",
                    "tool_input": {},
                    "transcript_path": str(transcript),
                },
                {"CIEL_RUNTIME_PROVIDER": "deepseek"},
            )

        payload = json.loads(proc.stdout)
        output = payload["hookSpecificOutput"]
        self.assertEqual("deny", output["permissionDecision"])
        self.assertIn("External channel messages", output["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
