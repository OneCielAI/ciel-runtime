import hashlib
import json
import unittest
from copy import deepcopy
from pathlib import Path

import ciel_runtime
from ciel_runtime_support.architecture import ProviderConfig
from ciel_runtime_support.providers.opencode import OpenCodeProviderAdapter
from ciel_runtime_support.providers.opencode_go import OpenCodeGoProviderAdapter
from ciel_runtime_support.providers.opencode_catalog import (
    OPENCODE_API_PROTOCOLS,
    OPENCODE_CONSOLE_MODEL_METADATA,
    OPENCODE_GO_LEGACY_MODEL_PROTOCOLS,
    OPENCODE_GO_MODEL_METADATA,
    OPENCODE_GO_MODEL_PROTOCOLS,
    OPENCODE_GO_RETIRED_MODEL_PROTOCOLS,
    OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS,
    OPENCODE_ZEN_MODEL_PROTOCOLS,
    OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS,
)

FIXTURES = Path(__file__).parent / "fixtures"
CURRENT_FIXTURE = FIXTURES / "opencode-catalog-20261215.json"
PREVIOUS_FIXTURE = FIXTURES / "opencode-catalog-20261207.json"
OFFICIAL_ROW_KEYS = {
    "id",
    "name",
    "type",
    "limit",
    "modalities",
    "capabilities",
    "api",
    "recommended_api",
}


def load_fixture(path):
    return json.loads(path.read_text(encoding="utf-8"))


def chat_metadata(rows):
    # The catalog keeps only the API names the router can address.
    return {
        row["id"]: {
            key: (
                {
                    name: entry
                    for name, entry in value.items()
                    if name in OPENCODE_API_PROTOCOLS
                }
                if key == "api"
                else value
            )
            for key, value in row.items()
            if key != "id"
        }
        for row in rows
        if row["type"] == "chat"
    }


