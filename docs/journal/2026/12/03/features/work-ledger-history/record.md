---
type: verification
title: Work ledger history
description: Evidence for legacy JSON reconciliation, archive lookup, and retained fork assets.
tags: [work, sqlite, retention, theta]
timestamp: '2026-12-03'
---

- Andy legacy ledger copy: initial import `migrated`, repeat `already`, 832 leases at version 11605, decoded equality, integrity `ok`, and unchanged JSON bytes. The live Andy ledger was not modified. Changed legacy snapshots are reconciled conservatively; active and conflicting rows are deferred, not merged into scheduling state.
- Chrome and REST verified a fixture lease remained live through preview, moved only after confirmation, and could be found by exact item ID. Evidence: `D:/Temp/ciel-ledger-history-manual-1203/result.json` and `ledger-history.png`.
- Real Claude Code with a loopback model fixture completed the dependency rehearsal and archived four approved fork transcripts and clean Git worktree bundles. Each transcript matched its source bytes; each bundle restored the exact recorded commit in an empty repository. The demo HTML lived outside the Git worktrees and was not expected in the bundles. Evidence: `D:/Temp/ciel-history-final-1203/restore-verification.json`.
- Scoped CLI read and versioned add/remove of worktree references were exercised on a real rehearsal lease; evidence: `D:/Temp/ciel-history-approval-1203/archive-cli-evidence.json`. Unit tests additionally covered retaining references after verified worktree removal and retaining a worktree when its transcript could not be backed up.
- Windows focused regression: 34 passed. Final isolated Linux regression: 252 passed and 75 subtests passed. Claude Code Work mod suite: 111 passed. Historical files already missing before this change are not recovered. Transcript and worktree archival is local; the browser and model receive bounded metadata rather than raw transcript contents or filesystem paths.
