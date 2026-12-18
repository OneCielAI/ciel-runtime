---
type: Repair journal
title: Workspace-independent credentials and the runtime-wide crash
description: Make API keys and the log level per-workspace settings, and stop agents from ending every ciel-runtime process with a name-pattern kill.
timestamp: 2026-12-18
tags: [config, credentials, workspace, sglang, crash, process-kill]
---

# Goal

User 2026-12-18 asked for two things. Both fixes must be verified, then deployed locally and to theta.

1. Choosing SGLang and its API key in one workspace changed the key in every other workspace. Every setting must be independent per workspace.
2. Image #103: the runtime crashed with "Connection refused (ECONNREFUSED) · retrying… attempt 5/9", and the user had to relaunch with `ciel-runtime --continue`.

# 1. Credentials were global by design

## Measured

`WorkspaceConfigRepository`, introduced in 2588ee6 on 2026-08-14, kept settings per workspace but stored every credential field only in the global `%APPDATA%\ciel-runtime\config.json`. `docs/Configuration.md` stated that every workspace uses the latest global value.

Read-only scan of the live profile, using fingerprints only and never values:

- The global file holds one SGLang `api_key`.
- Four workspaces select `sglang` with different `base_url`s: 3872555c92df, d167f30b8fa4 and e033df3994a6 use port 33000; 7999f7d25fa1 uses port 30000.
- None of the 68 workspaces has its own credential storage.

## Change

`config_repository.WorkspaceConfigRepository` now stores credentials in `workspaces/<id>/config.credentials.json` (mode 0600).

- **Seeding:**
  - A workspace without that file seeds it once from the global file's credentials, so an upgrade keeps the key the workspace used until now.
  - It also takes any non-empty credential still persisted in its own `config.json`.
- **Global file:** never written from a workspace.
- **Built-in placeholder keys** (for example vllm `dummy`) still apply to providers a workspace never stored.
- **Concurrent edits:** the existing stale-edit rules (`merge_changed_credentials`) now apply within one workspace's file, under a per-file lock.
- **Session backup:** classifies `config.credentials.json` as a secret file.
- **Statusline:** merges this workspace's credential file, so key-rotation counts stay right.
- **Log level:** also per workspace now, in `workspaces/<id>/log-level`.
  - The global `log-level` remains only as the seed.
  - `DEFAULT` in a workspace file is an explicit reset that ignores the seed.
  - The router startup line names the source.
- **Docs:** `docs/Configuration.md` now describes per-workspace credentials.

## QA

- `test_config_repository`, 18 tests:
  - new SGLang two-workspace isolation test: alpha's key change leaves beta and the global file unchanged; a later workspace seeds from the global file, not from alpha
  - hand-edited credential moves into the workspace file
  - same-workspace stale rotation is kept
  - conflicting stale edit fails closed
  - explicit delete
  - partial save keeps every key
- `test_workspace_log_level`: 2 tests.
- **Copy of the live profile under TEMP** (global plus the 3872555c92df and 7999f7d25fa1 configs):
  - both seeded the same fingerprint
  - setting a Test1-only key changed only 3872555c92df
  - the global bytes were unchanged
  - no `api_key` remained in either workspace `config.json`
  - the live profile was not written

# 2. The crash in Image #103

## Measured