def fixture_digest(rows):
    canonical = json.dumps(
        rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class OpenCodeCatalogTests(unittest.TestCase):
    def test_runtime_applies_union_alpha_profile_from_selected_model(self):
        for provider in ("opencode", "opencode-go"):
            with self.subTest(provider=provider):
                config = deepcopy(ciel_runtime.DEFAULT_CONFIG["providers"][provider])
                config["current_model"] = "union-alpha"
                notices = ciel_runtime.apply_provider_model_profile(provider, config)
                self.assertEqual(262144, config["context_window"])
                self.assertEqual(262144, config["max_model_len"])
                self.assertEqual(131072, config["max_output_tokens"])
                self.assertTrue(config["supports_vision"])
                self.assertEqual(1, len(notices))
                self.assertEqual(
                    [], ciel_runtime.apply_provider_model_profile(provider, config)
                )

    def test_union_alpha_model_card_applies_to_both_plans(self):
        for adapter in (OpenCodeProviderAdapter(), OpenCodeGoProviderAdapter()):
            with self.subTest(provider=adapter.name):
                config = ProviderConfig(adapter.name, adapter.base_url, "union-alpha")
                updates, notice = adapter.model_configuration_profile(config)
                self.assertEqual(262144, updates["context_window"])
                self.assertEqual(262144, updates["max_model_len"])
                self.assertEqual(131072, updates["max_output_tokens"])
                self.assertIs(updates["supports_vision"], True)
                self.assertNotIn("effort_level", updates)
                self.assertIn("Union Alpha", notice)
                other = ProviderConfig(adapter.name, adapter.base_url, "minimax-m3")
                self.assertEqual(({}, None), adapter.model_configuration_profile(other))

    def test_union_alpha_left_both_live_catalogs(self):
        # Neither /inference/v1/models nor /inference/go/v1/models lists it (2026-11-15).
        for adapter in (OpenCodeProviderAdapter(), OpenCodeGoProviderAdapter()):
            with self.subTest(provider=adapter.name):
                self.assertNotIn(
                    "union-alpha", adapter.configuration_defaults_value["custom_models"]
                )
                self.assertNotIn("union-alpha", adapter.documented_model_protocols())

    def test_snapshot_matches_the_live_catalogs_of_2026_12_15(self):
        self.assertEqual(85, len(OPENCODE_ZEN_MODEL_PROTOCOLS))
        self.assertEqual(32, len(OPENCODE_GO_MODEL_PROTOCOLS))
        for model in (
            "qwen3.6-plus",
            "mimo-v2.5",
            "mimo-v2.5-pro",
            "glm-5.1",
            "grok-4.6",
            "kimi-k2.6",
        ):
            self.assertNotIn(model, OPENCODE_GO_MODEL_PROTOCOLS)
        self.assertEqual("openai_chat", OPENCODE_GO_MODEL_PROTOCOLS["kimi-k3"])
        self.assertEqual(
            "anthropic_messages", OPENCODE_GO_MODEL_PROTOCOLS["claude-haiku-5-5"]
        )
        self.assertEqual(
            "google_generative", OPENCODE_GO_MODEL_PROTOCOLS["gemini-4-argon"]
        )
        self.assertEqual(
            "openai_responses", OPENCODE_ZEN_MODEL_PROTOCOLS["gpt-6.1-sol"]
        )
        self.assertEqual("openai_chat", OPENCODE_ZEN_MODEL_PROTOCOLS["qwen3.8-max"])
        self.assertEqual(
            "anthropic_messages", OPENCODE_GO_MODEL_PROTOCOLS["qwen3.8-max"]
        )

    def test_metadata_matches_exact_chat_subset_of_official_card_fixture(self):
        fixture = load_fixture(CURRENT_FIXTURE)
        self.assertEqual("2026-12-15", fixture["captured_at"])
        self.assertEqual(129, len(fixture["console"]))
        self.assertEqual(38, len(fixture["go"]))
        for plan, metadata, protocols, chat_count in (
            (
                "console",
                OPENCODE_CONSOLE_MODEL_METADATA,
                OPENCODE_ZEN_MODEL_PROTOCOLS,
                85,
            ),
            ("go", OPENCODE_GO_MODEL_METADATA, OPENCODE_GO_MODEL_PROTOCOLS, 32),
        ):
            with self.subTest(plan=plan):
                expected = chat_metadata(fixture[plan])
                self.assertEqual(chat_count, len(expected))
                self.assertEqual(expected, metadata)
                self.assertEqual(set(expected), set(protocols))
                for model, row in metadata.items():
                    self.assertIn(row["recommended_api"], row["api"])
                    self.assertLessEqual(set(row["api"]), set(OPENCODE_API_PROTOCOLS))
                    self.assertEqual(
                        OPENCODE_API_PROTOCOLS[row["recommended_api"]], protocols[model]
                    )
                    self.assertNotIn("base_url", row)
                for row in fixture[plan]:
                    self.assertEqual(OFFICIAL_ROW_KEYS, set(row))
                    for api_metadata in row["api"].values():
                        self.assertLessEqual(
                            set(api_metadata), {"capabilities", "compatibility"}
                        )
                    if row["type"] != "chat":
                        self.assertNotIn(row["id"], metadata)

    def test_fixture_keeps_non_routable_api_names_of_non_chat_rows(self):
        fixture = load_fixture(CURRENT_FIXTURE)
        expected = {
            "console": {
                ("decision", "systemone"): 5,
                ("embedding", "embeddings"): 12,
                ("image", "images"): 5,
                ("realtime", "live"): 2,
                ("speech", "speech"): 6,
                ("transcription", "transcriptions"): 7,
                ("video", "videos"): 7,
            },
            "go": {("decision", "systemone"): 3, ("embedding", "embeddings"): 3},
        }
        for plan, counts in expected.items():
            with self.subTest(plan=plan):
                seen = {}
                for row in fixture[plan]:
                    for name in row["api"]:
                        if name not in OPENCODE_API_PROTOCOLS:
                            key = (row["type"], name)
                            seen[key] = seen.get(key, 0) + 1
                self.assertEqual(counts, seen)

    def test_all_167_official_rows_match_captured_card_projection(self):
        fixture = load_fixture(CURRENT_FIXTURE)
        # SHA256 of every row from the no-key official endpoint after retaining
        # id/name/type/limit/modalities/capabilities/api/recommended_api and only
        # capabilities/compatibility within each API. This includes non-chat rows.
        expected = {
            "console": "42de9f783679f43d33b3d69a824563b86ad0e43265db88c76efa76f5a29fa87c",
            "go": "892e3a81e8514c8e160dff2185c3205504ec99089679af213560dc6adefc0023",
        }
        for plan, digest in expected.items():
            with self.subTest(plan=plan):
                self.assertEqual(digest, fixture_digest(fixture[plan]))

    def test_previous_2026_12_07_capture_stays_unchanged(self):
        fixture = load_fixture(PREVIOUS_FIXTURE)
        self.assertEqual("2026-12-07", fixture["captured_at"])
        self.assertEqual(111, len(fixture["console"]))
        self.assertEqual(36, len(fixture["go"]))
        expected = {
            "console": "10a892441a018fb12fd1db1d44871123e5cbcd9018ae7285d20fc75b45ea921f",
            "go": "3fc6259a44c9ccb62393efe1c66e0297b52d25b968e7e10e46bec526b550c48f",
        }
        for plan, digest in expected.items():
            with self.subTest(plan=plan):
                self.assertEqual(digest, fixture_digest(fixture[plan]))

    def test_new_chat_models_carry_official_limits_and_routes(self):
        expected = {
            "console": (
                OPENCODE_CONSOLE_MODEL_METADATA,
                OPENCODE_ZEN_MODEL_PROTOCOLS,
                {
                    "deepseek-v4.1-flash-fast": (
                        {"context": 1000000, "output": 384000},
                        "chat-completions",
                        "openai_chat",
                    ),
                    "flint-v1.1-free": (
                        {"context": 262144, "output": 262144},
                        "chat-completions",
                        "openai_chat",
                    ),
                    "gpt-6.3-astra": (
                        {"context": 1050000, "input": 922000, "output": 128000},
                        "responses",
                        "openai_responses",
                    ),
                    "muse-ember-1.1-free": (
                        {"context": 1048576, "output": 270000},
                        "responses",
                        "openai_responses",
                    ),
                    "qwen3.8-omni-flash": (
                        {"context": 1000000, "output": 131072},
                        "chat-completions",
                        "openai_chat",
                    ),
                },
            ),
            "go": (
                OPENCODE_GO_MODEL_METADATA,
                OPENCODE_GO_MODEL_PROTOCOLS,
                {
                    "deepseek-v4.1-flash-fast": (
                        {"context": 1000000, "output": 384000},
                        "chat-completions",
                        "openai_chat",
                    ),
                    "muse-ember-1.1-free": (
                        {"context": 1048576, "output": 270000},
                        "responses",
                        "openai_responses",
                    ),
                },
            ),
        }
        previous = load_fixture(PREVIOUS_FIXTURE)
        adapters = {
            "console": OpenCodeProviderAdapter(),
            "go": OpenCodeGoProviderAdapter(),
        }
        for plan, (metadata, protocols, models) in expected.items():
            old_chat = {row["id"] for row in previous[plan] if row["type"] == "chat"}
            self.assertEqual(set(models), set(metadata) - old_chat)
            adapter = adapters[plan]
            for model, (limit, api, protocol) in models.items():
                with self.subTest(plan=plan, model=model):
                    self.assertEqual(limit, metadata[model]["limit"])
                    self.assertEqual(api, metadata[model]["recommended_api"])
                    self.assertEqual(protocol, protocols[model])
                    config = ProviderConfig(adapter.name, adapter.base_url, model)
                    updates, _ = adapter.catalog_model_configuration(config, {})
                    self.assertEqual(limit["context"], updates["max_model_len"])
                    self.assertEqual(
                        limit["output"], updates["catalog_max_output_tokens"]
                    )
                    self.assertEqual(
                        limit.get("input"), updates["opencode_catalog_max_input_tokens"]
                    )
                    self.assertEqual(limit["context"], updates["context_window"])
                    self.assertEqual(
                        min(limit["output"], 128000, limit["context"] // 4),
                        updates["max_output_tokens"],
                    )
                    self.assertIn(
                        model, adapter.configuration_defaults_value["custom_models"]
                    )

    def test_changed_cards_follow_the_2026_12_15_capture(self):
        self.assertEqual(
            "DeepSeek V4.1 Flash 1214",
            OPENCODE_CONSOLE_MODEL_METADATA["deepseek-v4.1-flash"]["name"],
        )
        self.assertEqual(
            "DeepSeek V4.1 Flash 1214", OPENCODE_GO_MODEL_METADATA["deepseek-v4.1-flash"]["name"]
        )
        self.assertEqual(
            "DeepSeek V4.1 Flash 1214 Free",
            OPENCODE_CONSOLE_MODEL_METADATA["deepseek-v4.1-flash-free"]["name"],
        )
        step = OPENCODE_GO_MODEL_METADATA["step-5"]["capabilities"]
        self.assertEqual(
            ["low", "medium", "high", "xhigh", "max"], step["reasoning"]["effort"]
        )
        for key in ("structured_output", "temperature", "top_p", "top_k"):
            self.assertIs(True, step[key])
        self.assertEqual(
            [
                "text",
                "image/jpeg",
                "image/png",
                "image/gif",
                "image/webp",
                "video/mp4",
                "video/x-msvideo",
                "video/quicktime",
                "video/x-matroska",
            ],
            OPENCODE_GO_MODEL_METADATA["minimax-m4"]["modalities"]["input"],
        )

    def test_api_tool_async_flags_are_retained(self):
        self.assertEqual(
            {"updates": [], "async": False},
            OPENCODE_CONSOLE_MODEL_METADATA["big-pickle"]["api"]["chat-completions"][
                "capabilities"
            ]["tools"],
        )
        for metadata, false_count, true_count in (
            (OPENCODE_CONSOLE_MODEL_METADATA, 78, 16),
            (OPENCODE_GO_MODEL_METADATA, 32, 2),
        ):
            values = [
                entry["capabilities"]["tools"]["async"]
                for row in metadata.values()
                for entry in row["api"].values()
                if "async" in entry.get("capabilities", {}).get("tools", {})
            ]
            self.assertEqual(false_count, values.count(False))
            self.assertEqual(true_count, values.count(True))
            self.assertEqual(false_count + true_count, len(values))

    def test_native_card_and_api_specific_capabilities_are_preserved(self):
        metadata = OPENCODE_GO_MODEL_METADATA["gemini-4-argon"]
        self.assertEqual("interactions", metadata["recommended_api"])
        self.assertIs(metadata["capabilities"]["system_updates"], False)
        self.assertIs(
            metadata["api"]["interactions"]["capabilities"]["system_updates"], True
        )
        self.assertEqual(
            [], metadata["api"]["generate-content"]["capabilities"]["tools"]["updates"]
        )
        self.assertEqual(
            ["add", "remove", "replace"],
            metadata["api"]["interactions"]["capabilities"]["tools"]["updates"],
        )
        self.assertIn("image/png", metadata["modalities"]["input"])
        self.assertIs(
            OPENCODE_CONSOLE_MODEL_METADATA["gpt-6.1-sol"]["capabilities"][
                "temperature"
            ],
            False,
        )
        self.assertEqual(
            {"reasoning_field": "reasoning_content"},
            OPENCODE_CONSOLE_MODEL_METADATA["big-pickle"]["api"]["chat-completions"][
                "compatibility"
            ],
        )

    def test_multi_api_model_uses_official_recommendation(self):
        metadata = OPENCODE_GO_MODEL_METADATA["minimax-m4"]
        self.assertEqual({"chat-completions", "messages"}, set(metadata["api"]))
        self.assertEqual(
            {"reasoning_field": "reasoning_content"},
            metadata["api"]["chat-completions"]["compatibility"],
        )
        self.assertEqual("chat-completions", metadata["recommended_api"])
        self.assertEqual("openai_chat", OPENCODE_GO_MODEL_PROTOCOLS["minimax-m4"])

    def test_removed_models_keep_legacy_routes_separate_from_current_choices(self):
        self.assertNotIn("glm-5.2", OPENCODE_GO_MODEL_PROTOCOLS)
        self.assertNotIn("claude-sonnet-4-5", OPENCODE_ZEN_MODEL_PROTOCOLS)
        self.assertEqual("openai_chat", OPENCODE_GO_LEGACY_MODEL_PROTOCOLS["glm-5.2"])
        self.assertEqual(
            "anthropic_messages",
            OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS["claude-sonnet-4-5"],
        )
        self.assertEqual(86, len(OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS))
        self.assertEqual(30, len(OPENCODE_GO_LEGACY_MODEL_PROTOCOLS))
        # Routes for models dropped after the frozen 2026-11-15 input live in
        # their own maps; the historical migration input does not grow.
        self.assertEqual(
            {
                "seaglass-alpha-free": "openai_chat",
                "tinsel-alpha-free": "openai_responses",
            },
            OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS,
        )
        self.assertEqual({}, OPENCODE_GO_RETIRED_MODEL_PROTOCOLS)
        for current, legacy, retired in (
            (
                OPENCODE_ZEN_MODEL_PROTOCOLS,
                OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS,
                OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS,
            ),
            (
                OPENCODE_GO_MODEL_PROTOCOLS,
                OPENCODE_GO_LEGACY_MODEL_PROTOCOLS,
                OPENCODE_GO_RETIRED_MODEL_PROTOCOLS,
            ),
        ):
            self.assertFalse(retired.keys() & legacy.keys())
            self.assertFalse(retired.keys() & current.keys())

    def test_models_removed_since_2026_12_07_leave_choices_but_keep_routes(self):
        previous = load_fixture(PREVIOUS_FIXTURE)
        current_fixture = load_fixture(CURRENT_FIXTURE)
        for plan, adapter, current, legacy, retired, removed in (
            (
                "console",
                OpenCodeProviderAdapter(),
                OPENCODE_ZEN_MODEL_PROTOCOLS,
                OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS,
                OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS,
                {
                    "flint-40b-free": "legacy",
                    "gpt-5-nano": "legacy",
                    "seaglass-alpha-free": "retired",
                    "tinsel-alpha-free": "retired",
                },
            ),
            (
                "go",
                OpenCodeGoProviderAdapter(),
                OPENCODE_GO_MODEL_PROTOCOLS,
                OPENCODE_GO_LEGACY_MODEL_PROTOCOLS,
                OPENCODE_GO_RETIRED_MODEL_PROTOCOLS,
                {},
            ),
        ):
            old_rows = {
                row["id"]: row for row in previous[plan] if row["type"] == "chat"
            }
            new_ids = {row["id"] for row in current_fixture[plan]}
            self.assertEqual(set(removed), set(old_rows) - new_ids)
            for model, source in removed.items():
                with self.subTest(plan=plan, model=model):
                    expected = OPENCODE_API_PROTOCOLS[old_rows[model]["recommended_api"]]
                    self.assertNotIn(model, current)
                    self.assertNotIn(
                        model, adapter.configuration_defaults_value["custom_models"]
                    )
                    self.assertEqual(
                        expected, (legacy if source == "legacy" else retired)[model]
                    )
                    self.assertNotIn(
                        model, retired if source == "legacy" else legacy
                    )
                    for base_url in (adapter.base_url, "https://custom.invalid/prefix"):
                        config = ProviderConfig(adapter.name, base_url, model)
                        self.assertEqual(
                            expected,
                            adapter.select_protocol("anthropic_messages", config, model),
                        )

    def test_every_removed_legacy_route_stays_usable_with_custom_bases(self):
        for adapter, current, legacy in (
            (
                OpenCodeProviderAdapter(),
                OPENCODE_ZEN_MODEL_PROTOCOLS,
                {
                    **OPENCODE_ZEN_LEGACY_MODEL_PROTOCOLS,
                    **OPENCODE_ZEN_RETIRED_MODEL_PROTOCOLS,
                },
            ),
            (
                OpenCodeGoProviderAdapter(),
                OPENCODE_GO_MODEL_PROTOCOLS,
                {
                    **OPENCODE_GO_LEGACY_MODEL_PROTOCOLS,
                    **OPENCODE_GO_RETIRED_MODEL_PROTOCOLS,
                },
            ),
        ):
            for model in legacy.keys() - current.keys():
                with self.subTest(provider=adapter.name, model=model):
                    config = ProviderConfig(
                        adapter.name, "https://custom.invalid/prefix", model
                    )
                    self.assertEqual(
                        legacy[model],
                        adapter.select_protocol("anthropic_messages", config, model),
                    )
                    self.assertEqual(
                        legacy[model],
                        adapter.select_protocol(
                            "anthropic_messages",
                            config,
                            f"ciel-runtime-{adapter.name}-{model}",
                        ),
                    )

    def test_all_documented_routes_and_fallback_choices(self):
        for adapter, catalog in [
            (OpenCodeProviderAdapter(), OPENCODE_ZEN_MODEL_PROTOCOLS),
            (OpenCodeGoProviderAdapter(), OPENCODE_GO_MODEL_PROTOCOLS),
        ]:
            for model, protocol in catalog.items():
                with self.subTest(provider=adapter.name, model=model):
                    config = ProviderConfig(adapter.name, adapter.base_url, model)
                    # The snapshot records the native recommendation. Official
                    # Gemini requests use OpenCode's translated messages route.
                    runtime_protocol = (
                        "anthropic_messages"
                        if protocol == "google_generative"
                        else protocol
                    )
                    self.assertEqual(
                        runtime_protocol,
                        adapter.select_protocol("anthropic_messages", config, model),
                    )
                    self.assertIn(
                        model, adapter.configuration_defaults_value["custom_models"]
                    )
                    self.assertEqual(
                        runtime_protocol,
                        adapter.select_protocol(
                            "anthropic_messages",
                            config,
                            f"ciel-runtime-{adapter.name}-{model}",
                        ),
                    )

    def test_plan_difference_and_override(self):
        self.assertEqual("openai_chat", OPENCODE_ZEN_MODEL_PROTOCOLS["minimax-m3"])
        self.assertEqual(
            "anthropic_messages", OPENCODE_GO_MODEL_PROTOCOLS["minimax-m3"]
        )
        adapter = OpenCodeGoProviderAdapter()
        config = ProviderConfig(
            adapter.name,
            adapter.base_url,
            "hy4-preview",
            options={"model_endpoints": {"hy4-preview": "responses"}},
        )
        self.assertEqual(
            "openai_responses", adapter.select_protocol("anthropic_messages", config)
        )
