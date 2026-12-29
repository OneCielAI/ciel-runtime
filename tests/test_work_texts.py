"""Work texts are data: one source, generated for the mod, editable without a restart (2026-11-19)."""
import re
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_texts
from ciel_runtime_support import work_workflow_prompts as prompts
from ciel_runtime_support.work_mcp_tools import work_tool_schemas

HOOKS = Path(__file__).resolve().parents[1] / "ciel_runtime_support/claude_mods/ciel-work/hooks"


class WorkTextsTests(unittest.TestCase):
    def test_the_mod_defaults_file_is_generated_from_the_registry(self):
        generated = (HOOKS / work_texts.MOD_TEXTS_FILE).read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertEqual(work_texts.mod_texts_js(), generated)
        gate = HOOKS.parents[1] / 'ciel-work-gate' / 'hooks' / work_texts.MOD_TEXTS_FILE
        self.assertEqual(work_texts.mod_texts_js(), gate.read_text(encoding='utf-8'))

    def test_the_mod_keeps_no_literal_copy_of_a_registry_text(self):
        roots = (HOOKS, HOOKS.parents[1] / "ciel-work-gate" / "hooks")
        source = "\n".join(path.read_text(encoding="utf-8") for root in roots for path in sorted(root.glob("*.js"))
                           if path.name != work_texts.MOD_TEXTS_FILE)
        for name, text in work_texts.mod_defaults().items():
            self.assertNotIn(text[:60], source, name)
            # A host-only read projection can carry a managed text without a
            # plugin callsite; all remaining bundled mod texts must be consumed.
            if name == 'mod_fork_gate_recovery':
                router = (HOOKS.parents[2] / 'work_mcp_tools.py').read_text(encoding='utf-8')
                self.assertIn('"' + name + '"', router)
            else:
                self.assertIn("T('" + name + "'", source, name)

    def test_completion_guidance_checks_real_behavior_and_original_scope_coverage(self):
        main = work_texts.TEXTS['mod_instructions']
        for phrase in ('구현 항목을 분석만 한 결과로 완료하지', '버튼·호출부에 연결되지',
                       '결정적 스크린샷 경로', '원본 목록과 대상 구현', '자식이 전부 done이어도',
                       '증거를 보존해 pending/in_progress로 정정'):
            self.assertIn(phrase, main)
        self.assertIn('남은 일로 명시', work_texts.TEXTS['mod_fork_rules'])
        self.assertIn('미구현·미연결·미검증', work_texts.TEXTS['mod_completion_advice'])
        self.assertIn('Work는 추가로 거부하지 않습니다', main)

    def test_main_waits_for_host_notifications_without_polling(self):
        main = work_texts.TEXTS["mod_instructions"]
        for phrase in ("알림을 기다리기 위해", "work_parallel_status", "셸로 반복 조회하지", "턴을 끝냅니다"):
            self.assertIn(phrase, main)
        self.assertNotIn("알림을 기다리기 위해", work_texts.TEXTS["mod_fork_rules"])

    def test_side_default_allows_read_only_queue_status_answers(self):
        from ciel_runtime_support.side_intake_settings import DEFAULT_SIDE_INSTRUCTION

        self.assertIn('단순히 Work 보드 큐 상태만 묻는 질문', DEFAULT_SIDE_INSTRUCTION)
        self.assertIn('work_status로 읽기 전용 조회', DEFAULT_SIDE_INSTRUCTION)
        self.assertIn('action=answer, kind=status', DEFAULT_SIDE_INSTRUCTION)

    def test_ack_and_worker_guidance_cover_observed_failures(self):
        from ciel_runtime_support.side_intake_settings import DEFAULT_SIDE_INSTRUCTION

        self.assertIn('등록된 연동과 그 스키마만 사용', DEFAULT_SIDE_INSTRUCTION)
        for text in (prompts.DEFAULTS['side_source_instructions'],):
            for field in ('messages.work.get', 'version', 'UUID client_id', 'message_id', 'memo'):
                self.assertIn(field, text)
        for tool in ('Agent', 'Explore', 'TaskStop', 'SendMessage', 'work_parallel_report'):
            self.assertIn(tool, work_texts.TEXTS['mod_fork_rules'])

    def test_fork_rules_carry_the_complete_question_wait_contract(self):
        # The contract is its own text, appended only for a router that
        # advertises question_wait; the base rules never name the new fields.
        self.assertNotIn("waiting_on", work_texts.TEXTS["mod_fork_rules"])
        text = work_texts.TEXTS["mod_fork_question_wait"]
        for phrase in (
                "question_wait detail is exactly",
                "blocking_todos:[<assigned leaf item_id>]",
                "waiting_on",
                "release_hint:{condition, lookup, prompt?}",
                "1..120",
                "1..600",
                "1..400",
                "Never place waiting_on or release_hint at top level",
                "never pass item_id, answer, approved",
                "writes no board state, receipt, or lease/state transition",
                "same lease remains running/slotted",
                "Only start a wait once per lease",
                "waiting_on/release_hint are never an answer, approval",
                "verified by side/gate and resume resumes that original lease/fork",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_external_ci_wait_prompt_connects_the_worker_and_sse_actor(self):
        from ciel_runtime_support.work_workflow_tools import side_instruction

        worker = work_texts.TEXTS['mod_fork_question_wait']
        for phrase in ('GitHub PR', 'head SHA', 'run ID', '외부 결과를 기다리기 전에', '할당된 리프',
                       '실패·취소', 'read-only'):
            self.assertIn(phrase, worker)
        self.assertIn('side_external_wait_routing', prompts.DEFAULTS)
        side = prompts.DEFAULTS['side_external_wait_routing']
        for phrase in ('head SHA', 'run ID', 'release_waits', 'relay', 'ask_main', 'work_status', '실행 승인'):
            self.assertIn(phrase, side)
        # The gate checker reads each waiting item's latest original source.
        for name in ('gate_idle_instructions', 'gate_idle_event'):
            self.assertIn('최신 원본', prompts.DEFAULTS[name])
        with tempfile.TemporaryDirectory() as raw:
            state = Path(raw)
            combined = side_instruction({}, state, '')
            self.assertNotIn('외부 실행 결과 전달 (필수 규칙)', combined)
            self.assertNotIn('명시 ACK', combined)
            self.assertIn('원문', work_texts.TEXTS['mod_side_default_instruction'])
            self.assertIn('side_source_instructions', prompts.DEFAULTS)
            prompts.set_prompt(state, 'side_external_wait_routing', 'custom ci routing rule',
                               prompts.fingerprint(side))
            self.assertIn('custom ci routing rule', side_instruction({}, state, ''))

    def test_work_instructions_keep_tracking_while_fork_tools_follow_native_policy(self):
        main = work_texts.TEXTS["mod_instructions"]
        for phrase in ("leases[id].workspace.path", "Work는 추가로 거부하지 않습니다", "status=done,evidence=확인한증거", "영구 대기하지 마십시오"):
            with self.subTest(scope="main", phrase=phrase):
                self.assertIn(phrase, main)
        self.assertNotIn("파일 쓰기는 게이트가", main)
        fork = work_texts.TEXTS["mod_fork_rules"]
        # User 2026-12-18: a failed report or a lost MCP goes to main over SendMessage.
        for phrase in ("할당 작업트리를 기본 작업 위치", "Claude의 기본 권한", "work_parallel_report가 실패하거나",
                       'SendMessage(to="main")'):
            with self.subTest(scope="fork", phrase=phrase):
                self.assertIn(phrase, fork)
        self.assertNotIn("Agent(Explore 포함)와 TaskStop은 호출하지", fork)
        self.assertNotIn("파일 쓰기는 할당된 리스 작업트리", fork)

    def test_no_bundled_skill_takes_a_registered_command_name(self):
        # Claude Code 2.1.330 real load (2026-11-23): a skill named work-mode made
        # $.command.register('/work-mode') throw "it is the plugin's
        # /ciel-work:work-mode", which skipped the whole session.start hook.
        register = (HOOKS / "register.js").read_text(encoding="utf-8")
        commands = set(re.findall(r"command\.register\(\{\s*name:\s*'([^']+)'", register))
        self.assertIn("work-mode", commands)
        skills = set()
        for path in (HOOKS.parent / "skills").glob("*/SKILL.md"):
            skills.add(path.parent.name)
            named = re.search(r"^name:\s*(\S+)\s*$", path.read_text(encoding="utf-8"), re.M)
            if named:
                skills.add(named.group(1))
        self.assertTrue(skills)
        self.assertEqual(set(), commands & skills)

    def test_bundled_work_mode_skill_has_the_operating_guardrails(self):
        skill_root = HOOKS.parent / "skills" / "work-operations"
        skill = (skill_root / "SKILL.md").read_text(encoding="utf-8")
        for phrase in (
                "/work-mode help",
                "P0 is a separate capacity-excluded lane",
                "P1`-`P5` use per-priority",
                "Reuse an existing lease/fork",
                "Submitted means pending main review",
                "waiting_input",
                "question_wait detail is exactly",
                "blocking_todos:[<assigned leaf item_id>]",
                "release_hint.lookup",
                "never an answer, approval, or execution authorization",
                "Read `/work-mode help`, `work_status`, and `work_parallel_status`",
                "Do not poll `work_status`, `work_parallel_status`",
                "run the existing read-only diagnostic",
                "put deterministic checks in the host",
                "Before waiting on external results (GitHub PR, CI/CD, deployment)",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skill)
        register = (HOOKS / "register.js").read_text(encoding="utf-8")
        self.assertIn("ciel-work:work-operations", register)
        self.assertIn("submitted waits for main review", register)

    def test_work_skill_explains_sow_practice_without_a_runtime_gate(self):
        skill = (HOOKS.parent / "skills/work-operations/SKILL.md").read_text(encoding="utf-8")
        for phrase in (
                "Always write and attach a SOW when creating a Work board plan",
                "work_sow_template", "work_sow_dir", "work_node_update(id=",
                "Children inherit the nearest ancestor", "not a runtime gate",
                "must not block board creation, execution, dispatch",
                "## Work as a fork", "detail.verification", "## Review as main",
                "## Tool map", "expected_finalization_version",
                'SendMessage(to="main")',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skill)
        guidance = work_texts.TEXTS["sow_guidance"]
        self.assertIn("목표를 만들 때 SOW 문서를 함께 작성", guidance)
        self.assertIn("SOW가 없어도 배정·보고·검수는 막히지 않습니다", guidance)
        self.assertNotIn("SOW 없이 진행하십시오", guidance)

    def test_every_sow_text_main_receives_asks_for_the_template_and_three_sections(self):
        """2026-12-22: Prody (SOW required) never received sow_guidance, which is sent only
        for a goal created without a SOW; its SOWs had no goals, QA steps or risks."""
        for name in ("sow_guidance", "mod_instructions"):
            text = work_texts.TEXTS[name]
            for phrase in ("먼저 읽고", "목표/비목표", "벤치마킹", "QA", "위험과 롤백", "기대 결과"):
                with self.subTest(name=name, phrase=phrase):
                    self.assertIn(phrase, text)
        template = work_texts.TEXTS["sow_template"]
        self.assertIn("목표/비목표, 벤치마킹, QA 실행 단계, 위험과 롤백은 적으십시오", template)
        self.assertIn("구체적 기대 결과", template)
        self.assertNotIn("필요한 장만", template)
        self.assertIn("기대 결과", work_texts.TEXTS["mod_review_checks"])
        # A fork reads its SOW first and works from its own step (2026-12-24).
        self.assertIn("작업을 시작하기 전에 그 문서를 끝까지 읽고", work_texts.TEXTS["mod_fork_rules"])
        self.assertIn("스텝별 작업지시", template)
        skill = (HOOKS.parent / "skills/work-operations/SKILL.md").read_text(encoding="utf-8")
        field = next(s for s in work_tool_schemas() if s["name"] == "work_plan_set")["inputSchema"]["properties"]["sow"]
        for label, text in (("skill", skill.casefold()), ("field", field["description"].casefold())):
            for phrase in ("before writing", "sow.template", "non-goals", "benchmark", "qa", "expected results", "rollback"):
                with self.subTest(text=label, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_the_skill_carries_the_default_sow_format_and_how_to_fill_it(self):
        """User 2026-12-22: the skill is opened anyway, so it gives the SOW format itself."""
        skill = (HOOKS.parent / "skills/work-operations/SKILL.md").read_text(encoding="utf-8")
        lines = [line for line in work_texts.TEXTS["sow_template"].splitlines()
                 if line.strip() and not line.startswith("<!--")]
        block = skill.split("### SOW format", 1)[1].split("```markdown\n", 1)[1].split("\n```", 1)[0]
        self.assertEqual(lines, [line for line in block.splitlines() if line.strip()])
        for phrase in ("How to fill it in", "| QA-1 |", "risks and rollback", "not a layout the runtime checks"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skill)

    def test_sows_of_one_request_are_told_to_share_one_folder(self):
        """2026-12-28: Prody's request 179734 ended up in several top-level SOW folders,
        because the guidance suggested one folder per item. Advice only, never checked."""
        skill = (HOOKS.parent / "skills/work-operations/SKILL.md").read_text(encoding="utf-8")
        for phrase in ("one folder per request", "Look for the folder before creating one",
                       "Leave existing folders where they are", "The runtime does not check where a SOW is saved"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, skill)
        self.assertNotIn("<item ID> <short title>", skill)
        # Every document in the attach examples belongs to one request.
        folders = set(re.findall(r'"SOW/([^/"]+)/', skill))
        self.assertEqual(1, len(folders), folders)
        guidance = work_texts.TEXTS["sow_guidance"]
        for phrase in ("요청 하나당 폴더 하나", "같은 루트 아이템·같은 요청 번호", "이미 쓰는 폴더가 있는지 먼저 확인"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guidance)
        self.assertNotIn("'<id> <설명>' 폴더", guidance)

    def test_a_fork_is_told_to_review_its_own_result_before_it_submits(self):
        """User 2026-12-29: the fork session itself reviews at least {min} times before main
        gets the result, including holes in the QA, existing features, and kept records."""
        fork = work_texts.TEXTS["mod_fork_review"]
        for phrase in ("이 포크 세션이 스스로 자기 결과를 최소 {min}회", "QA 방법의 허점", "고장 나도 통과하는 검사",
                       "함께 쓰는 기존 기능을 실제로 시험", "스크린샷", "명령·출력·종료 코드", "detail.reviews=",
                       "하지 않은 리뷰를 적지 마십시오", "회차마다 조건을 바꾸십시오", "conditions가 앞 회차와 같은 기록은 세지 않습니다",
                       "리워크도 이전 기록을 다시 쓰지 말고", "detail.review_skip_reason", "막히는 것은 아닙니다"):
            with self.subTest(text="fork", phrase=phrase):
                self.assertIn(phrase, fork)
        self.assertNotIn("보고 전", work_texts.TEXTS["mod_fork_rules"])
        skill = (HOOKS.parent / "skills/work-operations/SKILL.md").read_text(encoding="utf-8")
        section = " ".join(skill.split("## Work as a fork", 1)[1].split("\n## ", 1)[0].split())
        for phrase in ("The fork session does these reviews itself", "work_fork_review_min", "holes in the QA itself",
                       "Test the existing features that share what you changed", "a screenshot for a screen, a log",
                       "Change the conditions in every round", "never a dead end", "As a rework fork",
                       "Never write down a review you did not do"):
            with self.subTest(text="skill", phrase=phrase):
                self.assertIn(phrase, section)
        # Main writes the varied conditions and the rework's exact success conditions.
        for phrase in ("### 조건별 테스트", "| 조건 | 바꾸는 것 | 구체적 값 |", "| 회차 | 이번에 쓸 조건 (C-n) |"):
            with self.subTest(text="template", phrase=phrase):
                self.assertIn(phrase, work_texts.TEXTS["sow_template"])
        rework = skill.split("### Ask for rework", 1)[1].split("\n## Tool map", 1)[0]
        for phrase in ("The success condition of each QA, exactly", "## 3. QA 성공 조건", "2회 이상, 회차마다 다른 조건",
                       "`sow_addendum=\"<path>\"`"):
            with self.subTest(text="rework", phrase=phrase):
                self.assertIn(phrase, rework)
        # The review is the fork's own work, not another agent's.
        for text in (fork, work_texts.TEXTS["guard_report_reviews_recovery"]):
            self.assertNotIn("하위 에이전트", text)
        self.assertNotIn("subagent (not a fork)", section)

    def test_every_work_text_is_a_managed_prompt(self):
        with tempfile.TemporaryDirectory() as raw:
            names = {row["name"] for row in prompts.listing(Path(raw))["prompts"]}
        self.assertTrue(set(work_texts.TEXTS) <= names)

    def test_a_stored_mod_text_reaches_the_mod_with_a_new_fingerprint(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            before = prompts.mod_overrides(root)
            # The gate checker's instruction request always travels in its effective
            # form: the mod sends it to main when the checker needs instructions.
            asked = {"gate_idle_instructions": prompts.effective(root, "gate_idle_instructions")}
            self.assertEqual(asked, before["texts"])
            prompts.set_prompt(root, "mod_completion_advice", "별도 검수 기록도 확인하십시오.",
                               prompts.fingerprint(prompts.effective(root, "mod_completion_advice")))
            prompts.set_prompt(root, "gate_idle_event", "게이트 규칙", prompts.fingerprint(prompts.effective(root, "gate_idle_event")))
            after = prompts.mod_overrides(root)
            # Only the mod's own stored texts (plus that request) travel to the mod.
            self.assertEqual({**asked, "mod_completion_advice": "별도 검수 기록도 확인하십시오."}, after["texts"])
            self.assertNotEqual(before["fingerprint"], after["fingerprint"])


if __name__ == "__main__":
    unittest.main()
