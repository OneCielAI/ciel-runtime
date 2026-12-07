# Change history

## 2026-12-07

- Recording-only Work paths now make an independent verified snapshot after a
  display-generation supersession instead of reporting unavailable while the
  router supplied a valid board.
- Automatic legacy gate receipts are rejected at router claim and native side
  spawn; only unified and explicit operator-requested gate reports remain.
- Installed `0.2.51-theta.20261207-043945.8918204` after full CI/npm success on
  Andy, Celly, and Prody; no router or session was restarted.
- The first published attempt failed three CI report-flow tests because their
  fixtures claimed an automatic round; those fixtures now create explicit
  operator-requested manual events before invoking the same reporting path.
