# Work

- [Gate start check](gate-start-check/index.md) — a (re)started CLI arms the gate checker after its start phase; the start arm never replaces a check a turn end armed
- [Unused settings](unused-settings/index.md) — every Work and SSE settings row audited; the three side settings no code read are removed
- [Session fork slots](session-fork-slots/index.md) — P1–P5 fork slot limits are counted per session; another folder's forks no longer hold this session's slots
- [Workspace fork ledger](workspace-fork-ledger/index.md) — each folder keeps its own Work fork ledger, split from the device ledger once at router start
- [Fork start delay and P3 default](fork-start-delay/index.md) — unranked goals run as P3; a dispatched fork waits its priority's start delay
- [Fork start trace](fork-start-trace/index.md) — the board records when each fork was dispatched, due after its start delay, and really started
- [P0 key after the ledger split](p0-key-split-acl/index.md) — the split no longer leaves the P0 assignment key unreadable (acl_invalid)
- [Gate report recheck prompt](gate-recheck-prompt/index.md) — the gate report asks main to recheck itself when the checker found nothing
- [Gate report refusal reasons](gate-report-refusal/index.md) — the gate checker actor sees which items were refused and why, not "was refused or failed"
