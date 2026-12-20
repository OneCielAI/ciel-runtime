---
type: Release journal
title: OpenCode roundtrip theta publication and installed verification
description: Track publication and local deployment of the verified OpenCode tool-name repair.
timestamp: 2026-12-20
tags: [theta, release, opencode]
---

# Goal

Publish the [verified repair](record.md) and Work operating-skill update to theta, then install the exact published package on the four local installations while preserving existing overlays. Verify installed code and router adoption without restarting CLI sessions.

# Status

Published `0.2.51-theta.20261220-072426.3dc09d1`, gitHead `3dc09d174b823b9847dc0af70ced48b41a83d00c`. All ten workflow jobs, including publication, succeeded in [CI run 50594572046](https://github.com/OneCielAI/ciel-runtime/actions/runs/50594572046). See [CI evidence](evidence/publish-ci-3dc09d1.json) and [npm metadata](evidence/published-3dc09d1.json).

# Installed-package QA

All four local installations (HOME, npm-global, Celly, Grant) were updated from `c64b077` to the exact published version. Each changed 11 files with backups. The HOME installation retained its three existing `work_parallel*.py` overlays. See [installation plan](evidence/installed-plan-3dc09d1.json) and [applied installation evidence](evidence/installed-3dc09d1.json).

Each installed package passed four isolated real-router socket cases and its bundled Work operations skill matched the source: [HOME](evidence/installed-home-e2e.json), [npm](evidence/installed-npm-e2e.json), [Celly](evidence/installed-celly-e2e.json), [Grant](evidence/installed-grant-e2e.json). These tests used stub credentials and temporary configuration, not live provider credentials.

# Live router adoption

The ownership-checked `restart-router` command was invoked for reachable local routers. See [command results](evidence/router-adoption-3dc09d1.json) and [final health readback](evidence/router-final-health-3dc09d1.json).

| Port | Workspace | Result |
| --- | --- | --- |
| 9466 | H:/ciel-kimbob | New theta confirmed, PID 87032 |
| 9468 | F:/omini-router | New theta confirmed, PID 17696 |
| 9469 | E:/test1 | New theta confirmed, PID 29880 |
| 9465, 9467 | Previously registered local workspaces | Offline before restart; no process signalled and no new router started |
| 8872 | Grant | Restart command failed before signalling: PermissionError reading sandbox account workspace config; existing PID 81940 still serves `c64b077` |

# Completion boundary

npm publication, four package installations and sixteen installed socket checks are complete. Three reachable user-account routers adopted the new version. **Live rollout is not fully complete:** Grant's installed files are current, but its existing router remains on the previous version. Its own sandbox account must invoke `ciel-runtimectl restart-router --reason "deploy theta 3dc09d1"` to use the supported ownership-checked path. No ACL was changed, CLI session restarted, or manual process termination used to bypass this failure.