- At 23:55:29–23:55:42 local (05:55Z) the routers of five workspaces exited within 13 s and were respawned by their launchers (`router_lifetime_restart reason=router_process_exited`): 9467, 9468, 9466, 9524 and 9510 (`owner_dead`).
- No Windows Error Reporting or Application Error event, no Defender event, and no faulthandler record (the router `router-fault.log` shows only the new starts).
- No install-target file changed after 21:16. The last hotfix install happened at 21:16 local, 39 minutes earlier.
- At 23:55:06 local the Test1 fork `a7891ed9829d4c463` (agent transcript under `E--test1/ea91d74c…/subagents/`) ran this PowerShell command (from the router's `tool-calls.jsonl`):

  `Get-Process python* | Where-Object { $_.CommandLine -like '*extract_controllers*' -or $true } | Stop-Process -Force`

  The `-or $true` makes the filter match every `python*` process on the machine, and every ciel-runtime router and launcher is a `python.exe`.
- The tool result, recorded 50 s later, reads: "killed while Claude Code was shutting down".

The fork's own command ended every ciel-runtime router and launcher on the machine at once. That is the observed cause of this crash and of the ECONNREFUSED retries. This is not a router fault.

## Change (guidance only; no block added)

- `ROUTED_COMPAT_PROMPT`, the system prompt of every routed Claude session including forks: stop only processes you started, by PID or task ID; never use a name pattern or an always-true filter. It also explains why.
- `mod_fork_rules` carries the same rule in Korean.
- Main Work instructions are not lengthened, because they are bounded below 4000 characters. Routed main sessions get the rule from the system prompt.

## QA

- `test_runtime_constants` asserts the rule in the routed prompt and the fork rules.
- `test_work_texts` passes.
- `claude plugin test`: ciel-work 136/0 and ciel-work-gate 11/0, with two consecutive clean runs. One earlier run had a 5 s timing failure in an unrelated gate-checker test that did not reproduce.

# Follow-up: real CLI path and saved-location wording (2026-12-18)

The user asked again to make every setting workspace-independent, so the isolation was checked through the real module rather than the repository class alone.

- **Setup:** a temp profile with two launch folders, A and B. Each set a different SGLang key through `ciel_runtime.store_api_key_config`, the CLI and menu entry point.
- **Result:**
  - Each workspace read back its own key fingerprint (A adc950f1, B 1fa7a66d).
  - Each got its own `config.credentials.json`.
  - No key appeared in either workspace's `config.json`, and no global file was created.
- **Fix:** "Saved … in <path>" used to name the workspace `config.json`. It now names that workspace's `config.credentials.json`, where the key actually is.
- **Remaining global reads are all first-load seeds or fallbacks, and nothing writes them back:**
  - the workspace repository seed (`fallback_path`)
  - the credential seed (`shared`)
  - the statusline fallback when a workspace has no config
  - the web-backend import read
- **Tests:** credential_management, api_key_rotation, config_repository, architecture_contracts, compaction_binding and credentials pass on Windows and Linux.
- **Deploy:** 3f0fb8e was published to npm theta as `0.2.51-theta.20261218-085447.3f0fb8e`; the gitHead matches.
- **Installed:** home, npm global, Celly and Grant (elevated).
- **Installed smoke** (`installed_smoke_3f0fb8e.py`, run as real child processes in two launch folders) passed all 9 checks on every target:
  - distinct workspaces and distinct keys;
  - A's key survives B's write;
  - two credential files;
  - no key in either `config.json` or the global file;
  - the "Saved" line names the credential file.

# Full suite

- **Linux Python 3.11, every unit test file judged by exit code:** 685 files. The two real-backend suites are excluded.
  - Two first-run failures read journal evidence files that the test copy had left out: `test_wait_boost_pytest_bridge` and `test_work_parallel_superseded_visibility`.
  - With those files added, both pass, so all 685 pass.
- **Mid-change catches** in the same Linux run, both fixed before the commit:
  - The architecture contract caps a port dataclass at 10 fields. The log-level fallback therefore moved into `RouterServerConfig`.
  - `test_log_level` now patches the workspace path as well.
- **Windows:** config, log level, router server, runtime constants, work texts, statusline, session backup, runtime paths and architecture contracts all pass.

# Not claimed

- Native Anthropic (non-routed) main sessions do not get the routed prompt. Only Work forks there get the rule.
- A command can still kill processes. This is guidance, per the no-unrequested-restrictions rule.
- Global caches stay global because they are keyed by provider, base_url and key state, not by workspace choice: the model list cache, model registry, Ollama catalog, launch state (per cwd), web-access accounts and the Colab worker vault.
