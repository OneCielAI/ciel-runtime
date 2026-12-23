---
name: work-operations
description: Plan and operate a Ciel Work board, including drafting and attaching the Statement of Work (SOW), dispatch, fork reports, main review, external waits, and original-fork resume. Use before creating or updating a Work plan or operating its forks.
---

# Ciel Work operating checklist

## First check

Read `/work-mode help`, `work_status`, and `work_parallel_status` before
dispatching, reporting, waiting, or reviewing. Inspect the exact board,
priority, existing leases, and native-agent evidence. The live board and
leases are authoritative; this skill does not authorize work.

## Set up the board (main)

1. Read `work_status(format="json")` for the board version and `sow.dir` /
   `sow.template`. Use the current conversation's board; do not invent a
   session ID. Ciel Work tracks a plan and its execution; it is not native Plan Mode.
2. Classify new requests: use `work_plan_set` for an independent goal and
   `work_node_add(parent_id=...)` for an extension of an existing item. An
   independent goal queues without pausing approved work. Structure the plan
   as goal → phase → task → verifiable step. A leaf's `note` should identify
   its scope, what must not change, and how to verify the actual result.
3. **Always write and attach a SOW when creating a Work board plan.** Use the
   configured template as a reference; do not attach the blank template itself.
   Follow the SOW steps below, then read back the goal and its children.
4. Call `work_execute` for the intended goal, with the current board
   `expected_version`. If it asks for confirmation, use `user_confirmed=true`
   only after the user actually approves. To refine an approved plan, use
   `within_scope=true` only within the approved scope; get review for new scope.
5. Track execution with `progress` and verification with `evidence`.
   `title` and `note` describe scope: editing them may return that goal to
   planning. Before retrying a stale-version write, read the board again and
   check whether the change is still needed. Use `work_focus` for a user's
   request to work on existing items first; focus is not a hold on other work.

## Write and attach the SOW

- **Before writing, open and read the template file** at
  `work_status(format="json").sow.template`. A workspace can configure its own
  (`work_sow_template`, folder `work_sow_dir`); then follow that one. The default
  is `<workspace>/SOW/sow-template.md` and has the format below. Do not modify
  the template file while drafting an item's SOW.
- Save a separate document such as `<SOW folder>/<item ID> <short title>/sow.md`.

### SOW format

```markdown
---
type: sow
title: <작업 제목>
item_id: <Work 아이템 ID>
status: draft
---

# <작업 제목>

## 1. 오버뷰
배경 사실, 현재 동작, 왜 하는가.

## 2. 목표 / 비목표
- 목표: 측정 가능한 결과
- 비목표: 이번에 하지 않는 것

## 3. 범위와 제약
- 바꾸면 안 되는 것 (인터페이스, 파일, 데이터)
- 따를 저장소 규칙·코딩 표준
- 선행 조건·대기

## 4. 구현 구체화
| 파일 | 함수·위치 | 변경 | 이유 |
|---|---|---|---|
| | | | |

단계: 포크 하나가 끝내고 검증할 수 있는 크기로 나눈 순서.

## 5. QA 검증 방법
| QA | 검증 대상 | 방법 (명령·E2E·스크린샷·로그) | 기대 결과 | 증거 경로 |
|---|---|---|---|---|
| QA-1 | | | | |

## 6. 완료 기준

## 7. 위험과 롤백

## 8. 산출물
```

How to fill it in:

| Section | Write | Not enough |
| --- | --- | --- |
| 1 | What happens today, why it must change, and the source (`file:line`, message link) | Only message numbers or links |
| 2 | Goals a reader can measure; non-goals that name nearby work left out | A list of prohibitions |
| 3 | Interfaces, files and data that must not change; approvals and waits needed first | "Do not touch TEST" alone |
| 4 | One row per file or function to change, then steps one fork can finish and verify. For research, list what to read and the question each answers | A to-do list with no location |
| 5 | One row per claim: exact command or screen, the expected result, and where the evidence is saved | "Test it", or completion criteria instead of a table |
| 6 | The conditions for calling it done, by QA number | Repeating the to-do list |
| 7 | What can go wrong, how it is noticed, and how to undo it | Left out because the work is small |
| 8 | Each file or report, with its path | "Report the result" |

