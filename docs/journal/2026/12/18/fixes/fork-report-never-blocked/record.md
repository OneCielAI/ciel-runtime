---
type: Repair journal
title: Fork reports are delivered, never refused for their shape; takeover stops the fork
description: Remove the report gates that kept Test1 fork n294 from reaching main, name SendMessage(to="main") as the channel when MCP fails, and stop a fork when main takes its item over.
timestamp: 2026-12-18
tags: [work, fork, handoff, question, completion, takeover, gate, test1]
---

# Goal

The user wrote three things on 2026-12-18:

- **Image #105:** "포크세션이 핸스오프 알림을 실패하는 문제"
- **On the cause:** "왜 또 논리게이트를 만든거지?? … 차단하지말라고.. 니맘대로"
- **On the MCP fallback:** "ciel runtime mcp가 연결이 안되서 실패할때는 크로스 소켓으로 메인이랑 통신하게라도해줘야하지않아"

They then added: "메인이 인계받아서 작업을 하는데도 해당포크가 멈추지않고 남아있어. 일단 니가 수작업으로 포크 정지시키고.. 메인이 인계받을때 포크를 강제로 종료되는 기능이있어야해."

Done means all of the following:

- A fork's question, handoff or completion always reaches main, whatever its shape.
- When the ciel-runtime MCP call fails, the fork is told to use the Claude Code channel to main.
- A main takeover stops the item's fork.
- The live n294 fork is stopped.

# Evidence

**What happened to n294.** Source: the Test1 fork transcript `E--test1/ea91d74c…/subagents/agent-a3b26bb8c1ceb8f00.jsonl`. The values are read there and not copied, because the worker token is in that file.

- **11:25Z:** the first question was delivered (`waiting_input`).
- **11:29Z and 11:38Z:** two progress questions were refused with "assigned Work item already has a recorded wait".
- **14:30Z and 14:31Z:** two handoffs were refused with "handoff proof required". The fork sent `detail` with done, remaining, blockers and next_step, but no separate `evidence` argument.
- **Result:** the fork told its user it could not inform main and left a journal file.
- **State afterwards:** the lease is still `running` with its slot in the ledger.

**Who added the gates.** All of them are mine, according to `git log -S`:

| Commit | Date | Gate |
|---|---|---|
| aa06216 | 2026-11-10 | `handoff proof required`, `structured handoff detail required` |
| 432c8a8 | 2026-11-22 | moved the evidence check before the receipt write |
| fcce6d7 / 5e02ee7 | 2026-11-23 | `already has a recorded wait` |

**SendMessage to main.** A background subagent in this session called `SendMessage(to="main")`. The result was `{"success":true,"message":"Message queued for the main conversation's next turn."}`, and the text arrived in main. Work forks are spawned as `subagentType:'fork'`, which run in the background.

# Change

- **New module `work_parallel_report_shape.py`.** It turns what a fork sent into the receipt body. It only moves, bounds and fills the fork's own words, and falls back to the lease's item id as data.
  - **Handoff:**
    - `evidence` is filled from next_step, then remaining, then done.
    - A missing or non-object `detail` becomes remaining text.
    - Strings and lists are bounded.
    - Unknown fields become `key: value` notes in blockers.
    - A worktree claim without a bound worktree becomes a note.
  - **Question:**
    - `blocking_todos` becomes the lease's own item.
    - Unknown fields are appended to the question.
    - Over-limit text is cut to the 2000-character limit.
    - A wait (`waiting_on` + `release_hint`) that cannot be recorded is left out and named in `wait_warning`. This covers a missing half, a bad hint, an overlong label, a missing assignment, an existing wait, a non-leaf item and a failed board write. The question and its receipt are still delivered, and an existing wait is kept rather than replaced.
  - **Completion:**
    - An artifact that is not a SHA-256 hex digest becomes the digest of the report. What was sent is kept in the evidence, and a `notes` line says so.
    - `detail` passes on as sent, so an approval-workflow goal still reads its own report fields (summary, changes, evidence_files, qa_results). Only the coordination receipt written for a non-workflow goal is adjusted to the receipt fields, and an unbound worktree claim is dropped there. The first version adjusted `detail` before the workflow check; Linux run 7 caught it as 5 failures in `test_work_approval_workflow_review` ("proposal report changes is required").
