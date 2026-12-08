---
type: release-journal
title: Complete OpenCode model cards theta release
description: Exact published artifact and four approved installation targets with installed capability verification.
timestamp: 2026-12-07
tags: [opencode, model-cards, theta, release, verification]
---

# Source and publication

- Source commit: `8e3336d2bb5e3abd72f84e5059329ac4a01393cb`.
- Pushed to existing work branch and theta only.
- Publish run: https://github.com/OneCielAI/ciel-runtime/actions/runs/47995005965 .
- Initial CI failed only `test_facade_ports_share_one_binding_without_live_launch`: entrypoint had4981 lines against the existing4980 maximum. All other jobs, including real-backend/router/runtime/channel/Python-minimum, passed; publish was skipped. This commit was not published or installed.
- The provider pre-projection callback is now wired inline in the existing composition function rather than through an extra facade helper. Entrypoint4979 lines; no assertion or architecture budget was weakened. Focused regression and actual Linux CLI are rerun before the next release.
- Source and actual CLI/API verification: [implementation record](record.md).

# Installation contract

Only after all CI and npm publication succeed, verify exact gitHead and tarball SHA512 integrity. Install that published artifact, not mutable source, into the four already approved paths. Preserve per-install backups, replace files atomically and reread every installed SHA256. No live session/router restart, real credentials, real generation or selected-channel changes.

Installed TEMP-only smoke must verify model capabilities, exact effort lists/defaults, false sampling omission, Gemini official-origin translated Messages/native metadata separation, GPT pre-projection top_k omission with strict Responses conversion and previous Work/output regressions. Preserve earlier2e47 installation evidence separately.

# Observed outcomes

- Corrective commit: `c0b7406e8491e63d7e46544b578919e36745ab79`.
- New publish run: https://github.com/OneCielAI/ciel-runtime/actions/runs/48007004217 .
- Local corrective regression:24 facade tests plus74 card/bridge tests passed; Linux24 facade tests and the actual five-model CLI nonstream/stream/tool-loop capture passed with HOME unchanged. Evidence: `evidence/ci-fix-windows.log`, `evidence/ci-fix-linux-cli.log`, `evidence/ci-fix-cli/model-card-e2e.json`.
- Final CI completed successfully and npm published `0.2.51-theta.20261208-072024.c0b7406` with exact gitHead `c0b7406e8491e63d7e46544b578919e36745ab79`. The single verification/install chain exited0. [CI proof](evidence/release/publish-ci.json), [registry version/tarball/SHA512](evidence/release/published-theta.json).
- All four approved targets (registered user runtime HOME, existing user npm-global package, G:/ciel-bridge-service npm-global package, Prody .12/u41 npm-global package) verified666 packaged file hashes each, changed8 files each, retained backups and reported `restarted=false`. [Local installation](evidence/release/installed-andy-celly.json), [Prody installation](evidence/release/installed-prody.json).
- All four installed-code TEMP smokes passed: Console84/Go30 capability/modality projection, MiniMax sampling omissions/defaultmax/exact generated Codex tiers, GLM vision/low-high-max, Step empty tiers/null default, Gemini official translated Messages and custom native distinction, GPT false sampling omission before strict Responses conversion, and previous Work/output128000/unknown-fork regressions. [Local smokes](evidence/release/installed-andy-celly-smoke.json), [Prody smoke](evidence/release/installed-prody-smoke.json).
- No real generation/network provider calls, native CLI launch, live session/router restart, provider setting change or selected-channel migration occurred in installed smokes. Existing running processes retain their launch environment; installation is not a claim of live-session refresh.

# Completion QA

2026-12-08: source regression and actual CLI/API effects verified; full CI/npm publication verified; exact published artifact installed and installed capability behavior verified in all four approved locations. Private account-only Console cards remain inaccessible without login and are not claimed inspected. Arbitrary audio/video/PDF conversion and Chat top_k forwarding were not added; those input/parameter implementation boundaries remain distinct from preserved model-card metadata.
