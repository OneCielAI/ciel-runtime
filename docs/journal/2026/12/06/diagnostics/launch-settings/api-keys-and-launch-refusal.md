---
type: diagnostic-journal
title: Walkie API key check and launch refusal cause
description: Stored credentials verified by fingerprint and live model-list calls; launch refusal traced to the local gateway catalog.
timestamp: 2026-12-06T03:50:00
tags: [api-key, gateway, launch, walkie]
---

# Request

User 2026-12-06: verify the correct API key is restored; the saved settings, especially the API key, look wrong.

# CielAiRouter key (the one Walkie uses)

- Workspace configs never hold credentials (`without_shared_credentials`); every workspace reads the shared `%APPDATA%/ciel-runtime/config.json`.
- Stored key fingerprint `93bbe90891` (length 35). Same fingerprint in the 2026-11-12 backup; the shared file was last written 2026-12-01 07:58, nothing today.
- No other CielAiRouter key exists in any backup (2026-09-18 backups predate the provider; the 2026-10-10 session backup blobs hold no config; `G:/backup/andy` does not exist), and no user environment variable holds one.
- Live check with this key: `GET /v1/models` returned 200 from both `http://127.0.0.1:20128` (23 rows) and `https://ciel-router-01.ezonebot.com` (62 rows).
- Walkie router log `9515` before the freeze (`router.log.1`, 01:18–02:51): 31,514 responses 200, 2 responses 404, no 401/403.
- Conclusion: the stored CielAiRouter key is the working key; nothing to restore.

# Keys missing since the 2026-11-09 wipe

The 2026-11-09 test-run wipe (journal `2026/11/10/diagnostics/config-credential-reset`) deleted every shared credential; the user re-entered some. Still empty now, with values only in the 2026-09-18 09:58 backup:

| Field | Backup value checked | Result |
|---|---|---|
| `providers.meta.api_key` | `GET https://api.meta.ai/v1/models` | 401 `invalid_api_key` |
| `providers.opencode.api_key` | `GET https://opencode.ai/zen/v1/models` | 401 `api_key_expired` |
| `speech.tts.api_key` | not checked; TTS disabled, local service | not restored |
| `remote_instructions.authorization` | not checked; root remote instructions disabled, Walkie uses URL tokens and fetches `unchanged` | not restored |

Restoring meta/opencode would write keys their providers reject, so they were not restored. New keys are needed if those providers are used.

# Why the Walkie launch still stops

- Launch path `runtime_launch.py:734-743`: after `model_cache`, `ensure_current_model_from_provider_list` must find the configured model; otherwise `RuntimeError` and the launcher releases its lease (`launch_lease_release ... cause=RuntimeError` at 03:04:23, 03:04:58, 03:33:19).
- Local gateway `127.0.0.1:20128` lists `_Walkie_P1` but each row has only `id/object/owned_by`, no `capabilities`. The central router returns `capabilities: {tool_calling, thinking, ...: true}` for the same models.
- `providers/cielairouter.py::agent_model_exclusion` drops rows without `tool_calling` and `thinking`, so all 23 local rows are excluded (`model-list-cache.json` written 03:33:26).
- Replay on a TEMP copy of the real profile with the installed theta code printed: `Configured model '_Walkie_P1' for cielairouter is not in the provider catalog: the gateway lists it, but ciel-runtime filtered it out (missing capability tool_calling, thinking).`
- Launches at 01:19 and 01:46 today succeeded through the same gateway. A peer session reported the local gateway restarted around the freeze and runs without its manifest (`runtimeRevision=null`). That the restart removed the capability fields is consistent but not proven.

# Why this session works and Walkie did not

- This session's workspace (`bd5f642b3583`) uses `base_url = https://ciel-router-01.ezonebot.com`. The model catalog therefore comes from the central router, which returns capabilities. Gateway discovery then routes messages to the local node (`cielairouter_gateway_route central=ciel-router-01.ezonebot.com endpoint=http://127.0.0.1:20128`), so the local gateway carries this session's traffic.
- Walkie's `base_url` was the local node itself (`http://127.0.0.1:20128`; already so in the 2026-11-19 backup). It read the catalog from the local gateway. Its log at 01:21 and 01:46 shows `cielairouter_gateway_central central=127.0.0.1:20128 reason=discovery unavailable`.
- The local sidecar `127.0.0.1:20129` returns 503 `gateway_control_unavailable`, so the local gateway serves a fallback list without capabilities. Message routing still works; only the directly-read catalog lost its flags.

# Change (2026-12-06 08:30)

- Walkie `providers.cielairouter.base_url` set to `https://ciel-router-01.ezonebot.com`, the value the working session uses.
  - Verified first on a TEMP copy, then written under the config lock with the repository atomic save.
  - Whole-config compare: nothing else changed.
  - Backup: `repair-backups/walkie-baseurl-20261206-083050/`.
- Replay on a copy of the updated real config with the installed theta code: `selected True`, `current_model _Walkie_P1`.
- No credential was written; the gateway was not touched.