- **Why this cannot split a receipt from the ledger.** All shaping happens before any write, so the receipt and the ledger half are written together. The Prody 2026-11-22 n1076 split cannot recur.
- **Registry texts** (`work_texts.py`, regenerated into both mods): `mod_fork_rules` and `guard_report_format_recovery` now say that when `work_parallel_report` fails or ciel-runtime MCP cannot be called, the fork sends the same report with `SendMessage(to="main")` and also records it in the journal.
- **Main takeover stops the fork.**
  - `take_over` returns the lease's `host_id`.
  - On `main_takeover` or `recover_ended_fork`, the ciel-work host stops that native agent with TaskStop if it is still listed as pending, running or waiting in this process.
  - The result carries `fork_stop` with the agent id, whether it was stopped, and its status.

# Rework dead end (ciel-barcode n79/n80, Image #107)

The user reported "리워크 배포 실패하는겨웅도있어." This was measured from the barcode transcript `H--oneciel-ciel-barcode/41fe6023…jsonl` and workspace `e033df3994a6`.

**What blocked main:**

- Each fork's completion report named another worktree than its lease worktree. The stranded row `workspace_unavailable` refused approve with "approve refused; rework creates a fresh workspace".
- Main chose rework. The roll-forward then failed `stage_failed: stale root approval`, because goal n64 had gone back to planning once all 16 steps were done. The replacement leases 3eee17cb and c6aa7086 stayed `reserved` with no run, holding both P3 slots.
- Main then tried four ways out, and every one was refused:
  - `work_parallel_run n79`: "already has lease …; resume its worker with SendMessage"
  - `main_takeover 3eee17cb`: "unknown run"
  - `item_review close`: "close requires an idle submitted lease without a review or stranded row"
  - `item_review approve`: "stranded review already decided differently"

**Changes:**

- **Unbound reservation takeover:** `main_takeover` of an unbound reservation now follows the `ledger_takeover` path. That path does a main takeover in the ledger, cancels the reserved run and releases any P0 intent. Main can now take over a reservation that has no run.
- **Replacement ended by takeover:** `bound_replacement_ended` treats a replacement whose terminal reason is `main_takeover*` as ended, whatever its launch state. Its predecessor then leaves the review queue.
- **Close on a stranded row:** `item_review decision=close` on an active stranded row:
  - converges the legacy review;
  - releases an unbound replacement reservation;
  - marks the stranded row done;
  - retires the submitted lease with main's evidence.
  The board is not changed and the worktree is kept.
- **Approve on a stranded row stays refused.** The first push (ced3725) also let `approve` close an active stranded row. Theta CI then failed 8 tests across `rework_worktree`, `review_pin` and `slot_free_reports`. The pane text and the real-backend tests also state "approve refused; rework creates a fresh workspace". That approve change was taken back, because `close` and `main_takeover` already give main the way out that n79/n80 lacked. `slot_free_reports` now asserts delivery of an empty-evidence, path-artifact completion.

# Turn ended without a report (Test1 n324)

The user wrote: "n324 포크 세션은 턴 종료가 되었는데.. 완료 보고 안하고 끝난상태였어 … 그게 없어서 무한대기가댐", and then gave the rule: "포크세션이 완료 보고 없이 턴을 종료하고 에러상태가 아니면, (타임아웃, api, 에러가 아니면), 메인에게도 보고하고, 포크세션에게도 워닝을 줘야함".

**Why it waited forever.** A fork that ends its turn is listed with native status `waiting`. That status is not one of the terminal statuses (`idle`, `completed`, `failed`, `killed`), so its `running` lease kept its slot.

**Change (`parallelNoticeTurnEndedForks` in the ciel-work host):**

- It looks at running leases of this process whose fork is listed `waiting` and has no exit receipt, no resume in flight, no API retry and no recorded API error.
- After 60 s, the fork gets a warning with `$.session.send` ("Ciel Work 경고 …": report a completion or a handoff now).
- Main gets a notice naming the item, lease and fork, and the `main_takeover` path.
- This happens at most twice per lease in this process. A new episode starts only after the fork leaves `waiting` again.
- The texts are registry texts: `mod_fork_turn_ended_warning`, `_main`, `_line` and `_wake`.

# Ended-lease forks are stopped (Test1 n294/n324)

The user wrote: "지금도 294 324 두개 모두 종료되고 그냥 저렇게 stuck이자나".

**Measured from the Test1 ledger** (read-only probe `.local/tmp/agentid-probe/test1_runs.py`):

| Lease | Item | Lease state | Run state |
|---|---|---|---|
| 25bccbe8 | n294 | `unreported` | `handed_off` (its handoff went through at about 15:49Z) |
| e536d199 | n324 | `done` | archived, so not in the host view |

