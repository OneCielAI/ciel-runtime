# Changes

- 2026-12-10 — unranked goals run and queue as P3 (was P5); per-priority fork start delay (P0 0 s … P5 540 s) on every settings surface, router names it in each reservation, ciel-work holds the reservation until it ends.
- 2026-12-10 — tests: Linux unit 5908, router 1757, channel 649, runtime 460 all OK; Windows 167 files, 2621 tests, 3 failures not caused by this change (two `test_claude_session_socket` tests fail identically on the unmodified HEAD; `test_idle_main_releases_operator_changes_made_after_earlier_idle_ticks` passes alone, 138 s); ciel-work mod suite 131/131 three times in a row, after two runs where "gate checker: a compact while main is idle…" timed out at 5 s — the unmodified HEAD mod fails that same test 3 of 3 runs.
