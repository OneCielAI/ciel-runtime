---
type: deployment-verification
title: Independent role lanes theta deployment
description: Published 9417bf6 and copied verified source files into three installs without restarting live processes.
timestamp: 2026-12-05T04:30:00Z
tags: [theta, deployment, work, side-lanes]
---

# Published and installed

- Commit: `9417bf6868c6e50bc26fcc7e7407cb933ed5ff74`.
- GitHub Actions run `47475889446`: quality, minimum Python, seven test groups, and publish all success.
- npm theta: `0.2.51-theta.20261205-041515.9417bf6` (verified through `npm view`).
- Andy, Celly and Prody: each install checked 653 source files by hash, changed 9, and backed up replaced files. No process restarted; configuration/channel unchanged. Package metadata was not overwritten by the source-copy installer.

# Live verification remains incomplete

- Andy manual gate receipt `d8327972d6bab70bb26849e7e4b699f15d005f609042b578bb311c82585cabdb`: `stage=received`, `processing=null`, `result=null`, `side_failure=null` after installation.
- Andy still has legacy `checker-active.json` pointing to investigation receipt `b4fc7fb2...`; neither `gate_check-active.json` nor `turn_investigation-active.json` exists yet.
- This proves installation, not activation in the live router/CLI. No live blocker release was observed. A live process reload/restart boundary has not been performed.
- Native mode-health observation during this check was `unavailable`, `reason=router-timeout`, duration 10001 ms, launcher alive and attachment verified. Most recent successful snapshot was separately retained. Do not equate HTTP health with native Work availability.

# References

- [Implementation and isolated native proof](independent-checker-lanes.md).
