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
- Save each SOW as its own document inside its request's folder, as below.

### Where to save it: one folder per request

Every SOW of the same root item, or of the same request number, goes in **one**
first-level folder of the SOW folder:

```text
<SOW folder>/
  <anchor>-<short-title>/        one folder for the whole request
    sow.md                       the root item's SOW
    <step-title>.md              a child item's SOW
    <step-title>-rework-1.md     a rework addendum for that item
    <step-title>/sow.md          a child that has its own mockups or evidence
    mockups/
```

- **Look for the folder before creating one.** Read the `sow` paths of the
  request's items with `work_status(format="json", root_id="<root id>")`, then
  list the SOW folder for the request number. If either shows a folder, save the
  new document there. This also holds for a step added in a later session, by
  another agent, or under a new root for the same request. If there are already
  several, use the one that holds the root item's SOW.
- **The anchor is one ID that does not change**: the number of the request that
  started the work (message, issue or ticket). Without one, use the root item
  ID; if that is not assigned yet, use the short title alone. Do not start
  another folder because a child item, a follow-up message or a new phase has
  its own number. Write those related IDs inside the document.
- Go no deeper than `<anchor>-<short-title>/<step-title>/` for SOW documents.
- Leave existing folders where they are. Items refer to those paths, so moving
  or renaming one breaks the reference.
- This is advice. The runtime does not check where a SOW is saved.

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

## 4. 벤치마킹
타 제품·유사 제품·공개 구현이 같은 문제를 어떻게 푸는지 공식 문서·저장소·릴리스 노트에서 조사하고, 이 SOW에 어떻게 반영했는지 적습니다. 확인하지 못한 것은 '확인 못 함'으로 쓰고, 비교 대상이 없으면 찾아본 범위와 이유를 적습니다.

| 제품·구현 | 해당 기능·방식 | 출처 (URL·문서·버전) | SOW 반영 (섹션·내용) 또는 미반영 이유 |
|---|---|---|---|
| | | | |

## 5. 구현 구체화
구현 포크가 추측하지 않도록 파일·함수·요소(ID/클래스)·데이터 구조·인터페이스·핵심 로직(계산식·상태 전이·경계/예외 처리)을 구체적으로 적습니다. 화면·시각 작업이면 레이아웃 구조, 좌표·비율·진행/시선 방향, 색상·타이포, 반응형 브레이크포인트, 애니메이션 연동 방식을 명시합니다.

| 파일 | 함수·위치·요소 | 변경 및 구체 명세 | 이유 |
|---|---|---|---|
| | | | |

### 스텝별 작업지시
포크 하나가 끝내고 검증할 수 있는 크기로 순서대로 나눕니다. 포크는 자기 줄만 읽고도 무엇을 어디에 어떻게 하고 무엇으로 통과를 확인하는지 알 수 있어야 합니다.

| 스텝 (Work 아이템 ID) | 할 일 (동작 순서) | 대상 파일·화면·데이터 | 통과 QA | 건드리지 말 것 |
|---|---|---|---|---|
| | | | | |

## 6. 목업
구현 포크가 디자인·구도·컨셉을 짐작하지 않고 바로 구현을 시작할 수 있는 수준의 완성도 높은 정적 시안과 참고 자료를 만들어 SOW 폴더의 mockups/에 두고 연결합니다. 단, **목업은 완성품이 아닙니다.** 실제 구현을 위한 디테일한 수치·로직·동작 명세는 섹션 5와 7에 말과 표로 구체적으로 적습니다.
- 화면·시각·웹 작업: 현재 화면 스크린샷(기존 화면이 있을 때)과 레이아웃·비율·색상·폰트·요소 배치·방향성·핵심 디테일을 명확히 보여 주는 좋은 퀄리티의 정적 시안(이미지·SVG·HTML 시안 및 브라우저 스크린샷 등)을 mockups/에 두고 연결합니다.
- **완성품 작성 금지**: 목업에 실제 프로덕션 코드나 JavaScript 동작 로직(애니메이션 루프, 이벤트 핸들러, 상태 관리, 비즈니스 로직, API 연동 등)까지 구현해 포크가 목업 파일을 그대로 복사해 제출할 수 있는 완성본을 만들지 마십시오.
- 화면이 없는 작업(CLI·API·백엔드·프로토콜): 포크가 바로 구현을 시작할 수 있는 핵심 입출력 예시, 주요 요청·응답 JSON 스키마와 오류 예시, 상태 전이·흐름도를 명확히 넣습니다.
- 사용자가 사전 목업 파일 생성을 명시적으로 금지한 경우에만 파일 생성을 생략하고, 그 이유와 레이아웃·좌표·시각·입출력 명세를 이 섹션에 직접 적습니다.

