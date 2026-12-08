---
type: release-journal
title: OpenCode catalog theta release
description: Publication and installed verification tracked independently from source tests.
timestamp: 2026-12-07
tags: [opencode, theta, release, verification]
---

# Source and publication

- Commit: `2e47b2aedc27b9b30d9ea9b260cfcb30deff77f0`.
- Pushed to the existing work branch and `theta` only.
- Publish run: https://github.com/OneCielAI/ciel-runtime/actions/runs/47967028951 .
- CI completed successfully. `gh run watch 47967028951 --exit-status` returned0; [the exact head/status/conclusion capture](evidence/publish-ci.json) records this commit and `completed/success`.
- npm theta published `0.2.51-theta.20261208-021843.2e47b2a` with the exact `gitHead` above. [Registry metadata](evidence/published-theta.json) retains the exact tarball URL and SHA512 integrity. Metadata was checked before both the original local installation and the remote continuation. Only the published tarball was installed, never the mutable worktree or subsequent model-card changes.
- Source verification and actual loopback CLI/API evidence are in [the implementation record](record.md).

# Installation contract

Wait for the exact npm gitHead and integrity-verified tarball. Use the existing approved install targets, back up before atomic file replacement and reread installed file hashes. Execute installed-code smoke with TEMP config and no real credentials. Do not restart live sessions/routers or alter their selected channel.

Installed verification includes the Console84/Go30 chat snapshot, Go GLM-5.4/MiniMax M4/Qwen4 Max registration, plan-specific API and context/output limits, preserved explicit output, as well as the prior Work smoke.

# Observed installation results

- Existing approved local paths: registered per-user runtime HOME, the existing user npm-global package and the existing `G:/ciel-bridge-service` npm-global package. Each installed666 packaged runtime files, changed8 files via per-file atomic replacement, retained a pre-install backup and reported `restarted=false`. [Local install evidence](evidence/installed-andy-celly.json).
- Existing approved Prody target only: `.12` sandbox `u41` npm-global package. The same tarball passed SHA512 integrity;666 installed file SHA256 values matched and8 files changed; backup retained and `restarted=false`. [Prody install evidence](evidence/installed-prody.json).
- After all installations, the three local targets were read-only rechecked against the same SHA512-verified tarball:666 files each, zero mismatches, all backups exist. [Final local hash recheck](evidence/installed-local-rechecked.json).
- [Local installed-module smokes](evidence/installed-andy-celly-smoke.json) and [Prody installed-module smoke](evidence/installed-prody-smoke.json) all passed using only installed target modules, TEMP state/HOME and `CIEL_RUNTIME_TEST_ISOLATED=1`; inherited runtime/provider variables were cleared. No real credentials, network generation requests or native CLI were used by these smokes.

# Observed installed-module behavior

- Console snapshot84 and Go snapshot30.
- GLM-5.4, MiniMax M4 and Qwen4 Max exist in the Go snapshot. These exact IDs are not present in the Console snapshot; no cross-plan availability is claimed.
- Go GLM-5.4 selects Chat, context1000000/output131072; MiniMax M4 selects Chat, context1000000/output262144; Qwen4 Max selects Messages, context1000000/output262144; SubQ Savant1.4 Free selects Responses, context/output4194304.
- For each Go model, a TEMP profile preserves explicit output32000 and context budget65536 while catalog context/output remain separate. Request normalization bounds oversized output to that model's own ceiling.
- Qwen3.8 Max metadata is plan-specific: Console context262144 versus Go context1000000. Non-chat embedding fixture is excluded from the catalog.
- Prior Work/output checks remain green: legacy `max_rework=100` readable, retired setting refused, output128000 survives preset application and projects as128000 to the child environment, unknown fork state remains `fork_state_unknown`.

# Failed verification attempt and correction

The first local smoke stopped on an incorrect scratch assertion requiring GLM-5.4/MiniMax M4/Qwen4 Max in both Console and Go. Direct installed-module inspection showed Console84 with none of those IDs and Go30 with all three. The smoke was corrected to assert Go registration only, while retaining both snapshot counts and plan-specific Qwen3.8 checks. All three already-installed local targets then passed without reinstalling; only afterward was the pending Prody installation performed and verified. This was a smoke expectation correction, not a product-source change or a claim that the first attempt passed.

# Boundaries

No live session/router was restarted, no selected channel or provider configuration was changed, no real key or provider call was used, and no commit/push was performed during this installation continuation. Running processes retain their existing launch environment; installed-module fixtures do not prove that a live session changed behavior. Subsequent whole-model-card source work is outside this exact2e47b2a installation and was not installed here. Previous5bc8922 installation evidence remains in its separate Work release bundle.
