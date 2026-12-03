---
type: verification
title: Work item aliases
description: Verify agent-managed aliases on the Work board without replacing canonical item IDs.
tags: [work, theta, aliases]
timestamp: '2026-12-03'
---

- Aliases are kept on conversation-scoped board nodes, separate from external `refs` and canonical IDs used in the execution ledger. Agents can add or remove aliases without replacing the whole list.
- The isolated real Claude Code session, using a loopback model fixture, assigned two aliases to `n3`, updated its progress via the upper-case alias, and removed the second alias. Chrome resolved the remaining alias to `n3`. Evidence: `D:/Temp/ciel-work-alias-native-1203/driver.log` and `alias-board.png`.
- Windows Work mod tests: 111 passed. Board, REST, CLI, and mod harness regression: 387 passed, 32 skipped, and 191 subtests passed. The dedicated CLI alias round trip also passed separately. Neither this rehearsal nor these tests modified Andy's live board.
