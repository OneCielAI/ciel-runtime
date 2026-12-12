---
type: release
title: Gate checker reliability release to seven installs
description: 9de902e published to theta and integrity-installed on seven roots without restarting anything.
tags: [work, release, theta]
timestamp: 2026-12-12T03:50:00Z
---

# Published

- Commit `9de902e` (code in `ad9cdc4` and `2eb809a`), pushed to `theta`.
- GitHub "Publish to npm" run 48924434837: every job succeeded (python-minimum,
  quality, unit 1–3/3, unit-real-backend, router, channel, runtime, publish).
- npm `0.2.51-theta.20261212-033711.9de902e`; the tarball's SHA-512 matched the
  registry integrity before install ([published](evidence/release/published-theta.json)).

# Installed (no restart)

| Install | Files checked | Changed | Installed-code check |
|---|---|---|---|
| Registered CIEL_RUNTIME_HOME | 673 | 21 | 33/33 |
| npm global | 673 | 21 | 33/33 |
| Celly (G:) | 673 | 21 | 33/33 |
| Grant (elevated) | 673 | 24 | 33/33 |
| Prody (u41) | 673 | 21 | 33/33 |
| Betty (u42) | 673 | 21 | 33/33 |
| Poseidon (CraftAnything) | 673 | 58 | 33/33 |

Grant and Poseidon were on older builds (9c04b95 and 6785b35), so they changed
more files. Evidence: [local](evidence/release/installed-local.json),
[Grant](evidence/release/installed-grant.json),
[Prody](evidence/release/installed-prody.json),
[Betty](evidence/release/installed-betty.json),
[Poseidon](evidence/release/installed-poseidon.json) and their `-smoke` files.

# Takes effect

Router-side changes load when each router restarts; mod changes (ciel-work,
side-intake) load when each CLI session restarts. Nothing was restarted by
this release.

# Follow-up

The first deploy run installed locally and on Grant, then stopped reading
Grant's result (Windows PowerShell 5 redirect writes UTF-16). The rerun reused
that recorded result and finished the remote installs.