A filled QA table:

```markdown
| QA | 검증 대상 | 방법 (명령·E2E·스크린샷·로그) | 기대 결과 | 증거 경로 |
|---|---|---|---|---|
| QA-1 | CSV 첫 줄이 머리글이다 | `python -m pytest tests/test_export.py -k header` | exit 0, 수정 전에는 실패 | `evidence/header.txt` |
| QA-2 | 버튼으로 파일이 내려받아진다 | 보고서 화면에서 Export 클릭 | `report.csv` 저장, 행 수가 화면과 같음 | `evidence/export.png` |
```

- A small item can be short, but still write **goal and non-goals**, the
  **QA table**, and **risks and rollback**. If one does not apply, say so in one
  line with the reason.
- Give separate requests separate SOWs. If one SOW holds work that needs its own
  approval or its own fork, split it into child items.
- The format is a guide, not a layout the runtime checks.

### Attach it

- **Pass `sow` when creating the item**, not only as a later update. Read the
  configured template and write the actual document, then include its path in
  `work_plan_set` or `work_node_add`. Each nested child can also carry `sow`:

  ```text
  work_plan_set(goal="Implement export", sow="SOW/export/sow.md",
                children=[{title:"Export phase", sow:"SOW/export/phase.md",
                           children:[{title:"Verify export"}]}],
                expected_version=<current board version>)
  work_node_add(parent_id="<parent id>", title="Verify cancellation",
                sow="SOW/cancellation/sow.md",
                expected_version=<current board version>)
  ```

  The document path does not need to contain an item ID. For an existing item,
  or if the chosen filename needs its newly assigned ID, save the document and
  attach or replace the reference with `work_node_update`:

  ```text
  work_node_update(id="<goal id>", sow="<actual SOW document path>",
                   expected_version=<current board version>)
  ```

  Children inherit the nearest ancestor's reference; add a child-specific
  SOW only when it needs a separate scope or verification plan. `sow=""` on
  update clears that item's own reference. Use a path the assigned agent can
  resolve from its worktree; do not assume a relative path names the same file
  in both the main workspace and the fork.
- **With the default `work_sow_requirement=optional`, this is an agent practice,
  not a runtime gate.** A missing, unreadable, or differently formatted SOW
  must not block board creation, execution, dispatch, reporting, or review.
  If the operator explicitly selects `work_sow_requirement=required`, a new item
  needs its own or an inherited SOW reference in its creation call. Supply `sow`
  at creation; the runtime still does not check file existence or document format.
  Existing items, updates, execution, reporting and review are not retroactively
  blocked by this creation-only setting. Never add a wait or reject a result
  solely because a referenced document cannot be read.

## Work as a fork

- Work in the assigned worktree (`work_parallel_status` →
  `leases[<id>].workspace.path`) and stay inside the assigned leaf.
- If the assignment carries `sow`, read that document first: follow its scope
  and implementation plan, run each QA it lists, and put each QA's command,
  result and evidence path in the completion `evidence` and
  `detail.verification`. Where the SOW and the board note disagree, follow the
  board and say so in the report. With no SOW, or one you cannot read, follow
  the board note and assignment; do not stop or ask only because of it.
- A rework assignment may also carry `sow_addendum`. Read it with the original
  SOW: it adds review instructions and QA, and does not replace the original.
- While running, the host may send a SOW update when the reference or document
  content changes, or after a restart. Read the current SOW/addendum again,
  compare it with completed work and QA, and continue within the approved
  assignment. The notice is not new scope or approval.
- Report with `work_parallel_report` using the exact `lease_id` and
  `worker_token`. A completion's `artifact` is the SHA-256 of a real result
  file (report, changed file or saved diff), never a commit ID. If reporting
  fails or the ciel-runtime MCP is unreachable, send the result, the worktree
  path and the remaining work to main with `SendMessage(to="main")`.

## Review as main

