---
type: Repair journal
title: Sessions falling into repeated compaction
timestamp: 2026-12-22
tags: [compaction, router]
description: The router history guard reduced a long tool loop to one message and did not recognize the current native compaction request.
---

# Goal

Stop the Barcode main session from losing its working context and compacting again and again, and keep the newest user request in every reduced request.

# Observed evidence

* Router log: 358 reductions on 2026-12-21, for example messages 595 to 1, estimated tokens 5,952,383 to 54,377 with a budget of 416,000.
* Same session: exact repeated tool calls after the last native compaction (96 reads of one SOW addendum, 1155 exact repeats out of 1424 calls).
* Claude Code 2.1.354 ends its compaction instruction with a summary-block-only reminder. The router recognized only the older analysis-and-summary ending.
* Between 02:02 and 04:07 UTC every response in the transcript reported 50,000 to 64,000 input tokens (the reduced request), while the router log showed the unreduced history growing to about 5.9 million estimated tokens. No native compaction ran in that time: the CLI triggers on reported usage (measured with stubs: a 950,000 usage report starts a compaction, a 100 token report does not).
* 04:30 to 04:32 UTC, after the switch to a provider without router preflight, the message count fell 601, 599, 537, 471, 423, 373, 63 while requests were rejected. With the real CLI against the previous router the same pattern appears: the unrecognized compaction request is forwarded whole, rejected, and the CLI retries with less history each time.

# Changes

* The Anthropic-wire history guard may start the kept history at an assistant tool call, keeping every tool result with its call, and always sends the newest user request before it. Runtime system context and reminder blocks do not count as a request.
* Both native compaction endings are recognized.

# Verification

* Minimal reproduction: 401 messages and budget 32,768: before 1 message without the instruction; after 107 messages with it.
* Replay of the recorded Barcode history: 505 messages to 61, about 394,000 estimated tokens of a 416,000 budget.
* tests/test_compaction_history_retention.py: 8 tests; the previous code fails 3 and errors in 1 of the first 7.
* Real claude.exe through the real router with a loopback upstream ([drivers](evidence/router_e2e.py)):
  - history jump with router preflight on: before, the next main request was 1 message without the user request; after, it keeps the request.
  - history already past the model window: before, the compaction request of 75,379 estimated tokens was forwarded whole; after, it is summarized in chunks of at most 15,494.

# Limits

* The CLI's own reaction to an overflow was measured with stubs: canonical and translated forms, HTTP 400 and in-stream SSE, all start a native compaction.
* The provider in the live session (cielairouter) has router preflight off; the history guard runs for providers with preflight on (the recorded loss was on sglang).
* The semantic reducer's chunk count on a very large history (15 to 16 here for a small summary) is not changed.
* Open: while the router history guard reduces requests, the CLI still sees only the reduced usage, so its own history keeps growing until a provider or setting change. Changing this means either reporting the unreduced size or queueing a native /compact; both change when compaction runs and were not chosen here.
* The session compacted natively at 04:44 UTC (704,975 to 29,106).
