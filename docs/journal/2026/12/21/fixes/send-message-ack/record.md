---
type: Repair journal
title: Explicit SendMessage acceptance acknowledgement
timestamp: 2026-12-21
description: Prefix successful native SendMessage results without changing delivery or retry policy.
---

# Goal

User requested a clear acceptance-success phrase at the beginning of the SendMessage response. Change presentation only: preserve queue/read distinction, original message, recipient pin and failure outputs. No duplicate suppression, retry cap, turn termination or new enforcement.

# Evidence

The observed Barcode main transcript contains distinct repeated SendMessage calls despite native results carrying success=true and a long queued-for-delivery explanation. The recipient transcript contains queued commands. This establishes repeated calls and acceptance results, not a causal proof that wording alone caused the loop. The new wording is not claimed to guarantee model compliance.

# Implementation and QA

Implemented in ciel-work-gate's native SendMessage tool.run after-hook. Only success=true with a string message gets the managed `mod_send_message_accepted` prefix (`전송 접수 성공. `). Native delivery executes once; original message, resumedAgentId and recipient pin are preserved. Errors/denials and unsuccessful results are unchanged; no isEnd or retry policy is added. Cached rendering ref/text are omitted on a changed result so core maps it again.

- Managed registry and both generated modules updated.
- Windows isolated Python tests: 57 passed. Linux isolated module/text/packaging tests: 62 passed. The direct Node invocation without ESM setup failed to load register.js; the Python harness copies register.mjs with an ESM package and passes.
- Actual engine plugin validate passed (existing missing-icon directory warning only); gate plugin 14 tests and work plugin 140 tests passed.
- Real native claude.exe loopback-stub E2E: exit 0, model received `전송 접수 성공. Resuming agent ...` with resumedAgentId/pin preserved (`evidence/send-ack-cli-e2e.json`). A second run held the recipient active and verified the actual queued response also began `전송 접수 성공. Message queued for delivery ...` (`evidence/send-ack-cli-queued.json`). These are real Agent/SendMessage executions with a scripted upstream, isolated config and dummy credentials, not paid-model behavior tests.

# Release status

Acknowledgement change rebased onto remote `a79fdf4` (subagent status identity repair), preserving its status-read changes. Rebased source tests: 58 passed plus 50 subtests; actual gate plugin 14 passed; docs metadata passed.

- Published `0.2.51-theta.20261221-205208.ae17ad4`, gitHead `ae17ad4b9014d9aaa2e90d427bdb0174003fbbdb`. Publish run 50892971110 completed successfully with all ten jobs successful (`evidence/publish-ci.json`, `evidence/published.json`).
- Installed on HOME, user npm, Celly and Grant package directories after integrity-verified merge planning, with backups. HOME's three existing parallel overlays were preserved; no merge conflicts (`evidence/installed.json`).
- All four installed packages passed real native CLI Agent/SendMessage E2E against a loopback stub: the next model request contained the acceptance prefix, original queued message and recipient pin. Release hook files match the published commit (`evidence/installed-qa.json`, per-target native-e2e JSON).
- Supported ownership-checked restart succeeded on ports 9466–9469. Separate health reads confirmed all four healthy on the published version. Port 9465 was offline and not signalled (`evidence/router-adoption.json`, `evidence/router-health-final.json`).

# Incomplete live adoption and evidence boundary

Grant's installed package and isolated native CLI E2E passed, but its running router on port 8872 remains `0.2.51-theta.20261221-060317.ebfe001` (PID 94276 at verification). The supported restart failed at import with WinError 5 reading the sandbox workspace config, before signalling the old router. No ACL changes, manual process kill or alternate-identity workaround was attempted. Therefore live Grant router adoption is incomplete, not reported as successful.

This presentation change runs in the CLI plugin, not the router. Router health does not prove existing CLI sessions hot-reloaded their hooks. Fresh installed native CLI runs are verified; adoption by every already-running CLI/fork is not measured. No claim is made that this wording guarantees smaller models stop repeating calls.
