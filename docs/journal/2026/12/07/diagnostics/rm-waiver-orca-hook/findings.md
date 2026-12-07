---
type: diagnostic-note
title: Dangerous-rm waiver cancelled by a foreign PermissionRequest hook
description: Walkie had the removal waiver exported, but Claude Code 2.1.337 cancels it while any classic PermissionRequest hook is registered; Orca's user-settings hook is one.
timestamp: 2026-12-07T06:30:00Z
tags: [claude-code, permissions, dangerous-rm, walkie]
---

# Observation

- The user's screenshot showed a ciel-work fork's Bash call asking
  "Dangerous rm operation on statically-unresolvable target: command
  substitution output" (Walkie fork transcript agent-aa3ada9445261e183, line 590,
  2026-12-07T04:12:36Z). The tool result arrived 05:39:13Z, about 87 minutes
  later.

# Configuration as found

- Walkie workspace config `aae7db361c7f/config.json`: `claude_dangerous_rm_auto_allow`
  is `true`.
- Live Walkie claude.exe (pid 10876, Claude Code 2.1.337) environment:
  `CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS=1`,
  `CIEL_RUNTIME_AUTO_ALLOW_DANGEROUS_RM=1`, launched with
  `--dangerously-skip-permissions --permission-mode bypassPermissions`.
- The launcher withheld its own guard handler (router.log.1 19:57:35:
  `permission_request_hook=withheld`). No ciel guard handler is registered for
  PermissionRequest in `~/.claude/settings.json`.
- `~/.claude/settings.json` still holds a PermissionRequest hook with matcher
  `*` from Orca: `C:/Users/djlov/.orca/agent-hooks/orca-agent-hook.exe claude`.
  Orca's hook files are dated 2026-10-24.

# Claude Code 2.1.337 code (read from the shipped binary)

- The removal prompt is waived in bypass mode only when `U_i(...)` is true and
  `KC("PermissionRequest") === "none"`.
- `tYr`/`zQs`: when a classic PermissionRequest hook is registered, the binary
  sets `removalWaiverRulesClear = false`. It then warns at startup
  "CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS has no effect in this
  session: dangerous rm commands keep their usual checks."
- The binary also has a separate switch for only this check:
  `CLAUDE_CODE_DISABLE_SUBSTITUTION_RM_PROMPT`. Its branch sits right before the
  `wholeSubstitution` refusal.

# Reproduction (isolated)

`.resume-scratch/rm-waiver-hook-repro.py` used a temp `CLAUDE_CONFIG_DIR`, a
loopback stub upstream and a fake key, with
`CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS=1`, bypass mode, and
`rm -rf "$(echo <victim>)"`. Result: `.resume-scratch/rm-waiver-repro/result.json`.

| Variant | Startup notice | Tool result | Victim removed |
| --- | --- | --- | --- |
| No PermissionRequest hook | waiver "is set" | ran | yes |
| PermissionRequest hook `cmd /c exit 0` | waiver "has no effect in this session" | Dangerous rm refusal | no |

User settings hashes were unchanged after the run.

# Conclusion

The Ciel option and its environment variables are set correctly. Claude Code
cancels the waiver because a third-party (Orca) PermissionRequest hook is
registered. Ciel's launcher withholds only its own handler and does not check
for other handlers or report them.

# Not verified

- Whether `CLAUDE_CODE_DISABLE_SUBSTITUTION_RM_PROMPT` alone bypasses this
  check while a hook is registered. That has not been reproduced.
- Who or what installed the Orca hook.
