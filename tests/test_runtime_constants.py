import unittest

from ciel_runtime_support import runtime_constants


class RuntimeConstantsTest(unittest.TestCase):
    def test_provider_aliases_cover_native_and_hosted_entrypoints(self):
        self.assertEqual("anthropic", runtime_constants.PROVIDER_ALIASES["claude-native"])
        self.assertEqual("codex", runtime_constants.PROVIDER_ALIASES["openai-codex"])
        self.assertEqual("nvidia-hosted", runtime_constants.PROVIDER_ALIASES["nvidia"])

    def test_routed_prompt_preserves_tool_execution_contract(self):
        prompt = runtime_constants.ROUTED_COMPAT_PROMPT
        self.assertIn("Do not stop after announcing", prompt)
        self.assertIn("TaskList: no input", prompt)
        self.assertIn("Do not call WaitForMcpServers", prompt)

    def test_routed_prompt_forbids_stopping_processes_by_name_pattern(self):
        # Test1 2026-12-18 05:55Z: a fork's `Get-Process python* | ... -or $true
        # | Stop-Process -Force` ended every router and session on the machine.
        for prompt in (runtime_constants.ROUTED_COMPAT_PROMPT,):
            self.assertIn("Stop only processes you started", prompt)
            self.assertIn("python*", prompt)
            self.assertIn("always-true filter", prompt)
        from ciel_runtime_support.work_texts import TEXTS
        # Forks get the full rule; routed main sessions get it from the system
        # prompt above (main's Work context is bounded below 4000 characters).
        self.assertIn("-or $true", TEXTS["mod_fork_rules"])
        self.assertIn("직접 시작한 프로세스만", TEXTS["mod_fork_rules"])
        self.assertIn("python*", TEXTS["mod_fork_rules"])

    def test_model_defaults_are_internally_consistent(self):
        self.assertEqual(
            runtime_constants.ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS,
            runtime_constants.ANTHROPIC_PUBLIC_MODEL_DEFAULT_IDS,
        )
        self.assertIn(
            "claude-fable-5-1[1m]",
            runtime_constants.ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS,
        )
        self.assertIn(
            "claude-opus-5[1m]",
            runtime_constants.ANTHROPIC_ONE_MILLION_MODEL_IDS,
        )
        self.assertIn(
            "claude-opus-5-5[1m]",
            runtime_constants.ANTHROPIC_ONE_MILLION_MODEL_IDS,
        )
        self.assertIn(
            "claude-opus-5-5",
            runtime_constants.ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS,
        )
        self.assertIn(
            "claude-sonnet-5-5[1m]",
            runtime_constants.ANTHROPIC_ONE_MILLION_MODEL_IDS,
        )
        self.assertIn(
            "claude-sonnet-5-5",
            runtime_constants.ANTHROPIC_PUBLIC_MODEL_FALLBACK_IDS,
        )
        self.assertIn("kimi-for-coding", runtime_constants.KIMI_MODEL_FALLBACK_IDS)
        self.assertIn("kimi-for-coding-highspeed", runtime_constants.KIMI_MODEL_FALLBACK_IDS)


if __name__ == "__main__":
    unittest.main()
