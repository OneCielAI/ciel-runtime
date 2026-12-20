---
type: Repair journal
title: Restore client tool names after OpenCode wire normalization
description: Preserve lowercase OpenCode upstream tools while returning the client's declared tool names on local response paths.
timestamp: 2026-12-20
tags: [opencode, router, tools, streaming, regression]
---

# Goal

Preserve OpenCode's required `bash`/`read` upstream declarations, but return calls to the client as the declared `Bash`/`Read`. Keep arguments unchanged and remote bridge responses untouched. Finish with socket-level evidence, regression checks, theta publication and installed-package verification.

# Reproduction

The published `c64b077` router sent lowercase tools upstream and also returned lowercase names to the client on both native Anthropic SSE and OpenAI chat. See [before-fix socket evidence](evidence/e2e-before-fix-c64b077.json) and [function reproduction](evidence/repro-before-fix.txt). The client had declared `Bash`/`Read`, not `bash`/`read`.

# Change

- Snapshot client tool declarations before provider wire normalization mutates the request catalogue.
- Add `tool_response_names.py` to project processed request history/options with the original client catalogue and resolve response names by exact, unique case-only or established gate-alias matches. Unknown calls and explicitly declared case-distinct tools are not redirected.
- Native SSE restores relayed tool-use names even when normalization is disabled. Native JSON restores only `tool_use` blocks. Remote bridge requests retain their existing pass-through behavior.
- OpenAI and Ollama chat forwarders receive a separate `source_body` used only for response projection; the upstream body remains wire-normalized. Responses routing retains its existing client-catalogue path.
- Add nine regression tests covering both providers, stream and JSON, chat catalogue separation, Responses routing, remote stream/JSON/chat, processed history, input preservation and unknown/ambiguous names.

# QA

| Check | Observed result | Evidence |
| --- | --- | --- |
| Full Windows router group | 1,811 run, 1 skipped, OK (before adding two remote-only tests) | [router log](evidence/tool-roundtrip-router.txt) |
| Windows architecture and Work regressions | 287 run, 42 skipped, OK | [unit log](evidence/tool-roundtrip-unit.txt) |
| Windows forwarding/retry regressions | 13 run, OK | [forwarding log](evidence/tool-roundtrip-forwarding.txt) |
| Linux changed router regressions | 98 run, OK | [Linux log](evidence/tool-roundtrip-linux.txt) |
| Linux architecture, Work, forwarding and retry regressions | 300 run, 42 skipped, OK | [Linux log](evidence/tool-roundtrip-linux.txt) |
| Final nine roundtrip tests (Windows/Linux) | 9 run, OK on each OS | [Linux final log](evidence/tool-roundtrip-linux-remote.txt) |
| Real router sockets: native SSE, chat SSE, native JSON, opencode-go native SSE | All four sent `bash`/`read` upstream and returned `Read`/`Bash`; assertions pass | [socket evidence](evidence/e2e-after-fix.json), [driver](evidence/e2e_router_tool_names.py) |
| Function-level reproduction | Both providers return `Read`/`Bash` with `normalize_tool_use=false` | [after-fix reproduction](evidence/repro-after-fix.txt) |
| Compile, repository lint excluding untracked `.local` scratch, docs metadata, whitespace | Passed; docs checker reported 30 Markdown files | Captured command results in session |

The first Linux invocation failed before running tests: Git Bash converted the `/runner/...` argument used by `docker exec mkdir`, and Docker then reported the intended destination directory missing. Re-running with `MSYS_NO_PATHCONV=1` preserved container paths and passed. No product fix was required for that invocation failure.

# Completion status

Code and socket QA passed. Publication and installed-package QA are tracked in [release record](release.md); they are not claimed complete by the source-tree results above.