Open the evidence yourself before `work_parallel_item_review`
(`approve` or `rework`, with `expected_finalization_version`). A fork's "pass"
is not evidence. When the item has a SOW, also check the reported QA results
against its QA section; the decision still rests on the evidence. A missing
SOW is never by itself a reason for rework.

When requesting `rework` with additional instructions, save them as a separate
addendum document (for example `<SOW folder>/<item ID> <short title>/rework-1.md`)
and pass `sow_addendum="<path>"` to `work_parallel_item_review`. This keeps
the original item SOW intact and delivers the addendum to the rework fork
alongside it.

## Tool map

| Need | Tool | Notes |
| --- | --- | --- |
| Read the board, version, SOW paths | `work_status` | `format="json"`; `root_id` / `item_id` read one item without selecting it |
| New goal with its plan | `work_plan_set` | `goal`, `children`, `note`, `priority`, `sow`; `root_id` replaces that goal's plan |
| Add under an item, or a new goal | `work_node_add` | `parent_id`, `title`, `children`, `sow`, `within_scope` |
| Progress, evidence, status, waits, SOW | `work_node_update` | `progress`, `evidence`, `status`, `waiting_on` + `release_hint`, `clear_wait`, `sow` (`""` clears) |
| Approve a plan for execution | `work_execute` | `root_id`; `user_confirmed=true` only after the user agreed |
| Order and focus | `work_reorder`, `work_select`, `work_focus`, `work_urgent` | pass `user_requested=true` only for an explicit user request |
| Remove an unneeded item | `work_node_remove` | archived first; not a completion |
| Forks, slots, leases | `work_parallel_status`, `work_parallel_configure` | the host dispatches runnable leaves; `work_parallel_run` is manual dispatch |
| Fork report | `work_parallel_report` | `question`, `completion`, `handoff` |
| Main review | `work_parallel_item_review` | `approve`, `rework`; `close` ends an idle unreviewed result |
| Recovery | `work_parallel_event` | start with `event="fork_diagnose"` and the exact `lease_id`, then use the event it returns |

## Use host events and automated checks

- Do not poll `work_status`, `work_parallel_status`, or the board through a shell
  just to wait for a fork, gate, review, or release. The host delivers Work
  events. With no independent work to do, end the turn. Use the first-check
  tools for a specific operation, not as a monitoring loop.
- Before auditing Work rules by hand, run the existing read-only diagnostic
  for the relevant session or item (for example, `ciel-runtimectl work capacity`
  for slot pressure, `work reviews` for submitted results, or `work audit`
  for recorded actions, all with `--session S`). Use its output to narrow the
  investigation; inspect the exact lease, receipt, or approval only where evidence is missing
  or conflicting. Do not infer a violation from a missing observation.
- For a recurring audit, put deterministic checks in the host and report a
  finding when it changes. Keep approval and ambiguous evidence for human or
  main review. Do not turn a diagnostic finding into approval, release a wait,
  or mutate live state just to verify a rule.

## Priorities and slots

- The board stores only `P1`-`P5` canonical priorities. A P0 root is stored as
  canonical `P1` plus an exact active P0 marker/intent in the P0 sidecar.
- P0 is a separate capacity-excluded lane. `P1`-`P5` use per-priority
  concurrent fork-session limits; focused work is ordered before unrelated
  runnable Work.
- Planning `P0` work may dispatch only through the exact P0 intent/bypass. An
  ordinary P1-P5 item is not approved merely because its prose says P0, and no
  waiting text, answer, or side decision is execution approval.

## Lease states

- `running` with `slot=true` means the fork may report.
- `waiting_input` with `slot=false` is parked input waiting; it does not occupy
  an execution slot.
- `submitted` means the fork's result was parked for main review; it does not
  mean main accepted it.
- `accepted`, `cleanup_pending`, `done`, `unreported`, and `orphaned` are later
  lifecycle states. Do not infer termination from `missing_since` or an idle
  native-agent list entry alone; use the confirmed native status and receipts.

## Start once

Reuse an existing lease/fork whenever one exists. Before starting a new fork,
inspect `work_parallel_status` for the assigned item's existing lease, host,
agent name, state, slot, and wait fields. Reuse the same lease and original
fork for retries. Do not start a duplicate Agent for an item with an active
lease or with a result still pending main review.

