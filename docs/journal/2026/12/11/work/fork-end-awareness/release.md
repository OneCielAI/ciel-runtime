---
type: release
title: caa4823 release to five targets
description: Published theta caa4823 installed hash-verified to local, npm global, Celly, Prody and Betty; smoke 27/27 each; no restart.
timestamp: 2026-12-11
tags: [release, work, theta]
---

# Published

- `caa4823` pushed to `origin/theta` (fast-forward from `63ba9f3`).
- GitHub "Publish to npm" run `48861282034` succeeded, all test jobs then publish.
- Version `0.2.51-theta.20261211-200209.caa4823`.

# Installed (hash-verified tarball, no restart)

| Target | Checked | Changed | Smoke |
| --- | --- | --- | --- |
| Local home | 670 | 11 | 27/27 |
| npm global | 670 | 11 | 27/27 |
| Celly `G:/ciel-bridge-service` | 670 | 11 | 27/27 |
| Prody (u41) | 670 | 11 | 27/27 |
| Betty (u42) | 670 | 11 | 27/27 |

New smoke checks: `parked_fork_end_notice`, `main_role_and_review_checks`, `gate_checker_main_tools`.

Ganti was not installed: its install path is ACL-denied to this user, and it still runs `9c04b95`. Every running session gets this code after its next restart.
