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

Pending actual publication, installation and installed-code verification.