| 화면·산출물 | 목업 형식 (이미지·SVG·HTML 정적 시안·스크린샷·흐름도·예시 입출력) | 파일 | 포크가 참고·일치시킬 점 |
|---|---|---|---|
| | | mockups/ | |

## 7. QA 검증 방법
메인이 검수 때 그대로 따라 실행해 같은 결과를 확인할 수 있게 적습니다. '재실행'·'비교 확인' 같은 방법 이름이나 '정상 동작'·'성공'·'이상 없음' 같은 모호한 기대 결과는 쓰지 말고, QA마다 아래처럼 명령·클릭·입력값과 검증 가능한 구체적 기대 결과(정확한 출력값·종료 코드·HTTP 상태/필드·화면 문구/요소 상태)를 씁니다. 반드시 **점검해야 할 정상 기준**과 함께 **네가티브(피해야 할) 검수사항**—나오면 즉시 실패로 판정할 금지 패턴·오류·퇴화(예: placeholder/임시 구현, 방향·정렬·접점 오류, 겹침·잘림·명암 불량, 콘솔/런타임 에러, 고장 나도 통과하는 허수 테스트, 기존 기능 회귀)—도 구체적으로 적습니다.

| QA | 검증 대상 | 통과 기준 (구체적 값·상태) | 네가티브 기준 (나오면 즉시 실패) | 증거 경로 |
|---|---|---|---|---|
| QA-1 | | | | |

### QA-1 <검증 대상>
- 전제 조건: 환경, 데이터, 계정, 먼저 해 둘 일

| 단계 | 실행 (명령·클릭·입력값) | 기대 결과 (정확한 값·문구·상태·종료 코드) | 남길 증거 |
|---|---|---|---|
| 1 | | | |
| 2 | | | |

- 네가티브 / 피해야 할 검수사항 (금지 패턴·즉시 실패 조건과 그때 할 일):

### 조건별 테스트
같은 테스트를 같은 조건으로 다시 하면 같은 값만 나옵니다. 결과가 달라질 수 있는 조건을 골라 값까지 적습니다: 입력값·경계값, 데이터 양과 상태, 계정·권한, 순서·반복·동시 실행, 화면 크기·환경, 실패 상황(오류·끊김·빈 값).

| 조건 | 바꾸는 것 | 구체적 값 | 실행 (명령·클릭·입력값) | 기대 결과 (정확한 값·문구·상태·종료 코드) | 남길 증거 |
|---|---|---|---|---|---|
| C-1 기준 | | | | | |
| C-2 | | | | | |
| C-3 | | | | | |

### 포크 자체 리뷰
포크가 제출하기 전에 스스로 회차별로 확인할 내용을 이 작업에 맞게 적습니다(회차 수는 `work_parallel_status`의 `work_fork_review_min_by_priority`에서 이 스텝 우선순위에 정해진 값, 리워크도 같음, 한 회차에 여러 줄 가능). 아래 표의 행 수는 예시이니 그 값에 맞춰 행을 줄이거나 늘립니다. 회차마다 위 표에서 다른 조건을 쓰고, '꼼꼼히 확인' 같은 말 대신 볼 파일·화면·데이터, 실행할 명령·클릭과 비교 대상, 결함으로 볼 조건을 씁니다.

