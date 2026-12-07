---
type: verification-note
title: Board-unavailable superseded read and retired automatic gate lane
description: Successful board reads were discarded when another display read superseded them, and a pre-unified automatic gate round could continue after upgrade.
timestamp: 2026-12-07T04:00:00Z
tags: [work, celly, gate-check, board]
---

# Evidence

## Celly prompt summaries

- Celly's old conversation contains 450 occurrences of the prompt-summary text
  "Work status unavailable". Seventeen carry router-error or snapshot-paged
  stages; 433 carry no stage. Recent uncoded occurrences are in
  prompt.submit history.
- Celly's router had healthy work-status activity at the corresponding times,
  and its latest recorded snapshot observation was `snapshot-ok`.

## Read race

An isolated native mod test deliberately delayed the prompt's board read while
another successful board read completed. Before the fix, three successful
reads still put an unavailable summary in the prompt. A reporting path must
not treat display-generation movement as a failed read.

## Retired gate lane

Testing automatic legacy receipts found they remained claimable. The current
lane now rejects every automatic legacy gate receipt at the router and in the
mod; only unified rounds and an operator-requested one-off report are eligible.

# Fix

- Prompt and `/work-mode` reporting use `readForReport`: they first take the
  normal refresh result, and if that result is absent, they perform a fresh
  independent, same-life-cycle, same-identity verified snapshot. Approval and
  edit gates still use `gateRead`, so a failed read still fails closed there.
- `background_receipt` accepts a legacy receipt only when it was explicitly
  requested via a `gate-check:manual:` event key. A mod check rejects automatic
  legacy events before spawning.

# Verification

- The delayed-read mod probe passes with the full summary. The complete
  ciel-work suite passes, including explicit unavailable fail-closed tests.
- The retired-lane Python tests verify an automatic receipt is not claimed,
  while the explicit operator report still is. The native mod suite accepts
  only the unified checker and still rejects the retired investigator.
- The first full CI run exposed three report fixtures that still claimed an
  automatic legacy round. They now build explicit operator-requested manual
  fixtures and do not change persisted receipt identities.
- Local Windows and Linux related regressions passed, then the full theta CI
  and npm publish succeeded; the artifact's gitHead is 8918204d30c474c9d1e247b652c8e7ae5f367839.
- The published `0.2.51-theta.20261207-043945.8918204` artifact was installed,
  hash-verified, and not restarted on Andy, Celly, and Prody.
- This is release/install verification only; code activation needs an operator
  restart of the router and session.
