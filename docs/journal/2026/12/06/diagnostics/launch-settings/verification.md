---
type: verification-journal
title: Theta installation and selected model restored
description: Verified all launch paths and preserved unrelated settings during repair.
timestamp: 2026-12-06T03:25:00
tags: [theta, restoration, verification]
---

# Repair

- Backup: `%APPDATA%/ciel-runtime/repair-backups/walkie-20261206-032343/` (private config snapshot and original constants file; not committed).
- Copied only runtime_constants.py from the already-installed verified theta npm package to the registered runtime HOME. No installer deletion and no channel change.
- Updated only `providers.cielairouter.current_model` in workspace `aae7db361c7f` to `_Walkie_P1`, under the existing exclusive file lock and JsonConfigRepository atomic-save path.
- Compared the entire parsed pre/post configuration with this one value normalized: equal. No other setting or credential changed.

# Executed verification

- Post-repair comparison of 623 runtime files between registered HOME and theta npm installation: zero differences.
- Executed all three real PowerShell CLI entrypoints with command `version`: registered .local/bin, global npm, Walkie node_modules/.bin. All exited 0 and printed `ciel-runtime 0.2.51-theta.20261205-232507.1c4a3f5`.
- CLI checks used a new TEMP config, removed inherited CIEL_RUNTIME_* variables and set CIEL_RUNTIME_TEST_ISOLATED=1. No real upstream requests or credentials.
- Read back actual Walkie config after CLI checks: `_Walkie_P1`; all unrelated values still equal to backup.
- No user process or router was killed or restarted.

# Limits and cause

The exact writer that changed the model and the version constant is not identified. Confirmed installation inconsistency was repaired; do not attribute it to a specific updater without evidence. Existing in-memory sessions were not restarted, so this verifies installed next-launch behavior and persisted selection, not a newly started interactive Walkie session. CLI text is the execution evidence; no interactive menu screenshot was captured in this repair.