| 회차 | 이번에 쓸 조건 (C-n) | 볼 대상 (파일·화면·데이터) | 확인 방법 (명령·클릭·비교 대상) | 결함으로 볼 조건 | 남길 기록 (스크린샷·로그) |
|---|---|---|---|---|---|
| 1 증거와 QA 방법의 허점 | | | | | |
| 2 요구사항·원본 대조 | | | | | |
| 3 기존 기능 영향 | | | | | |

## 8. 완료 기준

## 9. 위험과 롤백

## 10. 산출물
```

How to fill it in:

| Section | Write | Not enough |
| --- | --- | --- |
| 1 | What happens today, why it must change, and the source (`file:line`, message link) | Only message numbers or links |
| 2 | Goals a reader can measure; non-goals that name nearby work left out | A list of prohibitions |
| 3 | Interfaces, files and data that must not change; approvals and waits needed first | "Do not touch TEST" alone |
| 4 | How comparable products and public implementations handle the same problem, each with its source (official docs, repository, release notes), and which SOW section took what from it, or why not. Write "확인 못 함" for what you could not verify | Product names from memory with no source, or research with no line saying what changed in the SOW |
| 5 | One row per file, function, or UI element to change with concrete specs (symbols/IDs, data structures, formulas, state transitions, edge cases; for UI/visual work, layout coordinates, proportions, facing/motion direction, palette, typography, breakpoints, and animation mechanics), then one work order per step so a lighter coding fork can implement without guessing. For research, list what to read and the question each answers | A to-do list with no location, or a one-line file summary that forces the fork to invent design or logic |
| 6 | **High-quality static mockups (not finished code)** under `mockups/` and linked here so the fork can start implementing right away without guessing design or layout. For UI/visual work: a screenshot of the current screen (when one exists) plus high-quality static visual mockups (images, SVG, static HTML, and browser screenshots) locking in layout, proportions, palette, typography, element placement, and facing/motion direction — **never** write production code, JS runtime logic (animation loops, event handlers, state management, API wiring), or a finished deliverable the fork could just copy. Put the detailed implementation specs in Section 5 in words/tables. For non-UI work: clear CLI/API I/O examples, key JSON request/response schemas, error payloads, and state/flow diagrams. Omit mockup files only if the user explicitly forbids them, and write the equivalent layout/coordinate/I/O spec directly here | Implementing the finished product inside `mockups/` (doing the fork's coding work), or giving a vague/rough sketch that leaves the fork unable to start implementing |
| 7 | One summary row per claim (including **negative / must-avoid criteria**), then numbered steps for each QA: preconditions, the exact command, click or input of each step, concrete positive expected results (exact output, exit code, HTTP status/fields, UI text/state, mockup match), **explicit negative / must-avoid failure conditions** (anti-patterns that immediately fail QA: placeholders/stubs, wrong facing or motion direction, misaligned contacts, overlaps/clipping/poor contrast, console/runtime errors, tests that still pass on broken code, regressions, forbidden dependencies), and the evidence it leaves. Main reviews before `work_execute` that both positive and negative criteria are concrete | Method names ("run it again", "compare", "E2E"), vague expected results ("works", "succeeds", "OK"), checking only positive existence without negative/must-avoid failure criteria |
| 7, tests by condition | The conditions under which this piece of work could behave differently, each with its concrete value, how to run it and the exact expected result. Pick the ones that matter here: input and boundary values, amount and state of data, account and permission, order, repetition or parallel runs, screen size and environment, failures (error, disconnect, empty) | The same command listed several times, "various inputs", or a condition with no value |
| 7, fork self-review | What the fork checks by itself in each round before it submits, written by main for this piece of work with **as many rounds as `work_fork_review_min_by_priority` gives for the step's priority** (read it from `work_parallel_status`; the number of rows in the template and examples is not the number to use): which conditions (C-n) this round uses, different from the other rounds; the files, screens or data to open; the command, click or original/mockup to compare with; what counts as a defect; and the screenshot or log to keep | "Review twice", "check carefully", fewer rounds than that number, the same conditions in every round, or the same generic rows in every SOW |
| 8 | The conditions for calling it done, by QA number | Repeating the to-do list |
| 9 | What can go wrong, how it is noticed, and how to undo it | Left out because the work is small |
| 10 | Each file or report, with its path | "Report the result" |

A filled QA:

```markdown
| QA | 검증 대상 | 통과 기준 (구체적 값·상태) | 증거 경로 |
|---|---|---|---|
| QA-1 | 버튼으로 받은 CSV가 화면과 같다 | 첫 줄이 `id,name,total`이고 총 13행(머리글 1 + 데이터 12) | `evidence/qa1/` |

