import tempfile
import unittest
import json
from pathlib import Path

from ciel_runtime_support.config_repository import (
    ConfigRepositoryProvider,
    StaleCredentialWriteError,
    WorkspaceConfigRepository,
    build_default_config,
    deep_merge,
    normalize_loaded_config,
)


class ConfigRepositoryTest(unittest.TestCase):
    def test_default_config_embeds_provider_registry(self):
        providers = {"example": {"base_url": "http://example"}}
        config = build_default_config(providers)
        self.assertIs(providers, config["providers"])
        self.assertEqual("nvidia-hosted", config["current_provider"])
        self.assertNotIn("channel_delivery", config["claude_code"])

    def test_deep_merge_preserves_nested_defaults(self):
        merged = deep_merge(
            {"provider": {"model": "default", "options": ["a"]}},
            {"provider": {"model": "custom"}},
        )
        self.assertEqual("custom", merged["provider"]["model"])
        self.assertEqual(["a"], merged["provider"]["options"])

    def test_normalization_migrates_legacy_key_and_model_ids(self):
        config = {
            "providers": {
                "ollama": {"api_key": "legacy-key"},
                "ollama-cloud": {"api_key": "", "current_model": " MODEL ", "custom_models": [" A ", ""]},
            }
        }
        normalize_loaded_config(config, lambda provider, model: model.strip().lower())
        cloud = config["providers"]["ollama-cloud"]
        self.assertEqual("legacy-key", cloud["api_key"])
        self.assertEqual("model", cloud["current_model"])
        self.assertEqual(["a"], cloud["custom_models"])

    def test_unknown_provider_is_preserved_without_blocking_known_provider_normalization(self):
        config = {"providers": {
            "future-provider": {"current_model": " Future Model ", "custom_models": ["Future"]},
            "ollama-cloud": {"current_model": " Known Model "},
        }}
        original = json.loads(json.dumps(config["providers"]["future-provider"]))

        def normalize(provider, model):
            if provider == "future-provider":
                raise KeyError("unknown adapter: future-provider")
            return model.strip().lower()

        normalize_loaded_config(config, normalize)
        self.assertEqual(original, config["providers"]["future-provider"])
        self.assertEqual("known model", config["providers"]["ollama-cloud"]["current_model"])

    def test_unrelated_key_error_is_not_hidden_by_provider_compatibility(self):
        def normalize(provider, model):
            raise KeyError('internal field missing')
        with self.assertRaisesRegex(KeyError, 'internal field missing'):
            normalize_loaded_config({'providers': {'example': {'current_model': 'model'}}}, normalize)

    def test_corrupt_config_is_rejected_without_overwrite(self):
        for payload in ('{"providers":', '[]', 'null', '\udcff'):
            with self.subTest(payload=repr(payload)), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "config.json"
                original = payload.encode('utf-8', errors='surrogateescape')
                path.write_bytes(original)
                repository = ConfigRepositoryProvider().get(
                    path=path, defaults={"providers": {}}, merge=deep_merge,
                    migrate=lambda config: None, normalize=lambda config: None,
                )
                for operation in (repository.load, repository.read_persisted,
                                  lambda: repository.save({"providers": {}})):
                    with self.assertRaisesRegex(RuntimeError, "repair.*JSON object"):
                        operation()
                    self.assertEqual(original, path.read_bytes())
                self.assertEqual([path], list(path.parent.iterdir()))
                path.write_text('{"providers": {}, "repaired": true}', encoding='utf-8')
                self.assertTrue(repository.load()['repaired'])

    def test_unreadable_config_fails_without_replacement(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            original = b'{"providers": {}}'
            path.write_bytes(original)
            repository = ConfigRepositoryProvider().get(
                path=path, defaults={}, merge=deep_merge,
                migrate=lambda config: None, normalize=lambda config: None,
            )
            with patch.object(Path, 'read_text', side_effect=PermissionError('denied')):
                for operation in (repository.load, repository.read_persisted,
                                  lambda: repository.save({})):
                    with self.assertRaisesRegex(RuntimeError, "restore this user's read/write access"):
                        operation()
            self.assertEqual(original, path.read_bytes())

    def test_corrupt_fallback_does_not_bootstrap_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fallback = root / 'config.json'
            fallback.write_text('{broken', encoding='utf-8')
            workspace = root / 'workspace' / 'config.json'
            repository = ConfigRepositoryProvider().get(
                path=workspace, fallback_path=fallback, defaults={}, merge=deep_merge,
                migrate=lambda config: None, normalize=lambda config: None,
            )
            with self.assertRaises(RuntimeError):
                repository.load()
            self.assertFalse(workspace.exists())
            self.assertEqual('{broken', fallback.read_text(encoding='utf-8'))

    def test_corruption_after_load_blocks_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            repository = ConfigRepositoryProvider().get(
                path=path, defaults={}, merge=deep_merge,
                migrate=lambda config: None, normalize=lambda config: None,
            )
            config = repository.load()
            path.write_text('{broken', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                repository.save(config)
            self.assertEqual('{broken', path.read_text(encoding='utf-8'))

    def test_provider_reuses_same_path_and_rebuilds_for_new_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = ConfigRepositoryProvider()
            callbacks = {
                "defaults": {},
                "merge": deep_merge,
                "migrate": lambda config: None,
                "normalize": lambda config: None,
            }
            first = provider.get(path=Path(tmp) / "one.json", **callbacks)
            same = provider.get(path=Path(tmp) / "one.json", **callbacks)
            second = provider.get(path=Path(tmp) / "two.json", **callbacks)
        self.assertIs(first, same)
        self.assertIsNot(first, second)

    def test_workspace_repository_copies_legacy_config_once_then_is_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "config.json"
            workspace = root / "workspaces" / "alpha" / "config.json"
            legacy.write_text(
                json.dumps({"current_provider": "kimi", "providers": {"kimi": {"current_model": "k3"}}}),
                encoding="utf-8",
            )
            repository = ConfigRepositoryProvider().get(
                path=workspace,
                fallback_path=legacy,
                defaults={"current_provider": "default", "providers": {}},
                merge=deep_merge,
                migrate=lambda config: None,
                normalize=lambda config: None,
            )

            self.assertEqual("kimi", repository.load()["current_provider"])
            self.assertTrue(workspace.exists())
            legacy.write_text(
                json.dumps({"current_provider": "alitoken", "providers": {"alitoken": {}}}),
                encoding="utf-8",
            )
            repository.invalidate()

            self.assertEqual("kimi", repository.load()["current_provider"])

    def test_workspace_bootstrap_can_restore_last_launch_provider_and_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "config.json"
            workspace = root / "workspaces" / "alpha" / "config.json"
            legacy.write_text(
                json.dumps(
                    {
                        "current_provider": "alitoken",
                        "providers": {
                            "alitoken": {"current_model": "qwen"},
                            "kimi": {"current_model": "old"},
                        },
                    }
                ),
                encoding="utf-8",
            )

            def bootstrap(config):
                config["current_provider"] = "kimi"
                config["providers"]["kimi"]["current_model"] = "k3[1m]"

            repository = ConfigRepositoryProvider().get(
                path=workspace,
                fallback_path=legacy,
                bootstrap=bootstrap,
                defaults={"current_provider": "default", "providers": {}},
                merge=deep_merge,
                migrate=lambda config: None,
                normalize=lambda config: None,
            )
            config = repository.load()

            self.assertEqual("kimi", config["current_provider"])
            self.assertEqual("k3[1m]", config["providers"]["kimi"]["current_model"])
            persisted = json.loads(workspace.read_text(encoding="utf-8"))
            self.assertEqual("kimi", persisted["current_provider"])

    def _callbacks(self, defaults):
        return {"defaults": defaults, "merge": deep_merge,
                "migrate": lambda config: None, "normalize": lambda config: None}

    def _workspace(self, root, name, shared, callbacks):
        return WorkspaceConfigRepository(
            workspace=ConfigRepositoryProvider().get(
                path=root / "workspaces" / name / "config.json", **callbacks),
            shared=shared,
        )

    def _stored(self, root, name):
        return json.loads((root / "workspaces" / name / "config.credentials.json").read_text(encoding="utf-8"))

    def test_partial_workspace_save_preserves_every_workspace_credential(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            callbacks = self._callbacks({"providers": {"kimi": {}, "alitoken": {}}, "work_mode": True})
            shared_path = root / "config.json"
            shared_path.write_text(json.dumps({"providers": {
                "kimi": {"api_key": "keep-kimi"},
                "alitoken": {"api_keys": ["keep-ali"]},
            }}), encoding="utf-8")
            repository = self._workspace(root, "alpha", ConfigRepositoryProvider().get(path=shared_path, **callbacks),
                                         callbacks)

            repository.save({"current_provider": "codex", "work_mode": False,
                             "providers": {"codex": {"current_model": ""}}})

            stored = self._stored(root, "alpha")
            self.assertEqual("keep-kimi", stored["providers"]["kimi"]["api_key"])
            self.assertEqual(["keep-ali"], stored["providers"]["alitoken"]["api_keys"])
            persisted = json.loads((root / "workspaces" / "alpha" / "config.json").read_text(encoding="utf-8"))
            self.assertNotIn("api_key", json.dumps(persisted))

    def test_loaded_credential_can_be_explicitly_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            callbacks = self._callbacks({"providers": {"kimi": {}}})
            shared_path = root / "config.json"
            shared_path.write_text(
                json.dumps({"providers": {"kimi": {"api_key": "old", "api_keys": ["old"]}}}),
                encoding="utf-8",
            )
            repository = self._workspace(root, "alpha", ConfigRepositoryProvider().get(path=shared_path, **callbacks),
                                         callbacks)
            config = repository.load()
            config["providers"]["kimi"].pop("api_key")
            config["providers"]["kimi"].pop("api_keys")
            repository.save(config)

            stored = self._stored(root, "alpha").get("providers", {}).get("kimi", {})
            self.assertNotIn("api_key", stored)
            self.assertNotIn("api_keys", stored)
            # The global seed is never written from a workspace.
            self.assertEqual("old", json.loads(shared_path.read_text(encoding="utf-8"))["providers"]["kimi"]["api_key"])

    def test_stale_full_save_in_one_workspace_preserves_its_newer_rotation(self):
        # Two processes of the same workspace (router and menu) share its file.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            callbacks = self._callbacks({"providers": {"kimi": {}}})
            shared_path = root / "config.json"
            shared_path.write_text(json.dumps({"providers": {"kimi": {"api_key": "old"}}}), encoding="utf-8")
            shared = ConfigRepositoryProvider().get(path=shared_path, **callbacks)
            stale = self._workspace(root, "alpha", shared, callbacks)
            rotating = self._workspace(root, "alpha", shared, callbacks)
            stale_config = stale.load()
            rotating_config = rotating.load()
            rotating_config["providers"]["kimi"]["api_key"] = "new"
            rotating.save(rotating_config)
            stale_config["work_mode"] = False
            stale.save(stale_config)

            self.assertEqual("new", self._stored(root, "alpha")["providers"]["kimi"]["api_key"])

    def test_conflicting_stale_credential_edit_in_one_workspace_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            callbacks = self._callbacks({"providers": {"kimi": {}}})
            shared_path = root / "config.json"
            shared_path.write_text(json.dumps({"providers": {"kimi": {"api_key": "old"}}}), encoding="utf-8")
            shared = ConfigRepositoryProvider().get(path=shared_path, **callbacks)
            first = self._workspace(root, "alpha", shared, callbacks)
            second = self._workspace(root, "alpha", shared, callbacks)
            first_config, second_config = first.load(), second.load()
            first_config["providers"]["kimi"]["api_key"] = "first"
            first.save(first_config)
            second_config["providers"]["kimi"]["api_key"] = "second"

            with self.assertRaisesRegex(StaleCredentialWriteError, "providers.kimi.api_key"):
                second.save(second_config)
            self.assertEqual("first", self._stored(root, "alpha")["providers"]["kimi"]["api_key"])

    def test_every_setting_and_credential_is_independent_per_workspace(self):
        # User 2026-12-18: choosing SGLang and entering its API key in one
        # workspace changed the SGLang key of every other workspace.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            defaults = {
                "current_provider": "default",
                "providers": {
                    "sglang": {"current_model": "", "base_url": "", "api_key": ""},
                    "vllm": {"current_model": "", "api_key": "dummy"},
                },
            }
            shared_path = root / "config.json"
            shared_path.write_text(json.dumps({"current_provider": "sglang", "providers": {
                "sglang": {"api_key": "seed-key"}}}), encoding="utf-8")
            alpha_path = root / "workspaces" / "alpha" / "config.json"
            beta_path = root / "workspaces" / "beta" / "config.json"
            for path, url in ((alpha_path, "http://127.0.0.1:30000/v1"), (beta_path, "http://127.0.0.1:33000/v1")):
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"current_provider": "sglang", "providers": {
                    "sglang": {"current_model": "m", "base_url": url}}}), encoding="utf-8")
            callbacks = self._callbacks(defaults)
            shared = ConfigRepositoryProvider().get(path=shared_path, **callbacks)
            alpha = self._workspace(root, "alpha", shared, callbacks)
            beta = self._workspace(root, "beta", shared, callbacks)

            alpha_config, beta_config = alpha.load(), beta.load()
            # An upgraded workspace keeps the key it used until now, and a
            # built-in placeholder key still applies.
            self.assertEqual("seed-key", alpha_config["providers"]["sglang"]["api_key"])
            self.assertEqual("seed-key", beta_config["providers"]["sglang"]["api_key"])
            self.assertEqual("dummy", beta_config["providers"]["vllm"]["api_key"])

            alpha_config["providers"]["sglang"]["api_key"] = "alpha-only"
            alpha_config["providers"]["sglang"]["current_model"] = "alpha-model"
            alpha.save(alpha_config)
            beta.invalidate()
            reloaded_beta = beta.load()
            alpha.invalidate()

            self.assertEqual("alpha-only", alpha.load()["providers"]["sglang"]["api_key"])
            self.assertEqual("seed-key", reloaded_beta["providers"]["sglang"]["api_key"])
            self.assertEqual("m", reloaded_beta["providers"]["sglang"]["current_model"])
            self.assertEqual("http://127.0.0.1:33000/v1", reloaded_beta["providers"]["sglang"]["base_url"])
            persisted_global = json.loads(shared_path.read_text(encoding="utf-8"))
            persisted_alpha = json.loads(alpha_path.read_text(encoding="utf-8"))
            self.assertEqual("seed-key", persisted_global["providers"]["sglang"]["api_key"])
            self.assertNotIn("api_key", persisted_alpha["providers"]["sglang"])
            self.assertEqual("alpha-model", persisted_alpha["providers"]["sglang"]["current_model"])
            # A workspace opened later seeds from the global file, not from alpha.
            gamma = self._workspace(root, "gamma", shared, callbacks)
            self.assertEqual("seed-key", gamma.load()["providers"]["sglang"]["api_key"])

    def test_a_credential_left_in_workspace_config_moves_to_its_own_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            callbacks = self._callbacks({"providers": {"sglang": {}}})
            shared_path = root / "config.json"
            shared_path.write_text(json.dumps({"providers": {"sglang": {"api_key": "seed"}}}), encoding="utf-8")
            alpha_path = root / "workspaces" / "alpha" / "config.json"
            alpha_path.parent.mkdir(parents=True)
            alpha_path.write_text(json.dumps({"providers": {"sglang": {"api_key": "hand-edited"}}}), encoding="utf-8")
            alpha = self._workspace(root, "alpha", ConfigRepositoryProvider().get(path=shared_path, **callbacks),
                                    callbacks)

            self.assertEqual("hand-edited", alpha.load()["providers"]["sglang"]["api_key"])
            self.assertEqual("hand-edited", self._stored(root, "alpha")["providers"]["sglang"]["api_key"])
            self.assertNotIn("api_key", json.loads(alpha_path.read_text(encoding="utf-8"))["providers"]["sglang"])
            self.assertEqual("seed", json.loads(shared_path.read_text(encoding="utf-8"))["providers"]["sglang"]["api_key"])

if __name__ == "__main__":
    unittest.main()
