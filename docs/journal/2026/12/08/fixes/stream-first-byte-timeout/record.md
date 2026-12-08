---
type: fix-journal
title: Upstream stream first-byte timeout
description: The wait for an upstream stream's first event uses the request timeout; the idle timeout applies between events.
timestamp: 2026-12-08
tags: [streaming, timeout, sglang, router]
---

# Goal

H:/ciel-kimbob (router 9466, provider sglang RadixArk/Qwen4-35B-A3B-NVFP4,
request_timeout_ms 600000, stream_idle_timeout_ms 300000) must not end a turn
while the provider is still prefilling a long prompt before its first event.

# Evidence (observed)

- router.log 9466: each `upstream_direct_request ... timeout=600.0` was followed
  300 s after `HTTP 200` by `anthropic_sse_forward_error ... message_start=False
  ... TimeoutError: timed out` (08:49:59→08:54:59, 08:50:23→08:55:23,
  08:53:09→08:58:09 local), then the same ~530,000-token request was sent again.
- sglang container log at the same time: `#cached-token: 0`, `#queue-req: 3`,
  `#pending-token: 2,358,596`, input throughput 570–1,960 token/s.
- claude_router.py set the response socket to the stream idle timeout before the
  first byte; the request timeout was used only for the connect/header wait.

# Change

- `upstream_stream_io.iter_lines_until_disconnect`: keeps a longer socket timeout
  already set on the response until the first line, then applies the idle timeout.
- `claude_router`: before the first byte the socket waits max(request, idle)
  timeout; the relay restores the idle timeout at the first upstream line
  (`on_first_line`, both keepalive and direct relay paths; non-local passthrough
  after its first chunk).
- `upstream_retry.open_openai_stream_with_rate_retry` and Ollama stream opens: the
  same first-byte bound.

# Verification

- `tests/test_stream_first_byte_timeout.py` (new): 5 of 6 fail on the base code,
  all pass after the change. Before the first line the socket waits 600 s; after
  it, 300 s (`[600.0]` → `[600.0, 300.0]`).
- Windows, isolated temp config, `scripts/run_test_group.py`
  ([windows-groups-final.txt](evidence/windows-groups-final.txt)): unit 5931 OK,
  router 1751 OK, channel 649 OK, runtime 460 OK.
- Linux, reused container `ciel-runtime-test-py311`
  ([linux-groups-final.txt](evidence/linux-groups-final.txt)): router, channel and
  runtime OK. Unit had 2 failures in `test_runtime_paths`, which fail the same way on
  the base code with that container's temporary HOME.
- The tested trees matched the committed files byte for byte (cmp of all 11 files
  against the tar used for Linux).

# QA

- Goal met in code and tests. The live kimbob router keeps the old code until its
  session restarts; that is not done here.