### QA-1 버튼으로 받은 CSV가 화면과 같다
- 전제 조건: `npm start`로 띄운 로컬 서버, 시드 데이터 12건

| 단계 | 실행 (명령·클릭·입력값) | 기대 결과 (정확한 값·문구·상태·종료 코드) | 남길 증거 |
|---|---|---|---|
| 1 | `python -m pytest tests/test_export.py -k header` | exit 0, `1 passed` (수정 전에는 `AssertionError`로 exit 1) | `evidence/qa1/header.txt` |
| 2 | `http://127.0.0.1:3000/report` 에서 Export 클릭 | `report.csv` 다운로드 완료, 에러 배너 미표시 | `evidence/qa1/export.png` |
| 3 | `python -c "rows=open('report.csv').read().splitlines(); print(rows[0], len(rows))"` | `id,name,total 13` (머리글 1 + 화면의 12건) | `evidence/qa1/rows.txt` |

- 실패로 볼 조건과 그때 할 일: 행 수가 13이 아니거나 머리글이 다르면 완료 처리하지 않고 빠진 행을 기록
```

Filled conditions and self-review rows, for the same export button (here
the priority's review count is 3):

```markdown
| 조건 | 바꾸는 것 | 구체적 값 | 실행 (명령·클릭·입력값) | 기대 결과 (정확한 값·문구·상태·종료 코드) | 남길 증거 |
|---|---|---|---|---|---|
| C-1 기준 | 없음 | 관리자 계정, 데이터 12건 | QA-1 | 첫 줄 `id,name,total`, 총 13행 | `evidence/qa1/` |
| C-2 | 데이터 양 | 0건, 10,000건 | `seed.py --rows 0` / `--rows 10000` 뒤 Export | 0건: 머리글 1행. 10,000건: 10,001행, 5초 이내 | `evidence/c2/rows.txt` |
| C-3 | 데이터 내용 | 이름이 `김,철수`와 `a"b` | 두 행을 넣고 Export 뒤 `csv.reader`로 읽기 | 열 3개 유지, 이름이 원본과 같음 | `evidence/c3/quotes.txt` |
| C-4 | 계정·필터 | 조회 전용 계정, 필터 '이번 달' | 로그인 뒤 `/report` 열기, 관리자로 필터 적용 뒤 Export | 조회 전용: Export 버튼 없음. 필터: 화면의 행 수와 같음 | `evidence/c4/viewer.png`, `filter.png` |

