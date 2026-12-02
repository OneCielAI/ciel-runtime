# Deployment log

## 2026-12-02

- Verified before release: native `claude plugin test ciel-work` 107/107;
  Windows API-error, MCP, text and public HTTP suites; Linux Python 3.11 combined run 77 tests, 0 failures/errors.
- Released inside `65fac65` as npm beta `0.2.51-beta.20261202-172207.65fac65` (Actions 46933002309 success,
  tarball SHA-512 and all five files matched Git bytes) and hash-checked installed on seven roots. Routers restarted:
  Andy, KOBE, Prody, Betty, Poseidon. Celly files installed; its router was already down.
- Router-side code (status detection and public board field) is live after those router restarts; the main-conversation
  notice is in `register.js`, so it applies to a CLI after its session restarts (Betty and Prody CLIs restarted 17:30Z).
- Not yet observed: a real fork API failure producing the new notice on a live session.
