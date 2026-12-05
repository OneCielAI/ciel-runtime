---
type: implementation-journal
title: Side-fork model for the gate checker and investigator
description: Gate checker and turn investigator actors now run on work_side_intake_model, like the SSE side actor, and the setting label names all three.
timestamp: 2026-12-05T19:30:00Z
tags: [work, side-intake, gate-check, turn-investigation, models]
---

# Request

User 2026-12-05: "게이트 체커, 인베스터등 사이드 액터 모델사용으로 변경할것" — the gate checker and the turn investigator must use the already-configured side actor model (`work_side_intake_model`), not main's model.

# Measured before

- `work_fork_models` exposes a `side` slot (`work_side_intake_model`); `ciel-work-gate`'s `turn.step` matched `FRESH_SIDE_TYPE`, `FRESH_CHECKER_TYPE` (`ciel-work:gate-checker-fresh`), `FRESH_INVESTIGATOR_TYPE` (`ciel-work:investigator-fresh`), and `fork` inside `sideShape()`, provided the spawn description matched `^Side SSE [0-9a-f]{12}( main-model)?$`.
- Because `side-intake.js` previously spawned all three roles with the same `Side SSE <12 hex>` description, gate checker and investigator already fell under `kind: 'side'` when `work_side_intake_model` was configured (confirmed in Andy workspace `aae7db361c7f` router logs: `work_side_gate_check` followed by `upstream_direct_request ... model=_API_KEYS-SSE-1`; an earlier verbal answer that said `classify()` excluded them was incorrect and is corrected here). When `work_side_intake_model` is unset, `slotNames(state, 'side')` returns `null` and the actor inherits main's model.
- Measured with the repo harness against the pre-change gate module: an actor described `Side SSE …` got `model-side`, whereas the same actor types described by role (`Side gate-check …`, `Side investigation …`) fell back to `ciel-runtime-p-main`. In addition, `ciel-work/hooks/register.js`'s `sideNamed` look-alike guard only blocked `^Side SSE `, and the setting label/docs named only "SSE".

# Change

- `side-intake.js`: actors are named by role — `Side gate-check <12 hex>`, `Side investigation <12 hex>`, `Side SSE <12 hex>` (`SIDE_ACTOR_PREFIX`); a `" main-model"` retry suffix is unchanged. `SIDE_ACTOR_DESCRIPTION` accepts all three prefixes, and the SSE prefix stays accepted so an actor spawned by an earlier build is still recognized. Ownership checks (`ownedSide`) use the new pattern.
- `ciel-work-gate/register.js`: `SIDE_DESCRIPTION` accepts the three role prefixes, so role-named gate checker and investigator actors are explicitly classified `side` and get the `side` model slot through the existing `turn.step` path. Permission rules are unchanged.
- `ciel-work/hooks/register.js`: `sideNamed` reserves `^Side (?:SSE|gate-check|investigation) ` so unauthorized look-alike spawns using the new role prefixes are denied before Work policy reads.
- Setting labels: `work_side_intake_model` is now "Side actor model (SSE, gate checker, investigator)" (ko: 사이드 액터 모델) in `recent_menu_text.py` and `work_settings_menu.py`; `docs/CLI-Reference.md` states the scope and the retry rule.
- `work_live_settings` already applies model changes from the next request of each fork; no router change was needed.

# Verification

- `tests/test_work_fork_gate.py` (41 passed) with the new `fork_model_checker_and_investigator_use_side_slot` scenario: checker `model-side`, investigator `model-side`, ` main-model` retry `ciel-runtime-p-chosen`, legacy SSE-prefixed actor `model-side`.
- `tests/test_work_mod_write_gate.py`: the pump scenario now also claims a gate-check receipt and asserts `Side gate-check aaaaaaaaaaaa` (harness gained `prompt.compose` so the fresh types register); `side-failed-proof-denied` asserts unauthorized `Side gate-check ...` and `Side investigation ...` spawns are denied under parallel `off`/`on`/`unavailable` (verified failing on HEAD `register.js`, passing on the new code).
- `claude plugin test ciel_runtime_support/claude_mods/ciel-work`: 115 pass, 0 fail (updated `investigation.test.ts` expectation to the role prefixes). `claude plugin test ciel_runtime_support/claude_mods/ciel-work-gate`: 3 pass, 0 fail. `claude plugin validate` passed for both mods.
- Windows: 659 tests OK (skipped=75) over the mod, menu, parity, settings, architecture, texts, side intake, side-intake MCP, HTTP operator errors, and side SQLite repository suites. Linux container (`ciel-runtime-test-py311`): 659 tests OK (skipped=75). `ruff` and project metadata checks passed.

# Deployment (theta `7daf822`)

- Commit `7daf8223ab1e6b5729c74336f663051103ca8211` pushed to `origin/theta`; `Publish to npm` run `47575398031` concluded `success` for every job (python-minimum, quality, test channel/runtime/router/unit 1-3/unit-real-backend, publish). npm `theta` = `0.2.51-theta.20261205-223032.7daf822`, `gitHead` `7daf822…`.
- Installed with hash verification, no restart (666 files checked, 7 changed each):
  - Andy `C:\Users\djlov\.local\share\ciel-runtime-4448e09332e461f1ff8efa203a415599a3dc6408`, backup `runtime-before-7daf822-94b26c6c…`.
  - Celly `G:\ciel-bridge-service\.npm-global\node_modules\@one-ciel-ai\ciel-runtime`, backup `runtime-before-7daf822-15f1cf4d…`.
  - Prody `C:/ProgramData/aap-win/sandboxes/u41/home/prody-ai/.npm-global/node_modules/@one-ciel-ai/ciel-runtime`, backup `runtime-before-7daf822-173d6fda…`.
- Notices:
  - Prody: router on port 9592 (pid 12076) `/ca/channel/notify` returned `ok=true`, id `9364`.
  - Andy: cross-session message to `Andy_Main (3)` accepted into its inbox (msg `f984c9da…`); read not yet confirmed.
  - Celly: the first `POST http://127.0.0.1:9385/ca/channel/notify` (~22:44Z) timed out after 15 s with no response, and `GET /health` on 9385 gave no response within 10–15 s until 22:46:35Z (then `200` in 2.9 s) while pid 9196 kept listening (7 `CloseWait` sockets observed). Notifications are `private_runtime`, so `/ca/channel/messages` cannot show whether the first one was stored. One marked resend ("재전송 … 중복 시 하나는 무시") returned `ok=true`, id `18674`, in 0.6 s at 23:04:59Z. Whether the first attempt was also stored is unknown.
  - During the resend, local process launches on this PC (bash `cat`, PowerShell `Get-Date`, python) did not finish for several minutes and all completed together at 23:04:59Z; the cause was not established.

# Not verified

- The real-load gate (a live Claude Code process loading the mod and an actual checker spawn taking `model-side`) has not been run; it needs a live session restart, which this work does not do. The evidence here is hook-level, not a live actor's request.
