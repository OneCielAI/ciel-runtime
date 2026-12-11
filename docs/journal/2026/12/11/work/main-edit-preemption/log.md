# Log

## 2026-12-11

- Removed the main code-edit refusal and its setting, menu rows and instruction sentences.
- Added delayed-slot priority preemption (router ledger, MCP reserve, ciel-work mod timer queue).
- Windows regression 312 OK; ciel-work 129/129, ciel-work-gate 7/7, validate passed, ruff clean.
- Base comparison: the base register.js refuses main's edit and starts a preempted delayed fork in the race scenario.
