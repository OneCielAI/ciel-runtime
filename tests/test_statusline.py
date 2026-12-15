import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import hashlib
from pathlib import Path

import ciel_runtime


def statusline_probe_env() -> dict[str, str]:
    """A clean probe environment: the statusline reads CIEL_RUNTIME_* state.

    A test sweep started inside a live ciel-runtime session otherwise inherits
    that session's config/state directories and fails against the live
    context-usage files (observed 2026-09-18).
    """

    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("CIEL_RUNTIME_")
    }


class StatuslineTests(unittest.TestCase):
    def run_statusline(self, env_extra: dict[str, str] | None = None) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            env = statusline_probe_env()
            env.pop("CIEL_RUNTIME_PROVIDER", None)
            env.pop("CIEL_RUNTIME_MODEL_ALIAS", None)
            env.pop("CIEL_RUNTIME_STATUSLINE_FORCE", None)
            env.update({
                "CIEL_RUNTIME_CONFIG_DIR": tmp,
                "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
            })
            if env_extra:
                env.update(env_extra)
            session = {
                "model": {"display_name": "claude-sonnet-4-6"},
                "workspace": {"current_dir": tmp},
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )
            return proc.stdout.strip()

    def test_statusline_shows_an_active_provider_fallback_on_a_legacy_code_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            (Path(tmp) / "config.json").write_text(json.dumps({
                "current_provider": "vllm",
                "providers": {"vllm": {"current_model": "a"}, "lm-studio": {"current_model": "b", "context_window": 1000}},
            }), encoding="utf-8")
            (Path(tmp) / "provider-failover.json").write_text(json.dumps({"active": {
                "from": "vllm", "to": {"provider": "lm-studio", "model": "b"}, "trigger": "auto", "until": time.time() + 600,
            }}), encoding="utf-8")
            env = statusline_probe_env()
            env.update({"CIEL_RUNTIME_CONFIG_DIR": tmp, "CIEL_RUNTIME_STATUSLINE_ANSI": "0", "PYTHONIOENCODING": "cp1252"})
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps({"model": {"display_name": "ciel-runtime-vllm-a"}, "workspace": {"current_dir": tmp}}),
                text=True, capture_output=True, env=env, check=True,
            )
        self.assertIn("fallback lm-studio/b until", proc.stdout)
        self.assertIn("(vllm auto)", proc.stdout)

    def routed_label(self, session_model: dict, providers: dict, cache: list[str] | None = None) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            first = next(iter(providers))
            (Path(tmp) / "config.json").write_text(json.dumps({"current_provider": first, "providers": providers}), encoding="utf-8")
            if cache is not None:
                (Path(tmp) / "model-list-cache.json").write_text(json.dumps({"time": 0, "key": "k", "models": cache}), encoding="utf-8")
            env = statusline_probe_env()
            env.update({"CIEL_RUNTIME_CONFIG_DIR": tmp, "CIEL_RUNTIME_STATUSLINE_ANSI": "0", "PYTHONIOENCODING": "cp1252"})
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps({"model": session_model, "workspace": {"current_dir": str(Path(tmp) / "ws")}}),
                text=True, capture_output=True, env=env, check=True,
            )
        return proc.stdout.strip().split(" | ")[0]

    def test_statusline_names_the_provider_model_behind_the_alias(self):
        providers = {"cielairouter": {"current_model": "ciel-Opus 5.5"}}
        self.assertEqual(
            "[ciel-Opus 5.5 (cielairouter)] ws",
            self.routed_label({"id": "ciel-runtime-cielairouter-ciel-opus-5.5[1m]",
                               "display_name": "ciel-runtime-cielairouter-ciel-opus-5.5[1m]"}, providers),
        )
        # Claude Code renames an alias it recognizes ("Opus 5.5 (1M context)"); the id still names the model.
        self.assertEqual(
            "[cc/claude-opus-5-5 (cielairouter)] ws",
            self.routed_label({"id": "ciel-runtime-cielairouter-cc-claude-opus-5-5[1m]", "display_name": "Opus 5.5 (1M context)"},
                              {"cielairouter": {"current_model": "cc/claude-opus-5-5"}}),
        )

    def test_statusline_finds_a_model_picked_in_claude_code_in_the_cached_list(self):
        providers = {"ollama": {"current_model": "qwen3"}, "ollama-cloud": {"current_model": "glm-5.3"}}
        self.assertEqual(
            "[ASTRA/Big Model (ollama-cloud)] ws",
            self.routed_label({"id": "ciel-runtime-ollama-cloud-astra-big-model"}, providers, cache=["ASTRA/Big Model"]),
        )
        self.assertEqual(
            "[unknown-model (ollama-cloud)] ws",
            self.routed_label({"id": "ciel-runtime-ollama-cloud-unknown-model"}, providers),
        )

    def test_native_claude_session_still_names_the_ciel_statusline_package(self):
        self.assertEqual(f"ciel-runtime {ciel_runtime.VERSION}", self.run_statusline())

    def test_statusline_outputs_for_ciel_runtime_session(self):
        out = self.run_statusline({"CIEL_RUNTIME_PROVIDER": "ollama-cloud", "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test"})

        self.assertIn("[claude-sonnet-4-6]", out)

    def run_statusline_session(self, session: dict, *, ciel: bool = True, package_version: str | None = "0.2.51-theta.1.abc1234") -> str:
        with tempfile.TemporaryDirectory() as tmp:
            # The installed script reads VERSION from its own package root.
            root = Path(tmp) / "pkg"
            (root / "ciel_runtime_support").mkdir(parents=True)
            if package_version is not None:
                (root / "ciel_runtime_support" / "runtime_constants.py").write_text(
                    f'APP_NAME = "Ciel Runtime"\nVERSION = "{package_version}"\n', encoding="utf-8")
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT.replace(
                repr(str(Path(ciel_runtime.__file__).resolve().parent)), repr(str(root))), encoding="utf-8")
            env = statusline_probe_env()
            env.update({"CIEL_RUNTIME_CONFIG_DIR": tmp, "CIEL_RUNTIME_STATUSLINE_ANSI": "0", "PYTHONIOENCODING": "cp1252"})
            if ciel:
                env["CIEL_RUNTIME_PROVIDER"] = "ollama-cloud"
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps({"workspace": {"current_dir": str(Path(tmp) / "ws")}, **session}),
                text=True, capture_output=True, env=env, check=True,
            )
        return proc.stdout.strip()

    def test_statusline_shows_the_installed_ciel_runtime_version(self):
        out = self.run_statusline_session({"model": {"display_name": "m"}, "version": "2.1.347"})
        self.assertEqual(["[m] ws", "ciel-runtime 0.2.51-theta.1.abc1234"], out.split(" | ")[:2])
        self.assertNotIn("2.1.347", out)

    def test_a_plain_claude_session_shows_only_the_ciel_runtime_version(self):
        out = self.run_statusline_session({"model": {"display_name": "Opus"}, "version": "2.1.347"}, ciel=False)
        self.assertEqual("ciel-runtime 0.2.51-theta.1.abc1234", out)

    def test_statusline_omits_an_unreadable_or_malformed_runtime_version(self):
        for version in (None, "0.2 51", "x" * 81):
            with self.subTest(version=version):
                out = self.run_statusline_session({"model": {"display_name": "m"}}, package_version=version)
                self.assertNotIn("ciel-runtime ", out)

    def test_statusline_shows_anthropic_cache_hit_write_and_uncached_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "alims-intl",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-alims-intl-qwen3.8-max",
                }
            )
            session = {
                "model": {"display_name": "qwen3.8-max"},
                "workspace": {"current_dir": tmp},
                "context_window": {
                    "current_usage": {
                        "input_tokens": 200,
                        "cache_read_input_tokens": 700,
                        "cache_creation_input_tokens": 100,
                    },
                    "context_window_size": 1_048_576,
                },
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("cache 70.0% hit 700 write 100 new 200", proc.stdout)
        self.assertEqual(1, proc.stdout.count("cache 70.0%"))

    def test_statusline_understands_responses_cached_token_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "alims-intl",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-alims-intl-qwen3.8-max",
                }
            )
            session = {
                "model": {"display_name": "qwen3.8-max"},
                "workspace": {"current_dir": tmp},
                "context_window": {
                    "current_usage": {
                        "input_tokens": 1_000,
                        "input_tokens_details": {
                            "cached_tokens": 800,
                            "cache_write_tokens": 50,
                        },
                    },
                    "context_window_size": 1_048_576,
                },
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("cache 80.0% hit 800 write 50 new 150", proc.stdout)

    def test_statusline_shows_native_responses_cache_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            (Path(tmp) / "router-activity.json").write_text(
                json.dumps(
                    {
                        "updated_at": time.time(),
                        "event": "success",
                        "provider": "alims-intl",
                        "model": "qwen3.8-max",
                        "cache_read_tokens": 800,
                        "cache_creation_tokens": 50,
                        "uncached_input_tokens": 150,
                    }
                ),
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "alims-intl",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-alims-intl-qwen3.8-max",
                }
            )
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(
                    {
                        "model": {"display_name": "qwen3.8-max"},
                        "workspace": {"current_dir": tmp},
                    }
                ),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("cache 80.0% hit 800 write 50 new 150", proc.stdout)

    def test_statusline_prefers_provider_reported_session_usage_over_router_estimate(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            (config_dir / "config.json").write_text(
                json.dumps(
                    {
                        "current_provider": "vllm",
                        "providers": {
                            "vllm": {
                                "base_url": "http://localhost:8000",
                                "current_model": "qwen36-35b-a3b-nvfp4",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (config_dir / "context-usage.json").write_text(
                json.dumps(
                    {
                        "updated_at": time.time(),
                        "provider": "vllm",
                        "model": "qwen36-35b-a3b-nvfp4",
                        "tokens": 1517053,
                        "context_limit": 262144,
                        "token_source": "estimated_json",
                    }
                ),
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "vllm",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                }
            )
            session = {
                "model": {"display_name": "ciel-runtime-test"},
                "workspace": {"current_dir": tmp},
                "context_window": {
                    "current_usage": {
                        "input_tokens": 35,
                        "cache_creation_input_tokens": 662,
                        "cache_read_input_tokens": 541322,
                    },
                    "context_window_size": 200000,
                    "used_percentage": 50.362,
                },
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("ctx 542,019/200,000 tok", proc.stdout)
        self.assertNotIn("1,517,053", proc.stdout)
        self.assertNotIn("ctx est", proc.stdout)

    def test_statusline_uses_current_configured_context_limit_over_stale_router_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            (config_dir / "config.json").write_text(
                json.dumps(
                    {
                        "current_provider": "opencode",
                        "providers": {
                            "opencode": {
                                "base_url": "https://opencode.ai/zen",
                                "current_model": "deepseek-v4-flash-free",
                                "context_window": 131072,
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (config_dir / "context-usage.json").write_text(
                json.dumps(
                    {
                        "updated_at": time.time(),
                        "provider": "opencode",
                        "model": "ciel-runtime-opencode-deepseek-v4-flash-free",
                        "tokens": 93342,
                        "context_limit": 1048576,
                    }
                ),
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "opencode",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-opencode-deepseek-v4-flash-free",
                }
            )
            session = {
                "model": {"display_name": "ciel-runtime-opencode-deepseek-v4-flash-free"},
                "workspace": {"current_dir": tmp},
                "context_window": {
                    "current_usage": {"input_tokens": 93342},
                    "context_window_size": 1048576,
                    "used_percentage": 8.9,
                },
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("ctx 93,342/131,072 tok", proc.stdout)
        self.assertNotIn("ctx 93,342/1,048,576 tok", proc.stdout)

    def test_statusline_shows_pending_channel_queue_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            (config_dir / "channel-llm-cursor.json").write_text('{"last_id":1}\n', encoding="utf-8")
            messages = [
                {"id": 1, "channel": "room", "sender_id": "a", "message": "old"},
                {"id": 2, "channel": "room", "sender_id": "a", "message": "new 1", "meta": {"mcp_server": "generic-mcp"}},
                {"id": 3, "channel": "room", "sender_id": "b", "message": "new 2", "delivery": ["llm"]},
                {"id": 4, "channel": "sys", "sender_id": "sys", "message": "sys.sse.connected"},
            ]
            (config_dir / "chat-messages.jsonl").write_text(
                "\n".join(json.dumps(item) for item in messages) + "\n",
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "ollama-cloud",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                }
            )
            session = {
                "model": {"display_name": "ciel-runtime-test"},
                "workspace": {"current_dir": tmp},
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("channel queue 2", proc.stdout)

    def test_statusline_shows_multi_key_rate_limit_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            keys = ["sk-k1", "sk-k2", "sk-k3", "sk-k4"]
            config = {
                "current_provider": "opencode",
                "providers": {
                    "opencode": {
                        "base_url": "https://opencode.ai/zen",
                        "current_model": "deepseek-v4-flash-free",
                        "api_keys": keys,
                        "rate_limit_status": True,
                        "rate_limit_rpm": 0,
                    }
                },
            }
            (config_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
            now = time.time()
            cooled = hashlib.sha256(keys[1].encode("utf-8")).hexdigest()[:12]
            state = {
                "opencode:__global__": {
                    "timestamps": [],
                    "rpm": 0,
                    "updated_at": now,
                    "server_remaining": 2,
                    "server_reset_seconds": 38,
                    "server_max_concurrent": 10,
                    "server_active": 9,
                    "server_queue_limit": 15,
                    "server_queued": 14,
                },
                f"opencode:https://opencode.ai/zen:__key__:{cooled}": {
                    "cooldown_until": now + 720,
                    "last_429_at": now,
                },
            }
            (config_dir / "rate-limit-state.json").write_text(json.dumps(state), encoding="utf-8")
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "opencode",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                }
            )
            session = {
                "model": {"display_name": "ciel-runtime-test"},
                "workspace": {"current_dir": tmp},
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("RL 3/4 next 12m", proc.stdout)
        self.assertIn("server remaining 2, reset 38s", proc.stdout)
        self.assertIn("conc 9/10", proc.stdout)
        self.assertIn("q 14/15", proc.stdout)

    def test_statusline_shows_context_compact_chunks(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            config = {
                "current_provider": "vllm",
                "providers": {
                    "vllm": {
                        "base_url": "http://localhost:8000",
                        "current_model": "qwen36-35b-a3b-mtp-nvfp4",
                    }
                },
            }
            (config_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
            (config_dir / "context-compact-activity.json").write_text(
                json.dumps(
                    {
                        "updated_at": time.time(),
                        "event": "compact",
                        "provider": "vllm",
                        "model": "qwen36-35b-a3b-mtp-nvfp4",
                        "chunks": 3,
                        "parallel_sessions": 1,
                    }
                ),
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "vllm",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                }
            )
            session = {
                "model": {"display_name": "ciel-runtime-test"},
                "workspace": {"current_dir": tmp},
            }
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("context guard 3 groups", proc.stdout)
        self.assertNotIn("compact 3 chunks", proc.stdout)

    def test_statusline_shows_parallel_context_compact_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "statusline.py"
            script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
            config_dir = Path(tmp)
            config = {
                "current_provider": "vllm",
                "providers": {"vllm": {"current_model": "model"}},
            }
            (config_dir / "config.json").write_text(json.dumps(config), encoding="utf-8")
            (config_dir / "context-compact-activity.json").write_text(
                json.dumps(
                    {
                        "updated_at": time.time(),
                        "event": "compact",
                        "provider": "vllm",
                        "model": "model",
                        "chunks": 3,
                        "parallel_sessions": 3,
                        "phase": "map",
                        "completed_chunks": 2,
                        "reused_chunks": 1,
                    }
                ),
                encoding="utf-8",
            )
            env = statusline_probe_env()
            env.update(
                {
                    "CIEL_RUNTIME_CONFIG_DIR": tmp,
                    "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "vllm",
                    "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                }
            )
            session = {"model": {"display_name": "ciel-runtime-test"}, "workspace": {"current_dir": tmp}}
            proc = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps(session),
                text=True,
                capture_output=True,
                env=env,
                check=True,
            )

        self.assertIn("compact map 2/3 reused 1 parallel 3/3", proc.stdout)

    def test_statusline_distinguishes_semantic_progress_and_failure(self):
        for phase, completed, expected in (
            ("guard", 0, "context guard 12 groups"),
            ("map", 7, "compact map 7/12"),
            ("reduce", 11, "compact reduce 11/12"),
            ("failed", 7, "compact failed"),
            ("cancelled", 7, "compact cancelled"),
            ("local-complete", 12, "compact summary ready"),
            ("checkpoint-confirmed", 12, "compact checkpoint-confirmed"),
        ):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                script = Path(tmp) / "statusline.py"
                script.write_text(ciel_runtime.STATUSLINE_SCRIPT, encoding="utf-8")
                root = Path(tmp)
                (root / "config.json").write_text(json.dumps({
                    "current_provider": "vllm", "providers": {"vllm": {"current_model": "model"}},
                }), encoding="utf-8")
                (root / "context-compact-activity.json").write_text(json.dumps({
                    "updated_at": time.time(), "event": "compact", "provider": "vllm", "model": "model",
                    "chunks": 12, "phase": phase, "completed_chunks": completed,
                }), encoding="utf-8")
                env = statusline_probe_env()
                env.update({
                    "CIEL_RUNTIME_CONFIG_DIR": tmp, "CIEL_RUNTIME_STATUSLINE_ANSI": "0",
                    "CIEL_RUNTIME_PROVIDER": "vllm", "CIEL_RUNTIME_MODEL_ALIAS": "ciel-runtime-test",
                })
                proc = subprocess.run(
                    [sys.executable, str(script)], input=json.dumps({
                        "model": {"display_name": "ciel-runtime-test"}, "workspace": {"current_dir": tmp},
                    }),
                    text=True, capture_output=True, env=env, check=True,
                )
                self.assertIn(expected, proc.stdout)
                self.assertNotIn("compact 12 chunks", proc.stdout)


if __name__ == "__main__":
    unittest.main()
