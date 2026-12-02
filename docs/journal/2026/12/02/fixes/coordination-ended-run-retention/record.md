---
type: fix
title: Evict coordination runs of leases the ledger already ended when the sidecar reaches its byte limit
description: Celly fork reports failed with "coordination byte limit" because ~600 of 638 coordination runs belonged to ended leases that the history trim treated as live; the trim now evicts the oldest such runs with their receipts, fail-closed on unreadable state and protecting every lease an unfinished sidecar row still names.
tags:
  - work-parallel
  - coordination
  - retention
  - celly
timestamp: "2026-12-02T08:10:00Z"
---

# Report

Celly Ai (Walkie 169230, 2026-12-02 13:31Z UTC): every fork completion report was refused with
`coordination byte limit` (n266, n295, n285); six approved items stalled for hours.

# Evidence (read-only)

- `G:\ciel-bridge-service\AppData\Roaming\ciel-runtime\work-parallel-coordination.json`: 2,097,073 of 2,097,152 bytes,
  version 17200. Sections: runs 666,327 B, details 1,106,780 B, receipts 193,929 B, archive 37,748 B.
- runs 638 = handed_off 334, waiting 158, active 102, terminal 34, bound 7, reserved 3.
- Joined with the ledger `work-parallel.json` (v14113, 911 leases): handed_off+unreported 331, waiting+orphaned 132,
  active+orphaned 99, terminal+orphaned 26, bound+orphaned 7, handed_off+orphaned 3, reserved+done 3. Only 37 runs
  belong to leases the ledger has not ended (waiting_input, running, submitted, accepted).
- Andy's own sidecar (`%APPDATA%\ciel-runtime`) was 1,917,757 B on the same trend (153 handed_off runs, 140 older than 72 h).

# Root cause

- `work_parallel_receipts.py:_trim_history` (2026-11-22 fix) evicts archive rows and receipts whose run has left `runs`,
  and treats every key of `runs` as live. A run leaves `runs` only through `archive_terminal`, `supersede` or
  `cancel_*`; a handed-off, orphaned or unreported lease never reaches them, so its run and receipts stayed forever.
- `work_parallel.py:_protected_terminal_leases` protects every coordination run, so the ledger's own retention could
  not remove those leases either. Both files only grew.

# Fix

1. `work_parallel.py`: `sidecar_lease_refs(parent, sources)` — the raw, lock-free, fail-closed sidecar reader that
   `_protected_terminal_leases` used inline — and `UNFINISHED_LEASE_REFERENCES`, the table of sidecar rows that still
   need a lease: unfinished finalization reviews, stranded rows, P0 intents, **P0 sends** (not delivered/rolled_back),
   recovery attempts, **wait-boost** rows/sagas/workspaces/cleanups. The ledger trim keeps its rules plus the two new
   sources (more protection only).
2. `work_parallel_receipts.py`: `ended_lease_ids(path, cutoff=...)` — leases the ledger holds terminal (`done`/
   `unreported`/`orphaned`) with `slot` false, whose recorded `terminal.observed_at` (unreported/orphaned carry one;
   `done` does not) is older than 24 h, and with no unfinished sidecar reference; None (evict nothing) when the ledger or
   a sidecar cannot be read or parsed; a run missing from the ledger is never counted as ended. `_trim_history` then,
   only after archive rows and orphaned receipts are spent and only while above the 75 % target, evicts the oldest runs
   of ended leases whose run and every receipt are older than 24 h, each with all its receipt/detail pairs, counting each
   in `archive_dropped`. Same trigger as before (a write that would pass `MAX_BYTES`); no schema or field change.
3. Wait-boost rows name leases in several fields (`lease_id`, `parked_lease_id`, `launch_lease_id`,
   `completed_lease_id`, `work_parallel_wait_boost.py:39-104`); every `*lease_id` field of an unfinished row (and of
   every saga/workspace/cleanup record) is protected.
4. Any lease of an item with an unfinished finalization review stays (`UNFINISHED_REVIEW_ITEMS`): closing a decided
   rework can use the successor run of the same item as its last lineage evidence once the old archive row and receipt
   are gone (`work_parallel_mcp.py:_closed_rework_already_archived`).
5. The ended set is computed lazily, only when archive rows and orphaned receipts were not enough, so a bad sidecar
   cannot affect a write the old trim already fits. Raw reads go through `read_raw_json` (bytes → UTF-8 → JSON), which
   turns undecodable bytes and over-deep nesting into "unreadable" instead of an exception escaping the write (the old
   ledger-side reader let `UnicodeDecodeError`/`RecursionError` escape).
6. A run this write creates or changes is never evicted in the same write (`exit_attempt`/`mark_recovery` change no time
   field). Eviction order is the run's last activity: max of reserved/bound/state-changed/native-seen and its receipts.

# Known consequence

- Evicting a run ends the idempotent replay of its `host_salvage` receipt: `work_parallel_mcp.py:5137-5144` allows a
  replay on an `unreported` lease and would then answer `missing salvage coordination record`. The mod only salvages
  running leases (`ciel-work/hooks/register.js` exit contract), and eviction happens no earlier than 24 h after the
  ledger observed the end, with no unfinished stranded row naming the lease.
- Review input (teammate design review, 2026-12-02) added the `terminal.observed_at` rule, the extra wait-boost
  fields, the same-item review protection, lazy evaluation, wider read-failure handling and the touched-run guard.

# Verification

- RED (`11b2608` source, final test file): 31 ran, 5 errors — the eviction cases (main, Celly-shaped completion on a
  running lease at 2,097,073 B, touched-run guard, legacy wait-boost + reserved/done, ledger trim chain) all raised
  `coordination byte limit`; the keep-everything guards passed (they guard against over-eviction).
- Mutation checks on the fix: removing the `terminal.observed_at` rule, reading only `lease_id` from wait-boost rows,
  removing the touched guard, removing the same-item review protection, or the old eager evaluation with the old reader
  each makes its test fail.
- Replay on a TEMP copy of Celly's real state (live files only read), one 1,500+1,500-char completion receipt on a
  running lease: `11b2608` → `REFUSED WorkParallelError coordination byte limit`; final fix → stored,
  2,097,073 → 1,571,287 B, 196 runs evicted (ledger states done/orphaned/unreported only, youngest 226.8 h), all 37
  non-terminal runs kept.
- See [log](log.md) for suites and release.