| 회차 | 이번에 쓸 조건 (C-n) | 볼 대상 (파일·화면·데이터) | 확인 방법 (명령·클릭·비교 대상) | 결함으로 볼 조건 | 남길 기록 (스크린샷·로그) |
|---|---|---|---|---|---|
| 1 증거와 QA 방법의 허점 | C-2 | `evidence/qa1/*`, `tests/test_export.py` | 0건·10,000건으로 Export. 내보내기 함수가 빈 파일을 쓰게 잠깐 바꾸고 `pytest -k header` 실행 후 되돌림 | 행 수가 다름, 고장 낸 코드에서도 통과함 | `evidence/review1/rows.txt`, `broken.txt` |
| 2 요구사항·원본 대조 | C-3, C-4 | `/report` 화면, `report.csv` | 쉼표·따옴표가 든 이름과 조회 전용 계정으로 실행, 화면의 행 수·합계와 비교 | 열이 밀림, 필터가 반영되지 않음, 조회 전용 계정에서 버튼이 보임 | `evidence/review2/filter.png`, `viewer.png` |
| 3 기존 기능 영향 | C-3의 데이터 | `report.js`를 쓰는 인쇄·PDF 버튼 | 인쇄와 PDF를 눌러 수정 전 결과와 비교, `npm test` | 인쇄·PDF 결과가 달라짐, exit 0이 아님 | `evidence/review3/print.png`, `npm-test.txt` |
```

- **Make mockups high-quality and fork-ready, but never finished code.**
  The SOW and mockup are **not** the finished deliverable. Main (a frontier
  model) designs and reviews, while the coding fork (possibly a lighter model)
  does the actual implementation. Provide high-quality static mockups (images,
  SVG, static HTML, and screenshots) good enough for the fork to start
  implementing without guessing layout, proportions, palette, or directionality
  — **do not** write production code, JS behavior/animation loops, or a finished
  product the fork can just copy and submit. Write the thorough, unambiguous
  details needed to complete implementation (files, symbols, coordinates,
  formulas, state transitions, edge cases, positive and negative QA criteria) in
  Sections 5 and 7 in clear prose and tables.
- **Vary the conditions; do not repeat a test.** The same test under the same
  conditions gives the same value, so a second run adds nothing. Give each round
  different conditions from the table, and say the exact value of each.
- **Main writes how the fork reviews itself.** Check `work_parallel_status` for
  `work_fork_review_min_by_priority` (P0-P2 default 1, P3-P5 default 5) and write that many distinct rounds, for a rework too.
  Leave `review_min` out of `work_parallel_run` so the setting applies; pass it
  (0–10) only to give this fork a different number on purpose. The fork follows these rows before it submits, so name real targets
  of this piece of work. Think of what its QA would miss: a check that passes on
  broken code, visual/semantic defects (wrong facing direction, misaligned
  contacts, overlaps, clipping), a permission or default the QA never sets,
  another feature on the same code. Give each leaf that needs its own rows its
  own SOW or its own rows. Without them the fork falls back to general views.
- A small item can be short, but still write **goal and non-goals**, the
  **benchmark**, **concrete implementation details**, **high-quality static
  mockups** (not finished code), the **QA steps**, and **risks and rollback**.
  If one does not apply, say so in one line with the reason. A UI change needs
  a high-quality static **mockup** (image/SVG/HTML) however small it is.
- **How to write it (you decide what analysis the request needs).** Stay within
  `work_status(format=json).sow.minutes` minutes from the request to `work_parallel_run`
  (0 means unlimited), unless the user names another time; that time always takes precedence.
  This is guidance, nothing is stopped. Read the
  related code yourself and write the files and functions (or screen elements and
  settings) to change, the current behavior, what changes, what else it affects and
  what must not be touched; mark any location you could not confirm as needing
  confirmation instead of guessing. For a defect, trace the symptom's path through
  the code from start to end before choosing a fix, compare similar code that already
  does the same thing correctly, and write the evidence for the cause, at least two
  fixes compared with the reason for the chosen one, and how it could fail. Make a
  mockup only when a screen changes, short and in any style. QA states, per key
  requirement, how to check by real execution, the reference value and the failure
  condition.
- Give separate requests separate SOWs, each in its own request folder. If one
  SOW holds work that needs its own approval or its own fork, split it into child
  items; their SOWs stay in the same request folder.
- The format is a guide, not a layout the runtime checks.

### Attach it

- A fork receives only its leaf note and the SOW **attached** to the item or an
  ancestor. A document you wrote but did not attach never reaches it. Plan, add
  and execute results name steps that would arrive with only a title and SOW
  documents that are not attached.
- **Pass `sow` when creating the item**, not only as a later update. Read the
  configured template and write the actual document, then include its path in
  `work_plan_set` or `work_node_add`. Each nested child can also carry `sow`:

  ```text
  work_plan_set(goal="Implement export", sow="SOW/4821-export/sow.md",
                children=[{title:"Export phase", sow:"SOW/4821-export/export-phase.md",
                           children:[{title:"Verify export"}]}],
                expected_version=<current board version>)
  work_node_add(parent_id="<parent id>", title="Verify cancellation",
                sow="SOW/4821-export/verify-cancellation.md",
                expected_version=<current board version>)
  ```

  Here 4821 is the request number, and the step added later goes in the same
  folder. The document path does not need to contain an item ID. For an existing item,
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
- If the assignment carries `sow`, read that whole document before working
  (its text is normally included ahead of the assignment, as `<sow>`):
  follow your step's work order and scope, run each QA it lists for your step, and put each QA's command,
  result and evidence path in the completion `evidence` and
  `detail.verification`. Where the SOW and the board note disagree, follow the
  board and say so in the report. With no SOW, read the `sow_candidates` in
  the assignment (documents nobody attached yet) or look in the SOW folder for
  one about your item or its parents, and report the path you used; if there
  is none or you cannot read it, follow the board note and assignment; do not stop or ask only because of it.
- Where the SOW has mockups, build to them and put a screenshot of the real
  screen in the evidence.
- A rework assignment may also carry `sow_addendum`. Read it with the original
  SOW: it adds review instructions and QA, and does not replace the original.
- While running, the host may send a SOW update when the reference or document
  content changes, or after a restart. Read the current SOW/addendum again,
  compare it with completed work and QA, and continue within the approved
  assignment. The notice is not new scope or approval.
- **Review your own result before you submit it to main.** The fork session does
  these reviews itself, at least as many times as the assignment's `review_min`
  or the setting of its priority says (`work_fork_review_min_p0`..`_p5`, or
  `work_fork_review_min` for all of them; 0 = off). A rework starts the rounds
  again; earlier records do not count for it. **Change the conditions in every
  round** (input and boundary values, amount and state of data, account and
  permission, order, repetition or parallel runs, screen size and environment,
  failures): the same test under the same conditions only gives the same value,
  so a round with the `conditions` of an earlier one is not counted. Follow the
  SOW's `조건별 테스트` and `포크 자체 리뷰` rows for each round. Without them,
  choose the conditions yourself and cover these views across the rounds:
  1. **Evidence and QA method.** Compare every completion condition and QA with
     the actual evidence on the final state, and look for holes in the QA itself:
     a check that passes even when the thing is broken, a missing case, a vague
     expected result.
  2. **Requirements and existing features.** Do not assume your conclusion is
     right. Read the SOW and note, the original and your actual changes again as a
     reviewer would, and run what looks different, including permissions, defaults
     and boundary values. Test the existing features that share what you changed,
     and open the files of each QA step: a screenshot for a screen, a log
     (command, output, exit code) for a run.

  Reproduce each finding, fix only the ones that are right and inside your
  assignment, and re-run the QA they affect. When the same problem comes back a
  second time, stop and report it as remaining. Record each round:

  ```text
  detail={summary, coverage, verification,
          reviews:[{checked:"what was checked and how",
                    conditions:"what this round varied, with the values",
                    evidence:"screenshot and log file paths",
                    findings:"defects found and fixed, what is left, or none"}]}
  ```

  A completion with fewer rounds comes back with what is missing. **It is
  never a dead end:** if you cannot review more, or it does not fit this work,
  report again with `detail.review_skip_reason` and your reason; it is submitted
  and main sees the reason. A lease returned three times is submitted as it is.
  Questions and handoffs are never returned. Never write down a review you did
  not do.
- **As a rework fork**, read main's instructions (`<rework>`) and any addendum
  first. Reproduce the failing condition main describes before changing anything,
  fix it, confirm the exact success values under that same condition, then do
  your review rounds with other conditions.
- Report with `work_parallel_report` using the exact `lease_id` and
  `worker_token`. A completion's `artifact` is the SHA-256 of a real result
  file (report, changed file or saved diff), never a commit ID. If reporting
  fails or the ciel-runtime MCP is unreachable, send the result, the worktree
  path and the remaining work to main with `SendMessage(to="main")`.

## Review as main

Verify the fork's work yourself before `work_parallel_item_review`
(`approve` or `rework`, with `expected_finalization_version`): **re-run each
QA** in the SOW steps and the leaf note (command, E2E run or screen) and compare
the real screen with the mockups. Check that each QA's expected result is
concrete (exact values, exit codes, HTTP status/fields, UI text/state — not
vague "works"/"OK"); if it is vague, tighten it to a verifiable expected result
and verify against it. Then open the fork's evidence and changes. A fork's
"pass" is not evidence, and reading its evidence files alone is not a review.
Where you cannot run a QA yourself, say why in the review `evidence`. A missing
SOW is never by itself a reason for rework.

The fork's own review rounds are at the end of the completion's `verification`
(`Self-reviews before submission: ...`), with the reason when it submitted fewer
than the setting asks for. They show where to look; they do not replace your
review. If the count itself gets in the way of a fork, tell it to submit with
`detail.review_skip_reason`, or change the number with
`work_live_settings(key="work_fork_review_min_p3", value="0")` for that priority
(0 = off).

### Ask for rework

The rework fork acts on what you write, so say more than why it was returned.
Give it all four, in the call itself or in an addendum document:

- **Each defect** (`findings`, one entry each): the conditions and exact steps
  that show it, the actual result and the expected one, and your evidence.
- **What to fix, where, and what to leave alone** (`rework_instructions`).
- **The success condition of each QA, exactly**: the command or click, and the
  value, text, status or exit code it must give. If the first SOW was vague here,
  make it exact now.
- **The self-review rounds**, again as many as the fork's `review_min` or
  its priority in `work_fork_review_min_by_priority` says, with conditions that differ from
  each other and from the ones already tried.

`evidence` (up to 2,000 characters), `rework_instructions` (no length limit),
`findings` and the `rework` packet all reach the rework fork word for word. A
rework with `evidence` alone is still accepted; the reply only reminds you.

For more than a few lines, write an addendum beside that item's SOW, in the same
request folder (for example
`<SOW folder>/<anchor>-<short-title>/<step-title>-rework-1.md`), and pass
`sow_addendum="<path>"` to `work_parallel_item_review`. This keeps the original
item SOW intact and delivers the addendum to the rework fork alongside it.

```markdown
# <작업 제목> 리워크 1
원래 SOW: <경로> / 반려한 결과: <리스·보고서 경로>

