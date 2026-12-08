---
type: implementation-journal
title: OpenCode complete model-card support
description: Extend the earlier ID/API/limit refresh with exact model capability and modality contracts.
timestamp: 2026-12-07
tags: [opencode, model-cards, capabilities, protocols, verification]
---

# Request and evidence

User requested all model cards for Go and Zen be checked, including the new models shown in their Go table. The supplied private Console model URL redirects to a login page in this browser; private workspace cards and connected-provider entries have not been inspected. No login, account/privacy setting or credential was changed.

Public official model endpoints were read in full: Console111 total/84chat; Go36 total/30chat. All147 cards were classified, including33 non-chat cards (decision/image/embedding/video/realtime/transcription). Counts refer to provider rows, not account-specific permission or merged runtime menu counts.

Official sources:
- https://opencode.ai/inference/v1/models
- https://opencode.ai/inference/go/v1/models
- https://opencode.ai/docs/zen/
- https://opencode.ai/docs/go/

The official docs state every text model also works through other APIs, translated by Console. This permits an OpenCode-specific translated Messages route without claiming native Google protocol implementation.

# Source integrity

The snapshot worker independently fetched both public endpoints with generic `catalog-check` User-Agent and no Authorization. Full147-row projection and114-chat snapshot equality passed. Existing limits, native recommended APIs, API/legacy protocol maps and choice order were compared against HEAD AST and remained unchanged.

Raw response SHA256:
- Console: `ec0defb4810183ee00a69ee4beafecb7bbae46cc81796e09f1d57e7aa811df2f`.
- Go: `b562d08743c1be81105de2f373bcbb31631d7fdc7f0aaa974567ee9f4101e133`.

Canonical projected-array SHA256 (`sort_keys=True,separators=(',',':'),ensure_ascii=False`):
- Console: `10a892441a018fb12fd1db1d44871123e5cbcd9018ae7285d20fc75b45ea921f`.
- Go: `3fc6259a44c9ccb62393efe1c66e0297b52d25b968e7e10e46bec526b550c48f`.

# Confirmed implementation gap

The previous2e47b2a release added IDs, limits and native API routing, but the metadata projection discarded capabilities/modalities and API-specific capabilities. This follow-up preserves and consumes those fields. It is not another claim that model IDs alone constitute complete capability support.

# Implementation contract

- Retain exact per-plan model cards, nested limits, capabilities/modalities, advertised native APIs and API-specific capability metadata. Never use card-provided URLs as execution origins.
- Distinguish explicit false from absent/unknown. Preserve exact reasoning effort lists and advertised defaults. Do not invent Step-5 effort tiers or sampling flags.
- Keep user output/context choice and current/default/background model settings. Provider defaults remain provider defaults, not fabricated explicit user settings.
- Connect selected-card capabilities to existing adapter/profile/Claude/Codex metadata paths. Clear prior model-derived state on model switches.
- Strip only explicitly unsupported sampling controls on the wire; normalize reasoning tiers in their wire fields. Do not silently delete user tools when a card says tools are unsupported.
- Gemini chat models on the official OpenCode origin use documented provider-translated Messages. Custom origins do not inherit that claim; explicit native/other endpoint overrides remain first. Native card information remains visible independently from the chosen routed API.
- Image-input metadata does not imply arbitrary audio/video/PDF conversion support in the runtime.

# Verification status

- Windows final catalog/card/provider/endpoint/migration/strict-Responses-bridge suite:174 tests pass.
- Reused Linux Python3.11 container: same174 tests pass.
- Codex catalog suite:4 pass; an added card test also renders actual Codex metadata to verify MiniMax default max/exact tiers/image input and Step-5 empty tier list rather than inherited GPT template tiers.
- Architecture contracts/budget:263 tests OK(42 skipped); Ruff passes. Shared model specs/selection/request/identity/timeout:33 pass.
- Installed Codex CLI0.158.0 with an isolated temporary `CODEX_HOME` loaded catalog files through `model_catalog_json`: a routed entry with `default_reasoning_level: null` and `supported_reasoning_levels: []` exited0 and was reported unchanged. Its bundled models all had string defaults, so this explicit acceptance check was required before using an empty tier list for Step-5.
- Actual CLI/API non-stream/stream/tool-loop verification first succeeded for five models and14 upstream POSTs, but exposed a real ordering gap: GPT `top_k` failed strict Responses conversion before the card's explicit-false sampling omission. Added a provider-owned pre-projection omission hook with an identity default; OpenCode removes only card-rejected sampling before strict projection. Other providers keep the original rejection. Final run9 reran with GPT top_k20 present: nonstream and stream succeed, all three explicitly false sampling controls are absent upstream. Five models completed10 real CLI commands and14 successful upstream POSTs, including Gemini nonstream/stream tool-use→tool-result roundtrips. The official provider route was not patched; only the outbound HTTP transport was mapped to a loopback stub, with external socket connections blocked. HOME stayed unchanged. [Full final capture](evidence/model-card-e2e.json), [execution history and boundaries](evidence/e2e-execution.json), [exact source fingerprints](evidence/e2e-source-fingerprints-run9.json).
- Two other observations are distinguished from defects: local Chat sampling reads local config (not arbitrary client input), and Zen's Messages/Responses paths keep the client's explicit per-request max_tokens then bound it to the card ceiling. Saved output32000 remains unchanged. Tests must configure sampling and distinguish saved output from a deliberately larger client request; this follow-up does not silently rewrite those established ownership policies. Publication/install for this follow-up is not yet complete. No real provider generation or live restart is authorized by these tests.
