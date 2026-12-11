---
type: work-record
title: A decided review is not demanded again
description: "Betty's own patch (n2238) to the ciel-work mod, analysed and added; after main decides a review, a failed or older status read no longer brings the decided row back into the Stop gate, a reminder or a queued wake"
tags: [work, review, betty, mod]
timestamp: 2026-12-11T09:00:00Z
---

# Goal

User order, 2026-12-11 (Image #47): "베티세션에서 수정한내용 분석해서 추가할것".
Betty's session found a defect in the installed ciel-work mod, patched
`ciel_runtime_support/claude_mods/ciel-work/hooks/register.js` itself (Work item
n2238, generation 2) and installed it on its own host.

# Field evidence (read-only)

- Betty's transcript: main approved lease `a2bbb991…` at 06:09:28Z
  (`work_parallel_item_review`, decision approve). Stop hook feedback at
  06:09:52Z, 06:11:05Z and 06:11:19Z still listed the same lease as
  "awaiting explicit main review (last known review queue)".
- Betty's installed file equals this repository's 07237f8/00403d7
  `register.js` plus the n2238 generation-2 patch exactly (61 changed lines,
  line endings aside).

# Cause

The Stop gate, the reminder and the review wake read the host's cached review
rows. A committed decision did not update the cache; it changed only when a
later status read was projected. When that read failed (Stop's first gate uses
the cache) or a read taken before the decision arrived after it, the decided
row stayed or came back.

# Change (Betty's patch, with two changes)

Kept from Betty's patch:
- A committed decision (`acceptCommittedReview`) records the exact
  (lease, review pin) and removes that row from the cached queue at once.
- A projection whose review version is older than the newest one seen is
  ignored (the same floor rule the board already uses).
- A review wake carries `[ciel-review:lease:pin:version]`; it is checked before
  it is appended, before a queued prompt is submitted (`beforeSubmit`) and at
  `prompt.submit`, where a plugin wake for a decided review is dropped. A
  person's own input is never dropped.

Changed from Betty's patch:
- Betty refused every further review decision once 4,096 decisions were
  recorded in one session ("restart host before another decision"). Removed.
  A record is dropped instead once a router projection at the decision's
  finalization version or later is accepted: from then on the router's own
  state shows the decision, so nothing has to be held for the whole session
  and nothing the router shows as pending stays hidden.
- Betty counted only `finalized` and `rework_ready` results as decided. A
  rework whose replacement waits for a slot is stored as `awaiting_capacity`
  (or `deciding` while a stage is retried); the decision is stored in those
  states too (`work_parallel_finalization.STATES`), so they now count.
- The marker is placed at the end of the wake text, so the message still
  begins "Ciel Work review wake …" as before.

# QA

- Harness with the real `register.js` (`tests/work_mod_harness.mjs`
  scenario `parallel-review-decided-stays-decided`, run by
  `test_a_decided_review_is_not_demanded_again_by_a_failed_or_older_read`):
  on 05c6477 every Stop after the decision still demanded the decided review;
  Betty's patch stops that but keeps hiding a row the router shows as pending
  at a newer version and still demands a rework waiting for a slot; this
  version passes all steps (failed read, older read, new result of the same
  lease, router authority again, rework awaiting capacity, stale wake
  dropped, live wake and a person's text entered).
- Mod suites: ciel-work 131/131, ciel-work-gate 7/7; `claude plugin validate`
  passed. The wake marker moved to the end of the text after five harness
  tests that match "Ciel Work review wake …" at the start failed with it
  first; they pass now (write-gate files 336 OK).
- Real launcher (`evidence/e2e/review-decided-cli-e2e.py`, isolated config,
  stub model; a fork reports, main approves): the patched tree ok true, the
  wake carried `[ciel-review:…]` and reached main, no Stop after the decision
  asked for the review again; 05c6477 ok true without the marker (the normal
  flow does not hit the defect; the harness reproduces it). No scratch path in
  the live `~/.claude.json`.

# Release

- `3bbe3c2` (with the decided-review change) pushed to theta; publish run
  48757719044 succeeded (every test job and publish).
- `0.2.51-theta.20261211-100720.3bbe3c2` installed hash-verified to local
  home, npm global, Celly, Prody and Betty: 670 files checked, 17 changed
  each, smoke 22/22 each (`total_limit_setting`, `review_decided_cache`
  included), no restart (`../fork-total-limit/evidence/release/`). Betty's own patched
  `register.js` was replaced by this release, which carries the same fix.
- Running sessions load it on their next restart.
