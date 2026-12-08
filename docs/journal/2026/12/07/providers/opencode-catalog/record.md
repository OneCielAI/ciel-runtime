---
type: implementation-journal
title: OpenCode Console and Go catalog refresh
description: Official chat-model additions, schema projection and isolated CLI routing evidence.
timestamp: 2026-12-07
tags: [opencode, catalog, protocols, limits, verification]
---

# Request and sources

User requested adding newly available OpenCode models. Public unauthenticated catalogs were compared with the previous 2026-11-15 snapshot:

- https://opencode.ai/inference/v1/models — 111 total rows, 84 chat rows; ten new IDs relative to the old snapshot.
- https://opencode.ai/inference/go/v1/models — 36 total rows, 30 chat rows; eight new IDs.
- https://opencode.ai/docs/zen/ and https://opencode.ai/docs/go/ — service/protocol and access boundaries.

Minimal official rows, including excluded model types, are retained in `tests/fixtures/opencode-catalog-20261207.json`. No account key or real generation request was used.

# Changes

- Exact plan-specific chat snapshots retain official limits, advertised API names and recommended API. Historical protocol maps preserve stored-model routing and freeze the historical migration input.
- Additive migration updates already-migrated installations without deleting current/custom IDs or overwriting custom URL, endpoint overrides, keys or background-model settings. The old migration's previous behavior remains bounded to its old snapshot.
- OpenCode adapter hooks project nested context/input/output limits. Selected-model live metadata can override the snapshot protocol; explicit endpoint overrides still win. No catalog-provided URL becomes an upstream origin.
- Catalog capacity and output ceiling are distinct from the user's context budget and explicit/native output choice. Profile application retains those choices; request normalization bounds known output fields to the matching model's published ceiling. Unknown-model requests do not inherit another model's ceiling.
- Normal and public catalog fetches use the same non-chat filter. Explicitly excluded stored/current IDs are not re-added to the returned chat picker; their saved configuration is not deleted. Exclusion reasons are cached.
- Responses support badges now match the existing routing implementation. Gemini/generate-content/interactions remain unsupported; no new protocol or access-identity behavior was introduced.

# Verification

- Windows focused router suite: 98 tests pass; shared projection: 2 pass.
- Windows shared model specs/selection/request identity/timeouts: 33 pass; registry/selection/cache: 9 pass.
- Reused Linux Python 3.11 container: same focused router suite, 98 pass.
- Architecture contracts/budget:263 tests,221 executed pass and42 skipped. Final legacy-profile reuse refactor:20 focused tests pass.
- Actual app entrypoints, not just imports: `ciel_runtime.py cli models`, `cli model MODEL`, and `serve`, driven with a loopback catalog/generation stub. GLM-5.4 reaches Chat, Qwen4 Max reaches Messages, SubQ Savant 1.4 Free reaches Responses; all return STUB_OK. Saved explicit output remains 32000; capacities are 1000000/1000000/4194304; outgoing limits do not exceed their own catalog ceiling.
- Catalog outage fallback includes newly registered models and a private user model. Configured custom/legacy models are merged by existing policy, so the displayed count is not claimed to equal the official snapshot count.
- Linux real-app evidence: [final CLI/API capture](evidence/linux-cli-final3/cli-e2e.json). Host HOME is not mounted; the container HOME hash guard remains unchanged.
- Earlier Windows real-app pass reached all three successful routes but the HOME hash guard changed. Attribution was not established, so that run is not counted as clean-isolation success. Its original capture remains [here](evidence/cli-e2e.json); verification was rerun with an isolated child HOME in the host-unmounted Linux container.
- Initial integration failures were missing in-progress snapshot exports, a changed context notice assertion, and an extra notice for the legacy Union Alpha profile; all were corrected before the green suites above. Initial Docker copies used wrong/converted paths and ran no tests; the successful run used the verified source path with path conversion disabled.

# Boundaries

Snapshot availability does not prove account/region access. Free-tier restrictions are not bypassed. No real keys, paid calls, live router/session restart, default-model replacement or sampling/effort expansion. OpenCode changes are local source changes until separately recorded publication; previous Work theta deployment has its own release journal.
