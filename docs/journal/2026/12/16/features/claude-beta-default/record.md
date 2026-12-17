---
type: Implementation journal
title: Claude Code experimental beta launch default
description: Project the requested beta flag uniformly across Ciel-managed Claude Code launches.
timestamp: 2026-12-16
tags: [claude-code, launcher, environment]
---

# Goal

Every Ciel-managed Claude Code startup, including native Anthropic, router and direct gateway, must get `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=0`. This is a child environment setting, not a new command-line option or a change to upstream beta filtering. Running sessions are not restarted.

# Baseline

The launch projection set `1` on routed launches except when Workflow was enabled, and the native launch dropped the setting entirely. [Claude Code gateway protocol](https://code.claude.com/docs/en/llm-gateway-protocol#disable-pre-release-capabilities) documents `1` as the switch to disable pre-release capabilities.

# QA

- Isolated environment and route regression: 148 tests passed; combined final focused run 197 tests passed.
- Actual `ciel_runtime.py env`: native Anthropic, routed Anthropic and vLLM all printed `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS="0"`.
- Actual native startup through the Ciel launcher into Claude Code 2.1.351: exit 0. An isolated wrapper captured the child environment as `0`, then executed the real Claude `--version` command. No model inference or real credentials used. A parent value of `1` was replaced by `0`.
- Driver/result: local scratch `C:/Users/djlov/.claude/jobs/7e3fe3d7/tmp/claude-beta-cli-evidence-final/result.json`. Earlier attempts failed because the harness omitted Windows HOME/USERNAME or used `cli env` instead of the top-level `env` command; these were harness failures and corrected. A real-home hash changed during the earlier run; attribution was not established because other live sessions write that file, so no unchanged-home claim is made.

# Status

Implementation and native startup verified. Release and installed checks pending.