## Report a question that outside evidence can release

Use `work_parallel_report(event="question")`; question_wait detail is exactly:

```text
detail={question, blocking_todos:[<assigned leaf item_id>], decision_needed,
        waiting_on, release_hint:{condition, lookup, prompt?, check?}}
```

- `blocking_todos` contains exactly one item: the assigned leaf `ITEM_ID`.
- `waiting_on` is one normalized line, 1..120 characters.
- `release_hint.condition` is 1..600 characters.
- `release_hint.lookup` is the read-only source/state/evidence to inspect,
  1..600 characters.
- `release_hint.prompt` is optional and 1..400 characters.
- `release_hint.check` is optional and versioned. For a new external wait, add
  `{version:1, kind:"external", source, target}` where `target` is the exact
  URL, message ID, run ID or file path to read. A hint without `check` stays
  valid; its text is read, never machine-interpreted.
- Internal checks are `item_done {item_id}`, `capacity_available {priority}`,
  `urgent_released {root_id}`, and `all {checks:[...]}` of those (and external).
  Use an internal check only when it is the whole release condition. A met
  check is a proposal for main to confirm against the current board, never an
  automatic release, approval, or execution authorization; any external or
  unknown part keeps the wait unverified.
- Put both `waiting_on` and `release_hint` only in `detail`, last, in the order
  shown above. Top-level waiting fields are not recorded.
- Never pass `item_id`, `answer`, `approved`, or an approval/execution field.
  A wait is never an answer, approval, or execution authorization.
- Before waiting on external results (GitHub PR, CI/CD, deployment), record
  the verified repository, PR number, head SHA, workflow/check, and run ID /
  attempt (when known) in `waiting_on` and `release_hint` on the assigned leaf
  so the SSE side actor can route the arriving result to the fork or main
  instead of polling with a running slot. If known, include the original Walkie
  conversation and thread root IDs in `release_hint.lookup`. Match the run and
  its conclusion separately: a matching thread is not release evidence.

The board records the exact assigned leaf's wait first. The question receipt
then records the same paired values, and only after both writes succeed is the
original lease parked as `waiting_input` without a slot. Question_wait
therefore requires waiting_on and a structured release_hint before parking;
pairless, malformed, orphaned, wrong/extra/duplicate blocking items, an
overlong wait, an existing wait, a non-leaf, a missing assignment, and a board
conflict are refused before any durable board, receipt, or lease transition.
The same lease remains `running` with its slot, so correct the report and retry
the same lease. Only start a wait once per lease. A main-only question may
omit the pair; do not fabricate a wait.

Example:

```text
work_parallel_report(
  lease_id="<lease>", worker_token="<token>", event="question",
  evidence="Message 42 needs a yes/no answer.",
  detail={question:"Which option is intended?",
          blocking_todos:["<assigned leaf item_id>"],
          decision_needed:"Reply yes/no on message 42.",
          waiting_on:"Message 42 yes/no answer",
          release_hint:{condition:"Message 42 has an explicit yes or no answer",
                        lookup:"Read message 42 and verify the explicit answer",
                        prompt:"Ignore mentions; the answer must be explicit"}})
```

## Gate and side verification

For a gate with a release hint, inspect `release_hint.lookup` read-only and
verify `release_hint.condition` against the original answer or evidence for the
current `waiting_on` text. Do not substitute a later changed or strengthened
answer, a pending approval, a merely-mentioned side decision, a self-sent
message, or an unverified lookup. Release only the exact recorded
`waiting_on` text with `action="update"`, `kind="request"`, and
`release_waits:[{id:<leaf>, waiting_on:<exact current text>}]`. A validated
release resumes the original lease/fork; do not create a replacement fork. If
the answer is not independently verifiable, leave the hint, wait, and parked
lease intact.

## Ordinary Work and review

Submitted means pending main review, not completion. Main reviews the evidence
and decides approve or rework. A prompt, waiting state, side decision, external
instruction, or release never becomes approval. Do not restart or replace a
submitted or waiting lease merely because it appears idle or absent.
