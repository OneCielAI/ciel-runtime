---
type: code-review
title: Review of Andy 9ff6b08 (166788 host-written side ACK)
description: Read-only review of Andy report 172186. Tests reproduced; spec gaps listed against runtime-side-prompt.md H1-H7.
timestamp: 2026-12-07T06:30:00Z
tags: [side-intake, walkie, ack, review]
---

# Scope

- Commits ad2b420 -> d78a3b2 -> 9ff6b08, branch work-2026-12-07-166788-side-ack.
  Rebased 3cdcda5 on 43e063a carries identical +/- lines.
- Specification: `G:\ciel-Walkie\docs\okf\research\2026\11\30\166788-side-ack\runtime-side-prompt.md`.
- Nothing in Andy's worktree or installs was changed.

# Reproduced

- Python suites, extracted with git archive to TEMP, CIEL_RUNTIME_* unset:
  ad2b420 122 passed / 13 skipped; 9ff6b08 132 passed / 13 skipped.
  Files: test_side_ack_gate, test_side_work_decision, test_side_reply_outbox,
  test_side_understanding_flow, test_side_intake_mcp.
- The new test_side_ack_gate.py fails 11 and passes 5 against ad2b420 code, and
  passes 16 of 16 at 9ff6b08. This matches red-ack-gate.txt.
- `claude plugin test ciel-work`: 119/119 pass on both commits.
- Andy's full per-file runs: base 8328/228/20, change 8338/228/20. Both have the
  same 20 failed tests and the same timeout (test_work_mod_real_backend.py).
  This was read from the JSON files, not rerun.

# Matches the spec

- P1/P3/P4/P5 prompt texts are in the managed registry (work_texts.py, regenerated
  texts.generated.js).
- P2 `ackRequirement` uses `agent_context.work_ack` and falls back to the old
  guidance.
- H1 host write: `writeHostAck` writes with the receipt's client_id, accepts an
  existing ACK with a memo, and confirms by reading back.
- H2: answer/clarify tail removed. H3: public failure text is off by default and
  the original still goes to main through side_forward.mark.
- H4: kind is normalized only where the action fixes the kind.
- H6: a create's status stops at the ACK.

# Findings

1. H1 contract gap. When `writeHostAck` returns `unconfirmed`, the code checks
   once more and then throws. The thrown text is not CORRECTABLE and does not
   match GATE_SHORTFALL. It ends in `recordFailure(... 'invalid_answer')`, which
   is permanent and quarantines the event, so the original goes to main once.
   That matches H1. But the actor's valid decision (for example a wait release)
   is discarded. That is the failure mode recorded in memory
   side-gates-never-drop-decisions.
2. ACK readback unavailable: `requireAck` logs and proceeds without an ACK.
   H1 says "읽기 실패 ... 공개 전송·processed 처리하지 않으며". The code still
   commits. The behaviour is unchanged from before, but the spec requires the
   opposite.
3. H5 is partial. `work_ack_target`, `ack_state` and `ack_verified_at` are
   recorded. `public_reply_message_id` and `main_forward_at` are not written
   anywhere (grep returned 0).
4. H6 is partial. "completed only after a pure answer's public reply is
   submitted" is not implemented. No host path writes `completed` after an
   answer. The create path no longer writes it.
5. H2 is partial. create/update/prioritize public replies still get the host
   tail (`<id> 등록 · 대기 N번째`) from `outcome_text`. The spec's H2 bans the
   queue-position tail on public replies.
6. New config key `side_failure_public_reply` is read in one place only. It is
   not exposed through the menu, web/REST or ciel-runtimectl, and it has no
   documentation (memory ui-exposure-is-done).
7. The harness's Walkie stub always applies the write (`dropWrite` only drops
   it). It has no case for a rejected write with an existing different version
   (409) or for a row whose version is not an integer.

# Unverified

- No real Walkie or isolated live E2E of the host ACK write was observed in this
  review. Andy's evidence ends with "restart_session, then read back the first
  real side ACK".
