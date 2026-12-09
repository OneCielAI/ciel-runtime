# Work

- [Gate checker cleanup](gate-checker-cleanup/index.md) — one idle gate checker from the turn-end hook; host round, approval re-check, legacy rounds and investigator removed
- [Parallel tool schemas](parallel-tool-schemas/index.md) — each Work parallel tool declares only its own arguments; the worker report states its event/artifact/detail contract
- [Gate compact re-arm](gate-compact-rearm/index.md) — a compact while main is idle no longer leaves the gate checker cancelled until the next person turn
- [Report bind wait](report-bind-wait/index.md) — a fork report that reaches the router before the host bind waits for it instead of being refused
- [Restart fork recovery](restart-fork-recovery/index.md) — a fork released by another session's sweep while its own session was gone resumes on the same lease at the next launch
- [Fork idle console and gate](fork-idle-console-gate/index.md) — owned fork reports consumed at `agent.report`, fork count moved to debug log, and Celly gate-checker idle-window diagnosis
- [Gate restart resume](gate-restart-resume/index.md) — a restarted host no longer drops main's gate instructions; a session start continues a cycle main already gave instructions for
- [Receipt workspace mismatch](receipt-workspace-mismatch/index.md) — a completion receipt naming another worktree becomes a stranded rework row instead of leaving main without a decision path
