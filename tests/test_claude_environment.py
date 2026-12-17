import os
import unittest
from types import SimpleNamespace

from ciel_runtime_support.architecture import ProviderRuntimeCompactionPolicy
from ciel_runtime_support.claude_environment import (
    CLAUDE_PROJECTED_ENV_KEYS,
    ClaudeEnvironmentFeaturePorts,
    ClaudeEnvironmentProjection,
    ClaudeEnvironmentShellRenderer,
    ClaudeEnvironmentSourcePorts,
    ClaudeLimitPolicy,
    ClaudeLimitPorts,
    ClaudeModelAliasPolicy,
    ClaudeModelPorts,
    ClaudeRuntimeSettingsPolicy,
    ClaudeRuntimeSettingsPorts,
)


class ClaudeEnvironmentPolicyTests(unittest.TestCase):
    def test_limit_policy_caps_output_and_compact_windows(self):
        policy = ClaudeLimitPolicy(
            ClaudeLimitPorts(
                positive_int=lambda value: int(value) if value else None,
                cap_output_tokens=lambda _provider, _config, value: min(value, 512),
                ollama_options=lambda config: config.get("options", {}),
                context_limit=lambda _provider, _config: 4096,
                compaction_policy=lambda _provider, _config: ProviderRuntimeCompactionPolicy(),
            )
        )
        self.assertEqual(512, policy.output_token_limit("openai", {"max_output_tokens": 1024}))
        self.assertIsNone(
            policy.output_token_limit(
                "ollama", {"options": {"num_predict": 768}}
            )
        )
        self.assertEqual(
            512,
            policy.output_token_limit(
                "ollama",
                {
                    "options": {"num_predict": 768},
                    "output_tokens_explicit": True,
                },
            ),
        )
        self.assertEqual(4096, policy.auto_compact_window("openai", {}))
        self.assertEqual(2048, policy.auto_compact_window("openai", {"auto_compact_window": 2048}))

    def test_model_alias_policy_marks_only_million_context_models(self):
        policy = self._model_policy()
        self.assertEqual(
            "ciel-runtime-test-million[1m]",
            policy.context_model_alias("test", {}, "ciel-runtime-test-million"),
        )
        self.assertEqual("regular", policy.context_model_alias("test", {}, "regular"))
        self.assertTrue(policy.matches_family("claude-opus-4-1", "opus"))
        self.assertFalse(policy.matches_family("claude-sonnet-4-1", "opus"))

    def test_provider_compaction_percent_does_not_reduce_model_context(self):
        policy = ClaudeLimitPolicy(
            ClaudeLimitPorts(
                positive_int=lambda value: int(value) if value else None,
                cap_output_tokens=lambda _provider, _config, value: value,
                ollama_options=lambda _config: {},
                context_limit=lambda _provider, _config: 1_048_576,
                compaction_policy=lambda _provider, _config: ProviderRuntimeCompactionPolicy(
                    trigger_percent=85
                ),
            )
        )

        snapshot = policy.compaction_snapshot("test", {})

        self.assertEqual(1_048_576, snapshot.context_window)
        self.assertEqual(1_000_000, snapshot.auto_compact_window)
        self.assertEqual(89, snapshot.auto_compact_percent)

    def _guarded_policy(self, budget):
        return ClaudeLimitPolicy(
            ClaudeLimitPorts(
                positive_int=lambda value: int(value) if value else None,
                cap_output_tokens=lambda _provider, _config, value: value,
                ollama_options=lambda _config: {},
                context_limit=lambda _provider, _config: 872_000,
                compaction_policy=lambda _provider, _config: ProviderRuntimeCompactionPolicy(),
                guarded_input_budget=lambda _provider, _config: budget,
            )
        )

    def test_routed_launch_pins_the_trigger_at_the_forwarded_budget(self):
        policy = self._guarded_policy(716_750)

        snapshot = policy.compaction_snapshot("cielairouter", {})

        self.assertEqual(872_000, snapshot.context_window)
        self.assertEqual(715_040, snapshot.auto_compact_window)
        self.assertIsNone(snapshot.auto_compact_percent)
        self.assertLessEqual(snapshot.auto_compact_window, 716_750)
        # A direct data path bypasses the router, so nothing is trimmed.
        self.assertIsNone(policy.compaction_snapshot("cielairouter", {}, guarded=False).auto_compact_percent)
        # The window itself is the model's real context; only the trigger moves.
        self.assertEqual(715_040, policy.auto_compact_window("cielairouter", {}, guarded=True))
        self.assertEqual(872_000, policy.auto_compact_window("cielairouter", {}))

    def test_cielairouter_explicit_window_and_direct_model_limits_are_independent(self):
        policy = self._guarded_policy(716750)
        explicit = policy.compaction_snapshot("cielairouter", {"auto_compact_window": 600000})
        self.assertEqual(872000, explicit.context_window)
        self.assertEqual(600000, explicit.auto_compact_window)
        self.assertIsNone(explicit.auto_compact_percent)
        direct = policy.compaction_snapshot("cielairouter", {}, guarded=False)
        self.assertEqual(872000, direct.context_window)
        self.assertEqual(872000, direct.auto_compact_window)
        self.assertIsNone(direct.auto_compact_percent)

    def test_guarded_percent_is_only_added_below_the_window_and_never_raised(self):
        policy = self._guarded_policy(716_750)
        self.assertIsNone(
            policy.compaction_snapshot("x", {"auto_compact_window": 400_000}).auto_compact_percent
        )
        raised = policy.compaction_snapshot("x", {"auto_compact_window": 900_000})
        self.assertEqual(872_000, raised.auto_compact_window)  # capped to the model limit
        self.assertEqual(82, raised.auto_compact_percent)
        configured = ClaudeLimitPolicy(
            ClaudeLimitPorts(
                positive_int=lambda value: int(value) if value else None,
                cap_output_tokens=lambda _provider, _config, value: value,
                ollama_options=lambda _config: {},
                context_limit=lambda _provider, _config: 1_048_576,
                compaction_policy=lambda _provider, _config: ProviderRuntimeCompactionPolicy(trigger_percent=60),
                guarded_input_budget=lambda _provider, _config: 716_750,
            )
        )
        # 60% of 1,048,576 rescaled to the 1,000,000 window is 62; the guard is
        # looser than that, so the configured trigger wins.
        self.assertEqual(62, configured.compaction_snapshot("x", {}).auto_compact_percent)

    def test_native_projection_sets_only_common_defaults_and_key(self):
        projection = self._projection(native=True, key="secret")
        self.assertEqual(
            {
                "CIEL_RUNTIME_PROVIDER": "anthropic",
                "ANTHROPIC_API_KEY": "secret",
                "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "0",
                "CLAUDE_CHROME_CLASSIFIER_FLOOR": "0",
                # docs/journal/2026/11/13/features/claude-bg-shell-reap-env/requirement.md
                "CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP": "1",
                "CLAUDE_CODE_SEND_FEEDBACK": "0",
            },
            projection.build({"provider": "anthropic"}),
        )

    def test_routed_projection_builds_gateway_models_and_common_features(self):
        projection = self._projection(native=False, key="")
        env = projection.build({"provider": "test"})
        self.assertEqual("http://router", env["ANTHROPIC_BASE_URL"])
        self.assertEqual("current", env["ANTHROPIC_MODEL"])
        self.assertEqual("token", env["ANTHROPIC_AUTH_TOKEN"])
        self.assertEqual("1024", env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"])
        self.assertEqual("1", env["CLAUDE_CODE_DISABLE_TERMINAL_TITLE"])
        self.assertEqual("1", env["CLAUDE_CODE_GATEWAY_HINT_HEADERS"])
        self.assertEqual("inherit", env["CLAUDE_CODE_SUBAGENT_MODEL"])
        self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])
        # Shared R2 B2 value: the launcher process that built this env.
        self.assertEqual(str(os.getpid()), env["CIEL_RUNTIME_WORK_LAUNCHER_PID"])

    def test_experimental_betas_enabled_on_native_router_and_direct_paths(self):
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for native, data_path in ((True, None), (False, None), (False, route)):
            for workflow in (False, True):
                with self.subTest(native=native, direct=bool(data_path), workflow=workflow):
                    projection = self._projection(native=native, key="")
                    env = projection.build({"provider": "anthropic" if native else "test",
                                            "workflows_enabled": workflow}, data_path)
                    self.assertEqual("0", env["CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS"])

    def test_feedback_drafts_default_off_and_explicit_on_on_every_path(self):
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for native, data_path in ((True, None), (False, None), (False, route)):
            projection = self._projection(native=native, key="")
            for value, expected in ((None, "0"), (False, "0"), (True, "1"),
                                    ("true", "0"), (1, "0"), ({}, "0")):
                with self.subTest(native=native, direct=data_path is not None, value=value):
                    config = {"provider": "cielairouter"}
                    if value is not None:
                        config["claude_feedback_drafts"] = value
                    env = projection.build(config, data_path=data_path)
                    self.assertEqual(expected, env["CLAUDE_CODE_SEND_FEEDBACK"])
                    self.assertNotIn("DISABLE_FEEDBACK_COMMAND", env)
                    self.assertNotIn("DISABLE_BUG_COMMAND", env)
        self.assertIn("CLAUDE_CODE_SEND_FEEDBACK", CLAUDE_PROJECTED_ENV_KEYS)

    def test_feedback_drafts_shell_projection_explicitly_sets_each_launch(self):
        for enabled, expected in ((False, "0"), (True, "1"), (False, "0")):
            env = self._projection(native=False, key="").build(
                {"provider": "test", "claude_feedback_drafts": enabled})
            lines = ClaudeEnvironmentShellRenderer.lines(env)
            self.assertIn(f'export CLAUDE_CODE_SEND_FEEDBACK="{expected}"', lines)

    def test_cielairouter_routed_launch_leaves_retries_to_the_router(self):
        projection = self._projection(native=False, key="")
        for limit in (None, 0, 3, 10):
            with self.subTest(limit=limit):
                env = projection.build({"provider": "cielairouter", "gateway_retries": limit})
                self.assertEqual("0", env["CLAUDE_CODE_MAX_RETRIES"])
                self.assertEqual("0", env["CLAUDE_CODE_RETRY_WATCHDOG"])
                self.assertEqual("0", env["CLAUDE_CODE_NONSTREAMING_TIMEOUT_RETRIES"])
                self.assertEqual("1", env["CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK"])

    def test_cielairouter_direct_launch_uses_shared_bounded_retry_limit(self):
        projection = self._projection(native=False, key="")
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for limit, expected in ((None, "3"), (0, "0"), (2, "2"), ("5", "5"),
                                (100, "10"), (-1, "0"), (True, "3"), (1.5, "3"),
                                ("invalid", "3")):
            with self.subTest(limit=limit):
                env = projection.build(
                    {"provider": "cielairouter", "gateway_retries": limit}, data_path=route
                )
                self.assertEqual(expected, env["CLAUDE_CODE_MAX_RETRIES"])
                self.assertEqual("0", env["CLAUDE_CODE_RETRY_WATCHDOG"])
                self.assertEqual("0", env["CLAUDE_CODE_NONSTREAMING_TIMEOUT_RETRIES"])
                self.assertEqual("1", env["CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK"])
                self.assertEqual("http://gateway", env["ANTHROPIC_BASE_URL"])

    def test_routed_cielairouter_keeps_claude_watchdogs_outside_the_compaction_bound(self):
        from ciel_runtime_support import transient_retry
        from ciel_runtime_support.claude_environment import COMPACTION_CLIENT_TIMEOUT_MS
        projection = self._projection(native=False, key="")
        keys = ("API_TIMEOUT_MS", "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS", "CLAUDE_STREAM_IDLE_TIMEOUT_MS",
                "CLAUDE_BYTE_STREAM_IDLE_TIMEOUT_MS")
        routed = projection.build({"provider": "cielairouter"})
        for key in keys:
            self.assertEqual(str(COMPACTION_CLIENT_TIMEOUT_MS), routed[key], key)
        self.assertGreater(COMPACTION_CLIENT_TIMEOUT_MS / 1000, transient_retry.COMPACTION_HARD_PREOUTPUT_SECONDS)
        # Direct mode has no router to own the wait; other providers are unchanged.
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for env in (projection.build({"provider": "cielairouter"}, data_path=route),
                    projection.build({"provider": "test"})):
            for key in keys:
                self.assertNotIn(key, env)

    def test_retry_projection_cleans_inherited_and_restarted_environment(self):
        projection = self._projection(native=False, key="")
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        keys = ("CLAUDE_CODE_MAX_RETRIES", "CLAUDE_CODE_RETRY_WATCHDOG",
                "CLAUDE_CODE_NONSTREAMING_TIMEOUT_RETRIES", "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK")
        env = dict.fromkeys(keys, "inherited")
        for provider, data_path, expected in (
            ("cielairouter", route, "3"), ("cielairouter", None, "0"),
            ("test", None, None), ("test", route, None),
        ):
            with self.subTest(provider=provider, direct=data_path is not None):
                snapshot = projection.build({"provider": provider}, data_path=data_path)
                # runtime_launch uses this shared list before each initial/restart snapshot.
                for key in CLAUDE_PROJECTED_ENV_KEYS:
                    env.pop(key, None)
                env.update(snapshot)
                self.assertEqual(expected, env.get("CLAUDE_CODE_MAX_RETRIES"))
                shell = ClaudeEnvironmentShellRenderer.lines(snapshot)
                for key in keys:
                    self.assertIn(key, CLAUDE_PROJECTED_ENV_KEYS)
                    if expected is None:
                        self.assertNotIn(key, env)
                        self.assertIn(f"unset {key}", shell)
                    else:
                        self.assertIn(f'export {key}="{snapshot[key]}"', shell)

    def test_retry_settings_do_not_change_other_providers_or_native_anthropic(self):
        keys = {"CLAUDE_CODE_MAX_RETRIES", "CLAUDE_CODE_RETRY_WATCHDOG",
                "CLAUDE_CODE_NONSTREAMING_TIMEOUT_RETRIES", "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK"}
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for provider, native, data_path in (
            ("anthropic", True, None), ("anthropic", False, None),
            ("test", False, route), ("ollama", False, None),
        ):
            with self.subTest(provider=provider, native=native):
                env = self._projection(native=native, key="").build(
                    {"provider": provider, "gateway_retries": 2}, data_path=data_path
                )
                self.assertFalse(keys.intersection(env))

    def test_chrome_classifier_floor_is_disabled_for_every_claude_launch(self):
        # Claude Code 2.1.278 re-routes Claude-in-Chrome MCP tools to its
        # auto-mode classifier even under bypassPermissions unless this triBool
        # env var disables the floor; ciel-runtime always launches Claude Code
        # with --dangerously-skip-permissions, so every projection must carry it.
        for native in (True, False):
            env = self._projection(native=native, key="").build({"provider": "anthropic"})
            self.assertEqual(
                "0",
                env["CLAUDE_CHROME_CLASSIFIER_FLOOR"],
                f"native={native}",
            )

    def test_bg_shell_pressure_reap_is_disabled_for_every_claude_launch(self):
        # docs/journal/2026/11/13/features/claude-bg-shell-reap-env/requirement.md:
        # Claude Code reads this only from its start-up environment, so every
        # projection carries it and the shell renderer exports it.
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        for name, native, provider, data_path in (
            ("native", True, "anthropic", None),
            ("routed test", False, "test", None),
            ("routed cielairouter", False, "cielairouter", None),
            ("direct cielairouter", False, "cielairouter", route),
        ):
            with self.subTest(name):
                env = self._projection(native=native, key="").build({"provider": provider}, data_path=data_path)
                self.assertEqual("1", env["CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP"])
                self.assertIn('export CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP="1"',
                              ClaudeEnvironmentShellRenderer.lines(env))

    def test_non_anthropic_ignores_old_subagent_override_and_forces_parent(self):
        for provider in ("test", "cielairouter", "ollama-cloud", "deepseek", "opencode", "meta"):
            for configured in (None, "", "worker-model", "inherit"):
                with self.subTest(provider=provider, configured=configured):
                    config = {"provider": provider, "subagent_model": configured}
                    env = self._projection(native=False, key="").build(config)
                    self.assertEqual("inherit", env["CLAUDE_CODE_SUBAGENT_MODEL"])
                    self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])
                    self.assertEqual(configured, config["subagent_model"])

    def test_anthropic_routed_without_override_keeps_existing_policy(self):
        env = self._projection(native=False, key="").build({"provider": "anthropic"})
        self.assertEqual("current", env["CLAUDE_CODE_SUBAGENT_MODEL"])
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL_FORCE", env)

    def test_direct_parent_inheritance_is_not_resolved_as_model_id(self):
        projection = self._projection(native=False, key="")
        from dataclasses import replace
        route = SimpleNamespace(direct=True, endpoint="http://gateway", api_key="fixture-key")
        projection._features = replace(
            projection._features, resolve_requested_model=lambda *_args: "")
        env = projection.build({"provider": "test"}, data_path=route)
        self.assertEqual("inherit", env["CLAUDE_CODE_SUBAGENT_MODEL"])
        self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])

    def test_configured_anthropic_subagent_model_is_routed_and_forced(self):
        projection = self._projection(native=False, key="")
        env = projection.build(
            {"provider": "anthropic", "subagent_model": "worker-model"}
        )

        self.assertEqual("worker-model", env["CLAUDE_CODE_SUBAGENT_MODEL"])
        self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])

    def test_anthropic_explicit_inherit_is_a_control_value_not_an_alias(self):
        projection = self._projection(native=False, key="")
        env = projection.build({"provider": "anthropic", "subagent_model": "inherit"})
        self.assertEqual("inherit", env["CLAUDE_CODE_SUBAGENT_MODEL"])
        self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])

    def test_parent_inheritance_is_cleared_on_switch_to_native(self):
        env = self._projection(native=False, key="").build({"provider": "test"})
        self.assertEqual("1", env["CLAUDE_CODE_SUBAGENT_MODEL_FORCE"])
        for key in CLAUDE_PROJECTED_ENV_KEYS:
            env.pop(key, None)
        env.update(self._projection(native=True, key="").build({"provider": "anthropic"}))
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL_FORCE", env)
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", env)
        shell = ClaudeEnvironmentShellRenderer.lines(env)
        self.assertIn("unset CLAUDE_CODE_SUBAGENT_MODEL_FORCE", shell)

    def test_runtime_settings_respect_explicit_passthrough(self):
        messages = []
        policy = ClaudeRuntimeSettingsPolicy(
            ClaudeRuntimeSettingsPorts(
                ultracode_enabled=lambda _provider, _config: True,
                has_passthrough_option=lambda args, option: option in args,
                log=lambda level, message: messages.append((level, message)),
            )
        )
        extra_args = []
        policy.append_args(extra_args, [], "test", {})
        self.assertEqual(["--settings", '{"ultracode":true}'], extra_args)
        policy.append_args(extra_args, ["--settings", "{}"], "test", {})
        self.assertEqual("WARN", messages[0][0])

    def test_runtime_settings_accept_cross_session_input_for_ciel_socket(self):
        policy = ClaudeRuntimeSettingsPolicy(
            ClaudeRuntimeSettingsPorts(
                ultracode_enabled=lambda _provider, _config: False,
                has_passthrough_option=lambda args, option: option in args,
                log=lambda _level, _message: None,
            )
        )

        self.assertEqual(
            {"crossSessionInbound": "accept"},
            policy.settings("test", {"_ciel_session_socket_enabled": True}),
        )

    def test_shell_renderer_quotes_values_and_unsets_missing_keys(self):
        lines = ClaudeEnvironmentShellRenderer.lines({"ANTHROPIC_BASE_URL": "http://router"})
        self.assertEqual('export ANTHROPIC_BASE_URL="http://router"', lines[0])
        self.assertIn("unset ANTHROPIC_API_KEY", lines)
        self.assertIn("unset CLAUDE_CODE_SUBAGENT_MODEL_FORCE", lines)
        self.assertIn("unset CIEL_RUNTIME_PROVIDER", lines)
        self.assertIn("unset CLAUDE_CHROME_CLASSIFIER_FLOOR", lines)

    @staticmethod
    def _model_policy():
        return ClaudeModelAliasPolicy(
            ClaudeModelPorts(
                strip_context_suffix=lambda value: str(value or "").replace("[1m]", ""),
                current_upstream_model=lambda _provider, _config: "",
                unslug_alias=lambda _provider, alias, _model_map: alias.removeprefix("ciel-runtime-test-"),
                model_map=lambda _provider, _config, fetch=False: {},
                context_hint=lambda model: 1_000_000 if model == "million" else None,
                anthropic_limit_hints=lambda _model: {},
                positive_int=lambda value: int(value) if value else None,
                configured_model_ids=lambda _provider, _config: [],
                normalize_model_id=lambda _provider, model: model,
                alias_for=lambda _provider, model: model,
            )
        )

    def _projection(self, *, native, key):
        limits = ClaudeLimitPolicy(
            ClaudeLimitPorts(
                positive_int=lambda value: int(value) if value else None,
                cap_output_tokens=lambda _provider, _config, value: value,
                ollama_options=lambda _config: {},
                context_limit=lambda _provider, _config: 4096,
                compaction_policy=lambda _provider, _config: ProviderRuntimeCompactionPolicy(),
            )
        )
        return ClaudeEnvironmentProjection(
            "http://router",
            limits,
            self._model_policy(),
            ClaudeEnvironmentSourcePorts(
                load_config=lambda: {"provider": "test"},
                current_provider=lambda config: (
                    config["provider"],
                    {**config, "max_output_tokens": 1024},
                ),
                direct_native=lambda _provider, _config: native,
                primary_api_key=lambda _provider, _config: key,
                meaningful_key=bool,
                current_alias=lambda _config: "current",
            ),
            ClaudeEnvironmentFeaturePorts(
                capability_string=lambda _provider, _config, _model: "tools",
                current_upstream_model=lambda _provider, _config: "upstream",
                resolve_requested_model=lambda _provider, _config, model: model,
                router_auth_token=lambda _provider, _config: "token",
                context_limit=lambda _provider, _config: 4096,
            ),
        )


if __name__ == "__main__":
    unittest.main()
