---
type: verification-note
title: Host-written side ACK and receipt observations (166788)
description: Andy's 9ff6b08 host ACK plus fixes for the H1, H2, H3, H5 and H6 gaps found in review, with an isolated real-CLI proof.
timestamp: 2026-12-07T08:00:00Z
tags: [side-intake, walkie, ack, 166788]
---

# Specification

`G:\ciel-Walkie\docs\okf\research\2026\11\30\166788-side-ack\runtime-side-prompt.md`,
prompt items 1–5 and host rules H1–H7. Andy's change (9ff6b08, rebased as 3cdcda5)
is one commit on top of 43e063a; this work adds the review fixes on top of it.

# Changes

| Rule | Before (3cdcda5) | Now |
| --- | --- | --- |
| H1 read failure | A Walkie read that threw was logged and the decision committed without an ACK | Treated like an unconfirmed ACK: one re-check, then nothing posted or committed; the original goes to main once with the held decision |
| H1 decision kept | The decision was dropped as invalid_answer | The decision travels in `side_failure.held_decision` and in the main forward text (`side_forward_held_decision`) |
| H2 | create/update/prioritize public replies ended with `<id> 등록 · Pn · 대기 N번째`; P0 tails | The public reply is the side's text alone. Queue, priority and P0 outcome stay on the receipt and in main's notices. `outcome_text`, `NO_QUEUE` and `_p0_readback` were removed |
| H3 | Opt-in setting `side_failure_public_reply` | Removed with `FAILURE_TEXT`; no setting turns the public notice back on |
| H5 | Only `work_ack_target`, `ack_state` and `ack_verified_at` | Added `public_reply_message_id` (from Walkie's send result), `main_forward_at` (main notice appended) and `completed_at` (source_status). All shown in the receipt summary (web/REST/ctl) |
| H6 | No `completed` after a pure answer | After a pure answer's public reply is submitted, the router plans `completed` on the ACKed message, and the host writes and reads it back. create/update/prioritize/ask_main/relay/complaint stay at ack |
| G5 | No conflict case | Harness case: Walkie answers 409 because main ACKed first; the host reads it back as present, writes once |

# Verification

- RED: the new and changed tests fail against 9ff6b08 code (15 failed, 25 passed).
- GREEN on Windows: test_side_ack_gate 18/18; test_side_ack_completion 7/7; all
  `test_side_*` plus work_texts files 535 passed / 19 skipped.
- Linux (reused container ciel-runtime-test-py311): 10 side files, 184 passed / 13 skipped.
- `claude plugin test ciel-work`: 120/120.
- Isolated real CLI E2E (`.resume-scratch/side-ack-cli-e2e.py`): real launcher,
  claude CLI and ciel-work mod, a stdio Walkie stub with Walkie's version/409
  rules, loopback upstream, fake key, user settings unchanged. Walkie recorded
  `ack` (memo = actor's ack_memo, target 172058 from work_ack) then `completed`;
  the public reply was the side's text with no host tail, Walkie id 172099;
  the receipt shows all H5 fields. [isolated-e2e.json](evidence/isolated-e2e.json)
- Web console Side receipt detail shows the H5 fields:
  [receipt-detail.png](evidence/receipt-detail.png)

# Not verified

- A real Walkie server and a live Andy side event; the first real side ACK is
  read back after the user restarts.
- Andy's workspace stores an override of `mod_side_default_instruction`
  (fingerprint 97a48202…, the older default minus its last line). The new
  default does not take effect there until that override is reset.
