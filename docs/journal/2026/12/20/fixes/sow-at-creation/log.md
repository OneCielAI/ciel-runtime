# Change history

## 2026-12-20

- Implemented creation-time and inherited SOW references, optional/required creation policy, running-worker notices, separate rework addenda, worker scope reminders, failed-worker takeover repair and reopened-parent scheduling.
- Verified source, real plugin load and loopback router/MCP behavior.
- Theta CI of `89e2d3a` found three Node test harnesses omitted a newly imported hook module. Updated all three to copy the full JavaScript hook set rather than a fixed module list; publication is pending corrected CI.
