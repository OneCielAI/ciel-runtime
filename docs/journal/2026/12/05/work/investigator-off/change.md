---
type: operations-journal
title: Turn investigator switched off on clients
description: User order to turn off the turn investigator on every client in use; Andy's Walkie workspace was the only enabled one reachable, its leftover actor was stopped, and the remote hosts were unreachable at the time.
timestamp: 2026-12-06T03:40:00Z
tags: [work, turn-investigation, operations, settings]
---

# Request

User 2026-12-05 (local): "일단 모든 사용하는 클라이언트에 조사액터 기능을 꺼줘." and "조사액터가 너무 자주 실행되는거같아 오버로드가 커", then "앤디세션에서 계속 조사액터가 동작하는데".

# Load measured before the change (Andy, workspace `aae7db361c7f` = `G:\ciel-walkie`, conversation `feeac3ad`)

- Investigation store `sessions/4bfc87437f289fcd98922e69/turn-investigation.json`: version 408, 448 stored item instructions, last round `b59021f36517` pending since 03:05:10Z with 16 items; the 16 retained reports run 2026-12-02 17:22Z to 2026-12-04 20:39Z.
- Main transcript lines (2026-12-01 20:47Z to 2026-12-06): instruction-request notices 15 user messages plus 67 attachments; investigation report notices 16 user messages plus 110 attachments; 58 assistant lines calling `work_side_investigation`.
- `ciel-work:investigator-fresh` actors since 2026-12-05 15:00Z: 13; gaps between starts 1.0 to 235.1 min. Recent actors ran 17 to 45 min each (`c23b076436f4` 00:34–00:52Z, `a33e4b99043b` 01:59–02:44Z, `347671e53ba8` 23:17–00:00Z).

# Change

- Andy router 9515 (`aae7db361c7f`): `POST /ca/work/api/v1/commands/settings-update` key `work_turn_investigation_scopes` value `[]` with the read fingerprint; HTTP 200 `ok=true`; read back `[]`; workspace `config.json` now `{"enabled_scopes": []}` at 2026-12-06T03:24:36Z ([evidence](evidence/andy-9515.json)).
- No other setting, channel or process was changed.

# Checked, no change needed

- Andy: all 69 `workspaces/*/config.json` on this PC; only `aae7db361c7f` had scopes.
- Every running local router answering the Work API: 9385 (Celly, `claude:0b6ed131…`, `[]`, gate minutes 0), 9524, 8872, and 9515 after the change: all `[]`. Celly's one workspace `config.json` is ACL-denied to this account, so its router's REST answer is the evidence ([celly](evidence/celly-9385-before.json)).

# Leftover actor

- `Side investigation bddc87f07824` (agent `ae11faaaf550cdfde`) started 03:05:45Z, before the change, and had issued `mcp__walkie__walkie_read_messages` at 03:08:17Z with no result since.
- Code read: after the switch-off, its renew is refused with `side processing is disabled` (`side_intake_mcp.py` gate-only branch), which is not in ciel-work's `RENEW_REFUSED` list (`side-intake.js:1955`), so the host does not retire an actor already running; its resolve would also be refused.
- At the user's request it was stopped by the owning session `Andy_Main (3)`: Andy's transcript shows `TaskStop {"task_id":"ae11faaaf550cdfde"}` at 03:35:46Z with result "Successfully stopped task".

# Verification after the change

- 2026-12-06T03:42:05Z: Andy investigation store still version 408, `last_at` 03:05:10Z, round `b59021f36517` still `pending` (no new round although the 30-minute in-flight window ended at 03:35:10Z and the 10-minute interval had passed), 0 `investigator-fresh` actors created in the Walkie project since 03:24:36Z, workspace config `{"enabled_scopes": []}`.

# Not reached

- Prody and Betty (`100.64.0.12`), KOBE and robert (`100.64.0.14`): SSH port 1004 timed out at 03:25Z and again with a 30 s connect timeout; ping to 100.64.0.1/.12/.14 failed while the local `Ciel Bridge` adapter (100.64.0.4) reported Up. Cause not established; nothing on the bridge was touched. The reachability monitors later expired without reaching them; their settings remain unknown and unchanged.
