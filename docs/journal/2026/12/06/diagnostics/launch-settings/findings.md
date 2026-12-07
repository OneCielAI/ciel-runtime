---
type: diagnostic-journal
title: Walkie launch settings and version mismatch
description: Read-only evidence of conflicting launch installations and unexpected selected model.
timestamp: 2026-12-06T04:00:00Z
tags: [launch, settings, theta]
---

# User report

Launching from G:\ciel-walkie showed unexpected settings and no theta version. The user states the selected model must be Walkie P1, not the currently persisted Opus/Sol model.

# Verified evidence

- Workspace identity normalizes both `G:\ciel-Walkie` and `G:\ciel-walkie` to digest `aae7db361c7f`.
- Workspace config currently selects provider `cielairouter`, provider current_model `_Walkie_Opus55-Sol61-Fast`, while `work_main_models.cielairouter` is `_Walkie_P1`. These are different settings; the latter does not prove the launch selection is correct.
- A 2026-11-19 workspace config backup selects `_Walkie_P1` as provider current_model. This supports the historical selection but does not establish when or who changed it.
- Global npm shim points at `@one-ciel-ai/ciel-runtime`. Global and G:\ciel-walkie local npm package.json both report `0.2.51-theta.20261205-232507.1c4a3f5`.
- `.local/bin/ciel-runtime.ps1` instead prefers the user-registered CIEL_RUNTIME_HOME, currently the `.local/share/ciel-runtime-4448e09332e461f1ff8efa203a415599a3dc6408` installation.
- Registered installation runtime_constants.py VERSION is `0.2.51`; npm installation VERSION is `0.2.51-theta.20261205-232507.1c4a3f5`. A direct diff of those files shows only this line differs.
- Both entrypoint ciel_runtime.py hashes are `9529dd25256ef9aa`; config_repository.py and runtime_paths.py hashes also match. This does not establish equality of every file.
- Walkie port 9515 launch logs record the registered installation entrypoint and version `0.2.51` at 03:04. This is direct evidence of an actual non-theta-labelled launch, despite theta npm packages being installed.

# Unknown

The writer and time that changed provider current_model, and the precise shell command-resolution path of the user's latest invocation, remain unverified. No claim that all settings were reset. No causal link to gateway restarts established.

# Actions

Read-only inspection only. No live settings, installed files, channels, or processes changed. Earlier response implying settings were intact solely because a config file exists was corrected.
