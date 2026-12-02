---
type: fix
title: Re-attach this CLI after its router was replaced
description: A CLI running across a router restart lost its host attachment, so every host call was refused; the mod now re-attaches once and retries.
timestamp: "2026-12-02"
tags: [work, router, mod]
---

# Evidence

Betty's session showed `Ciel Work auto continue could not read the Work status` and main reported no supported takeover path, while its router (`9564`) was the installed `3dfc048` build. The router keeps host attachments per launch nonce (`host_attach`), and the CLI was started before that router existed, so its host calls carried no attachment the router knew. Prody showed the same pattern after its router replacement. Both cleared only on a CLI restart.

# Change

`register.js`: `parallelCall` catches a refused host call, re-runs `parallelHostAttach` once for this process (single-flight, with a recursion guard for the attach call itself), and retries the call once. Model-originated calls (no `_host` fields) never trigger it. Unchanged: the router's ownership checks and the attach contract.

# Verification

`claude plugin test ciel-work`: 109 pass, 0 fail, including a new test where the first `main_takeover` event is refused, a `host_attach` is recorded, and the retried event succeeds exactly once.

Published as `0.2.51-beta.20261202-200415.5e56d54`; the four local roots were installed and verified (`register.js` sha256 `0686b962…` at every root). KOBE and .12 were unreachable at install time and remain pending.
