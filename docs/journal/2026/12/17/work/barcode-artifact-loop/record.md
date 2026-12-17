---
type: Repair journal
title: Barcode completion artifact loop
description: Stop repeated Git SHA-1 completion reports by giving precise SHA-256 correction guidance and verifying a corrected report.
timestamp: 2026-12-17
tags: [barcode, work, artifact, recovery]
---

# Goal

User screenshot 91 shows a worker repeatedly calling completion with a 40-character Git HEAD as artifact and receiving a 64-character SHA-256 requirement. Analyze, improve self-correction, verify and deploy alongside delayed-fork recovery. Do not fabricate a content hash or silently claim successful completion.

# Evidence

Screenshot input artifact 350eccc802ed68dc3f57ed387f69c95541e5507a is 40 hexadecimal characters. Worker repeats git rev-parse HEAD and sends that identifier again. The original response uses generic refused guidance toward status/lease diagnosis, not the artifact-format correction needed. Actual screenshot lease was not located in the currently inspected local transcript/ledger; the screenshot and exact fixture reproduction remain the evidence source.

# Implementation and QA

Artifact errors now use work_guard_artifact_format, with no irrelevant status/lease recovery tools. Managed text and tool schema distinguish 40-character Git SHA-1 from 64-character file SHA-256, supply actual-file hash commands, preserve the same event/lease and explicitly discourage resending unchanged input. Artifact syntax/authentication/CAS remain unchanged; no digest is fabricated.

QA: Windows integrated diagnostics/MCP/text suites 91 passed. Linux diagnostics/MCP suites 79 passed plus 16 subtests. Actual isolated router POST /ca/mcp refused the 40-character commit, returned corrective guidance, then accepted SHA-256 of a real fixture result file using the same lease/token/completion event. Durable state submitted, slot=false, artifact equals computed file digest. Evidence TEMP/theta-artifact-smoke/evidence/result.json. No live project source/ledger was modified by this fix. Included in e3a2d55 local four-path install and theta push after actual smoke verification. Publication run 50021533093 pending; the real barcode session was sent the exact correction path, not marked complete by this runtime repair.
