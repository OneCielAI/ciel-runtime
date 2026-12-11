---
type: release
title: 9c04b95 release to five targets
description: Published theta 9c04b95 installed, hash-verified, to local, npm global, Celly, Prody and Betty; smoke 24/24 each; no restart.
timestamp: 2026-12-11
tags: [release, work, theta]
---

# Published

- Commit `9c04b95` pushed to `origin/theta` (fast-forward from `8dfb059`).
- GitHub "Publish to npm" run `48821262746` succeeded. All nine test and quality jobs passed, then publish.
- Version `0.2.51-theta.20261211-162435.9c04b95` (`evidence/release/published-theta.json`).

# Installed (hash-verified tarball, no restart)

| Target | Checked | Changed | Smoke |
| --- | --- | --- | --- |
| Local home (`CIEL_RUNTIME_HOME`) | 670 | 15 | 24/24 |
| npm global | 670 | 15 | 24/24 |
| Celly `G:/ciel-bridge-service` | 670 | 15 | 24/24 |
| Prody (u41) | 670 | 15 | 24/24 |
| Betty (u42) | 670 | 15 | 24/24 |

New smoke checks in this release:
- `main_edit_refusal_removed`: `register.js` and `texts.generated.js` have no `mod_main_delegates`, and `work_workflow_main_delegates` is not a settable key.
- `delayed_slot_preemption`: `WorkParallelStore.reserve` accepts `preemptible`, `_preemption_victim` exists, and the mod has `withDelayedLaunchLock`.

# Effective after restart

A running router or CLI keeps the old modules in memory. Each session gets this code after its next restart. Ganti's install path is ACL-denied, so it was not installed.
