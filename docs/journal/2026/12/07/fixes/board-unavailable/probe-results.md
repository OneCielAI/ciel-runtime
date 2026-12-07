---
type: probe-results
title: Celly board-unavailable and retired gate round investigation
description: Measured Celly prompt-summary failures and the Andy restarted legacy gate round; the board itself remained readable.
timestamp: 2026-12-06T21:42:48Z
tags: [celly, andy, work-board, gate-check]
---

# Measurements

## Celly conversation history

The old Celly session 0b6ed131 contained 450 occurrences of "Work status
unavailable" from 2026-11-28 through 2026-12-06: 433 uncoded strings from
the prompt-summary path, 13 router-error, and 4 snapshot-paged. By day, counts
were 2026-11-28: 24; 2026-11-29: 64; 2026-11-30: 78; 2026-12-01: 76;
2026-12-02: 68; 2026-12-03: 23; 2026-12-04: 33; 2026-12-05: 45;
2026-12-06: 39. Three recent uncoded examples were embedded by prompt.submit's
"Work summary" path at 13:12, 13:20, and 13:44 UTC, when the router had healthy
work-status activity.

## Legacy gate round on Andy

Andy's restart from a23bfcf to ad2b420 exposed the older automatic gate-check
round. It was not a new unified idle round. Its receipt is verified in the
narrow automated regression wording. Newer code now rejects legacy automatic
gate receipts at claim and spawn and checks only the manual report path with its
administrative filter.