Both native forks were still listed.

**Change (`parallelStopEndedLeaseForks`, run at every native observation):**

- A listed fork that no open lease names is stopped once with TaskStop. "Names" means by `host_id`, `agent_name`, `dispatch_name` or a lease id inside its name.
- It is stopped at once when its lease was taken over, or when its run handed off or was superseded.
- It is stopped after 60 s otherwise (a closed lease, an archived run), and only when its name is a Work dispatch name. The 60 s covers a fresh fork's spawn-to-bind gap.
- These are never touched:
  - side and gate-checker forks;
  - forks being launched;
  - forks in `restart_revivable`;
  - forks with an open run;
  - anything when the host lease list is truncated.
- A rework starts a new fork under the replacement lease's own name, so stopping the old fork never takes a rework's agent.

# Plugin test budgets

`claude plugin test` for ciel-work had one failure at HEAD as well: "gate checker: a compact while main is idle …", timed out after 5,013 ms. It was traced in an isolated copy:

- The mod's compact hook finished: debug toasts showed `afternext` and `finally`, and with a 5 s mocked advance the test passed.
- With a 20 min mocked advance, the test ran every 2 s side tick: 60 claims per 2 mocked minutes, 600 in 20. That outlasted the kit's default 5 s of real time on this loaded host.
- The run went from 106 s to 232 s, and two other long-advance tests crossed 5 s ("older router …", "observatory … 10s press budget").

**Fix.** The gate checker tests that advance at least 5 mocked minutes now get `timeoutMs: 30000`, the same budget the fork API retry tests already use. The observatory test gets 20000, since it asserts the press itself under 7 s. No assertion changed.

# Verification

- **Windows test files:**
  - work_parallel_native: 28 OK.
  - work_parallel_finalization: the question/completion subset is 21 OK. The rewritten tests assert delivery and the warning text instead of refusal.
  - The three rewritten work_parallel_mcp tests pass.
  - The work_mod_write_gate takeover scenario passes:
    - running, waiting and pending forks are stopped;
    - a completed fork is not stopped;
    - an unbound lease reports no stop.
- **Linux (py311 container), changed test files:** all OK.

  | Test file | Result |
  |---|---|
  | work_mod_write_gate | OK (32 skipped, all retired) |
  | work_parallel_mcp | OK |
  | work_parallel_native | OK |
  | work_texts | OK |
  | work_approval_workflow_review | OK |
  | work_parallel_receipts | OK |
  | work_parallel_finalization | OK (137 s) |

- **New mod scenarios:**
  - `turn-ended-fork-notice`: waiting gives one warning and one notice; twice gives two of each; running or an API error gives none.
  - `ended-lease-forks-stop`:
    - the handed-off fork stops at once;
    - the closed-lease fork stops only after 60 s;
    - an open lease's fork, a rework fork under an open reservation, a non-Work fork and a completed fork are never stopped.
- **`claude plugin test`:** ciel-work 136/136 and ciel-work-gate 11/11.
- **Real `claude.exe` 2.1.352 load gate** (`--plugin-dir`, stub upstream): no refusal line. The ciel-work hooks ran (session.start, prompt.submit, agent.offer). register.js sha256 is `24fde81f…`.

# Deploy

**Publish.** theta CI on ced3725 failed with the 8 tests described above. 61284f9 published `0.2.51-theta.20261218-175018.61284f9`, and npm's gitHead matches.

**Installs.** `0.2.51-hotfix.61284f9` went to four targets: home, the npm global, G: and Grant (elevated). `installed_smoke_fork_report.py` gave ok=true on all four. That covers:
- handoff without evidence;
- the question wait warning;
- the path artifact digest;
- workflow detail passing as sent;
- the registry texts;
- the register.js sha.

**Live, Test1 at 17:33Z after the mod reloaded:**
- Main's `main_takeover` of n331 returned `fork_stop: agent a992f4013231137f0 stopped`.
- The turn-ended notice for n331 (lease 8b51c264) reached main once.
- The n294 and n324 forks have been missing from the native agent list since 15:49Z and 15:45Z. That is the router's native evidence `missing_since`, and their meta files say `finished: true`. So there was no running agent left to stop. What the user's screen still shows for them was not verified.

# Not claimed

- A report from a lease that is no longer active, for example after a takeover, is still refused by the ledger ("worker lease is not active"). That fork now has `SendMessage(to="main")` as its path.
- The approval-workflow checks from spec 4.6 (linked QA, evidence file hash) are the user's specified workflow and are unchanged.