## 1. 결함과 재현
| 결함 | 조건 (값·데이터·계정) | 재현 단계 | 실제 결과 | 기대 결과 | 증거 |
|---|---|---|---|---|---|
| 1 | 이름이 `김,철수`인 행 | Export 클릭 뒤 `csv.reader`로 읽기 | 열 4개 | 열 3개, 이름 `김,철수` | `evidence/main/quotes.txt` |

## 2. 고칠 것 / 건드리지 말 것
- 고칠 것: `export.py`의 `write_row()`에서 쉼표·따옴표가 든 값을 감싸기
- 건드리지 말 것: 머리글 순서, 인쇄·PDF

## 3. QA 성공 조건
| QA | 실행 (명령·클릭·입력값) | 성공 조건 (정확한 값·문구·종료 코드) | 반려 때 나온 값 | 남길 증거 |
|---|---|---|---|---|
| QA-1 | `python -m pytest tests/test_export.py -k quotes` | exit 0, `1 passed` | 테스트 없음 | `evidence/rework1/quotes.txt` |

## 4. 포크 자체 리뷰 (우선순위의 횟수가 3일 때, 회차마다 다른 조건)
| 회차 | 이번에 쓸 조건 | 볼 대상·확인 방법 | 결함으로 볼 조건 | 남길 기록 |
|---|---|---|---|---|
| 1 | 이름에 줄바꿈, 빈 이름 | Export 뒤 행·열 수 비교 | 행이 늘거나 열이 밀림 | `evidence/rework1/newline.txt` |
| 2 | 10,000건, 인쇄·PDF | 수정 전 결과와 비교 | 5초 초과, 인쇄·PDF가 달라짐 | `evidence/rework1/print.png` |
| 3 | 조회 전용 계정, 0건 | `/report` 접근 뒤 Export 결과 확인 | 권한 없는 버튼 노출, 머리글 누락 | `evidence/rework1/viewer.png` |
```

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
