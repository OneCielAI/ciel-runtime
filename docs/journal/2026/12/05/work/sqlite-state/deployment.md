---
type: deployment-record
title: Work Side SQLite theta deployment
description: Publication of theta 151bfd3 and its source installation on Andy, Celly and Prody, with agent notices; no live activation.
timestamp: 2026-12-05T10:15:00Z
tags: [sqlite, theta, deployment, andy, celly, prody]
---

# Publication

- Commit `151bfd345d589623ccf996179f2aea03d551ae8f` pushed to `origin/theta` (fast-forward from `3aec6d8`).
- GitHub Actions `Publish to npm` run `47505158726`: every job succeeded — quality, python-minimum, unit 1/3·2/3·3/3, unit-real-backend, router, channel, runtime, publish.
- npm dist-tag `theta` = `0.2.51-theta.20261205-095620.151bfd3`.

# Source installation (no restart)

| Host | Target | Checked | Changed | Backup |
|---|---|---|---|---|
| Andy | `C:\Users\djlov\.local\share\ciel-runtime-4448e09332e461f1ff8efa203a415599a3dc6408` | 666 | 54 | `runtime-before-151bfd3-8ff7933c…` |
| Celly | `G:\ciel-bridge-service\.npm-global\node_modules\@one-ciel-ai\ciel-runtime` | 666 | 54 | `runtime-before-151bfd3-8df5a638…` |
| Prody | `C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime` (SSH) | 666 | 54 | `runtime-before-151bfd3-3e948229…` |

Every installed file was SHA-256 checked against the commit archive after copying. No process restarted; configuration and channels unchanged.

# Agent notices

- Andy_Main: cross-session message delivered to its inbox (msg `553e5f31-840e-4037-914c-fe0745d49519`).
- Celly: `/ca/channel/notify` on port 9385 returned `ok=true`, id `18542`.
- Prody: `/ca/channel/notify` on port 9592 (pid 5536) returned `ok=true`, id `9337`.

These are submission acknowledgements, not proof that an agent read the notice.

# Second increment: theta `3d0a76e` (archive reads + wider guard diagnostics)

- Commit `3d0a76eac287118f4a426911d5b8b1104a1daad7` → `origin/theta`; `Publish to npm` run `47545435986` all jobs succeeded; npm `theta` = `0.2.51-theta.20261205-172155.3d0a76e`.
- Installed (no restart): Andy `runtime-before-3d0a76e-6eba09ac…`, Celly `runtime-before-3d0a76e-76125b59…`, Prody `runtime-before-3d0a76e-d9ded9a5…`; 666 files hash-checked, 11 changed each.
- Notices: Celly `/ca/channel/notify` on 9385 returned `ok=true`, id `18624`.
- **Prody notice not delivered:** measured over SSH at 2026-12-05 ~17:40Z that no Prody router is running — `router-instances/9592-c53b7c787223` has no `router.pid`, its last write is `2026-12-05T09:07:39`, and `GET http://127.0.0.1:9592/health` is refused ("Unable to connect to the remote server"). The files are installed; the notice has no live channel and was not queued anywhere else.
- **Andy notice not delivered for this increment:** the `Andy_Main (3)` peer session is no longer listed (`ListAgents` shows only `node gateway windows setup`), so the cross-session send failed with `No agent named 'Andy_Main (3)' is reachable`. The earlier session had acknowledged the `151bfd3` notice and said it would defer restart while its forks ran.

# Activation status

Installed code loads only after each session/router restarts. Installing changes no data: Work/Side state stays in JSON until `migration-apply` runs on each device, and that call is refused while any other router process on the device is live. No restart and no migration-apply was performed on any live host.
