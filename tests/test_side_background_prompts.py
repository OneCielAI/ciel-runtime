"""Side and blocker-check instructions (Andy 2026-11-23).

A fresh side actor starts with no conversation, yet every instruction told it
that it inherited main's; it judged waits without main's recorded decisions,
answered "미조회" for most gates, and released n2582 on an approval narrower
than the wait. The instructions must hold for both session modes, send the
actor to the item records and main's transcript, ask one verdict per gate, and
keep a partial approval from releasing a wait.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from ciel_runtime_support.side_intake_settings import DEFAULT_SIDE_INSTRUCTION
from ciel_runtime_support.work_workflow_prompts import DEFAULTS

SIDE_JS = Path(__file__).resolve().parents[1] / "ciel_runtime_support/claude_mods/ciel-work/hooks/side-intake.js"
INSTRUCTIONS = {"side": DEFAULT_SIDE_INSTRUCTION, "gate_idle_event": DEFAULTS["gate_idle_event"],
                "gate_idle_instructions": DEFAULTS["gate_idle_instructions"],
                "gate_idle_report": DEFAULTS["gate_idle_report"]}


class SideBackgroundPromptTests(unittest.TestCase):
    def test_default_side_is_connector_neutral_and_only_creates_new_work(self):
        text = DEFAULT_SIDE_INSTRUCTION
        # 166788: the memo phrase is now "ACK 메모" (the host writes the ACK);
        # completed is named only as a state the side never writes.
        for phrase in ('ACK 메모', 'ack_memo', '새 작업 요청', '원문', 'ask_main', 'completed'):
            self.assertIn(phrase, text)
        self.assertNotIn('walkie_call_tool', text)
        self.assertNotIn('순서와 긴급도는 prioritize', text)

    def test_no_instruction_claims_an_inherited_conversation_for_every_mode(self):
        for name, text in INSTRUCTIONS.items():
            with self.subTest(name=name):
                self.assertNotIn("그대로 물려받습니다", text)
                self.assertNotIn("그대로 물려받은 포크", text)
                self.assertNotIn("이미 컨텍스트에 있습니다", text)
                self.assertNotIn("물려받은 대화 기록에서", text)
    def test_gate_checker_prompts_report_to_main_and_keep_board_changes_out(self):
        # The gate checker (user 2026-12-09): main writes the blocker-check
        # instructions, the actor investigates every waiting and blocked item
        # and reports to main, and main compacts when nothing is left. User
        # 2026-12-11: it reads and writes what main can; board changes stay in its report.
        actor = INSTRUCTIONS['gate_idle_event']
        self.assertNotIn('읽기 전용', actor)
        for phrase in ('메인이 볼 수 있는 것', '파일도 메인처럼 쓸 수 있습니다', '모든 대기·차단 항목', '최신 원본',
                       'operation=finish', 'ask_main=true',
                       'Work 보드 변경·승인·대기 해제·포크 시작/중지는 하지 말고'):
            self.assertIn(phrase, actor)
        asked = INSTRUCTIONS['gate_idle_instructions']
        for phrase in ('instruction-page', '충족 기준', '모른다고 기록', 'operation=instructions'):
            self.assertIn(phrase, asked)
        report = INSTRUCTIONS['gate_idle_report']
        for phrase in ('report-page', 'compact_session'):
            self.assertIn(phrase, report)

    def test_idle_compaction_requires_measured_usage_strictly_above_sixty_percent(self):
        for key in ('gate_idle_report', 'gate_idle_recheck'):
            with self.subTest(key=key):
                text = DEFAULTS[key]
                self.assertIn('60%를 초과할 때만', text)
                self.assertIn('60% 이하이거나 확인되지 않으면', text)
                self.assertIn('compact', text)
        self.assertIn('compact를 요청하지 말고', DEFAULTS['gate_idle_report'])
        self.assertIn('compact 없이 대기', DEFAULTS['gate_idle_recheck'])

    def test_a_status_or_spec_question_on_a_running_item_goes_to_its_fork(self):
        # User 2026-11-24: a status question or a spec change about an item a
        # fork is running goes to that fork, which answers or acts on it.
        text = INSTRUCTIONS["side"]
        self.assertNotIn("그 항목에 대한 단순한 상태 질문이나 상황 보고는 전달하지 않습니다", text)
        self.assertIn("담당 포크의 실행이 확인되면", text)
        self.assertIn('relay=true, no_reply=true', text)
        self.assertIn('메인에 메시지 ID와 핵심 요약', text)
        relay = DEFAULTS["side_running_fork_relay"]
        self.assertIn("상태 질문", relay)
        self.assertIn("사양 변경", relay)

    def test_the_side_default_is_still_the_fork_prompt_byte_for_byte(self):
        source = SIDE_JS.read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertIn("T('mod_side_default_instruction')", source)
        from ciel_runtime_support.work_texts import TEXTS
        self.assertEqual(TEXTS['mod_side_default_instruction'], DEFAULT_SIDE_INSTRUCTION)
        self.assertNotIn("${", DEFAULT_SIDE_INSTRUCTION)


class SideWorkloadRecordsTests(unittest.TestCase):
    def test_the_claimed_workload_carries_mains_progress_records(self):
        # Real-engine run 2026-11-23: the linked leaf reached the actor with its
        # refs and note but no progress, where main records its decisions; the
        # router's projection never carried progress.
        from ciel_runtime_support import work_plan_tree as tree
        from ciel_runtime_support.side_workload import project

        doc = tree.empty_document()
        root = tree.add_node(doc, None, "goal")
        leaf = tree.add_node(doc, root, "leaf", refs=["ref-77"])
        tree.update_node(doc, leaf, progress="MAIN DECISION: only 120px is approved", note="scope note")
        node = next(row for row in project(doc)["nodes"] if row["id"] == leaf)
        self.assertEqual(("MAIN DECISION: only 120px is approved", "scope note", ["ref-77"]),
                         (node.get("progress"), node.get("note"), node.get("refs")))


if __name__ == "__main__":
    unittest.main()
