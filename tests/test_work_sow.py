"""Statement of Work (SOW) for Work items (user 2026-12-18): guidance only.

"sow가 지금은 강제사항이나 논리게이트가 되어서는 안돼 … 차단게이트가되어서는 안댐":
a missing SOW reminds main and never holds dispatch, reports or reviews.
"""
import json
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_mcp_tools as m
from ciel_runtime_support import work_sow as sow
from ciel_runtime_support.work_live_settings import settings
from ciel_runtime_support.work_parallel_projection import _item_details
from ciel_runtime_support.work_plan_store import WorkPlanStore


class WorkSowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="work-sow-test-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.workspace = self.directory / "repo"
        self.workspace.mkdir()
        self.store = WorkPlanStore(self.directory / "work-plan.json")
        self.config = {"work_sow": {"dir": str(self.directory / "sows")}}

    def call(self, name, **args):
        def respond(request_id, text, is_error=False):
            return {"id": request_id, "text": text, "error": is_error}
        args.setdefault("session_id", "claude:test-session")
        return m.dispatch_work_tool(7, name, args, load_config=lambda: self.config,
                                    state_dir=self.directory, respond=respond, store=self.store)

    def plan(self, **extra):
        response = self.call("work_plan_set", goal="3. INV lot history: compare/fix", children=[
            {"title": "phase", "children": [{"title": "one"}, {"title": "two"}]}], **extra)
        self.assertFalse(response["error"], response)
        return response

    def test_a_new_goal_is_reminded_and_still_executes(self):
        response = self.plan()
        self.assertIn("SOW 알림(배정은 막지 않음)", response["text"])
        self.assertIn("n3", response["text"])
        doc = self.store.read()
        self.assertEqual({"expected": True}, next(n for n in doc["nodes"] if n["id"] == "n1")["sow"])
        execute = self.call("work_execute", expected_version=doc["version"])
        self.assertFalse(execute["error"], execute)
        self.assertEqual("executing", self.store.read()["phase"])
        self.assertIn("SOW 알림", execute["text"])

    def test_create_writes_the_template_folder_and_attaches_it(self):
        self.plan()
        result = json.loads(self.call("work_sow", action="create", item_id="n1",
                                      expected_version=self.store.read()["version"])["text"])
        self.assertEqual("attached", result["state"])
        path = Path(result["path"])
        self.assertEqual(self.directory / "sows" / "n1 3. INV lot history  compare fix".replace("  ", " "),
                         path.parent)
        text = path.read_text(encoding="utf-8")
        for heading in ("type: sow", "item_id: n1", "## 1. 오버뷰", "## 2. 목표 / 비목표", "## 3. 범위와 제약",
                        "## 4. 구현 구체화", "## 5. QA 검증 방법", "## 6. 인수 기준", "## 7. 위험과 롤백",
                        "## 8. 산출물", "## 9. 변경 이력", "S-1: phase (Work n2)"):
            self.assertIn(heading, text)
        self.assertTrue((path.parent / "log.md").is_file())
        self.assertIn("n1 3. INV lot history", (self.directory / "sows" / "index.md").read_text(encoding="utf-8"))
        # Steps inherit the goal's SOW; the reminder is gone.
        doc = self.store.read()
        self.assertEqual("attached", sow.effective(doc, "n3")["state"])
        self.assertEqual([], sow.missing(doc, "n1"))
        # A second create finds the same file and never overwrites it.
        path.write_text(text + "\nfilled by main\n", encoding="utf-8")
        again = json.loads(self.call("work_sow", action="create", item_id="n1",
                                     expected_version=self.store.read()["version"])["text"])
        self.assertFalse(again["created"])
        self.assertIn("filled by main", path.read_text(encoding="utf-8"))

    def test_waive_attach_clear_and_status(self):
        self.plan()
        waived = json.loads(self.call("work_sow", action="waive", item_id="n4", reason="one-line config fix",
                                      expected_version=self.store.read()["version"])["text"])
        self.assertEqual(("waived", "one-line config fix"), (waived["state"], waived["waiver"]))
        status = json.loads(self.call("work_sow", action="status", root_id="n1")["text"])
        self.assertEqual(["n3"], [row["item_id"] for row in status["missing"]])
        one = json.loads(self.call("work_sow", action="status", item_id="n4")["text"])["item"]
        self.assertEqual(("waived", "n4"), (one["state"], one["item_id"]))
        attached = json.loads(self.call("work_sow", action="attach", item_id="n1", path="C:/docs/sow.md",
                                        expected_version=self.store.read()["version"])["text"])
        self.assertEqual("attached", attached["state"])
        cleared = json.loads(self.call("work_sow", action="clear", item_id="n1",
                                       expected_version=self.store.read()["version"])["text"])
        self.assertEqual("missing", cleared["state"])
        refused = self.call("work_sow", action="waive", item_id="n3", expected_version=self.store.read()["version"])
        self.assertTrue(refused["error"])
        self.assertIn("reason", refused["text"])

    def test_items_from_before_sow_and_a_turned_off_reminder_get_no_reminder(self):
        legacy = {"id": "n1", "parent_id": None, "title": "old", "status": "pending", "note": "", "phase": "planning"}
        self.assertEqual("none", sow.effective({"nodes": [legacy]}, "n1")["state"])
        self.config["work_sow"]["reminder"] = False
        response = self.plan()
        self.assertNotIn("SOW 알림", response["text"])
        self.assertNotIn("sow", next(n for n in self.store.read()["nodes"] if n["id"] == "n1"))

    def test_plan_set_takes_a_sow_or_a_waiver_directly(self):
        self.plan(sow="C:/work/SOW/n1 x/sow.md")
        self.assertEqual("attached", sow.effective(self.store.read(), "n3")["state"])
        response = self.call("work_node_add", parent_id="n2", title="tiny", sow_waiver="typo fix",
                             within_scope=True, expected_version=self.store.read()["version"])
        self.assertFalse(response["error"], response)
        self.assertNotIn("SOW 알림", response["text"])

    def test_the_fork_assignment_carries_the_sow(self):
        self.plan(sow="C:/work/SOW/n1 x/sow.md")
        details = _item_details(self.store.read())
        self.assertEqual({"path": "C:/work/SOW/n1 x/sow.md", "item_id": "n1"}, details["n4"]["item_sow"])
        register = (Path(__file__).resolve().parents[1] / "ciel_runtime_support" / "claude_mods" / "ciel-work"
                    / "hooks" / "register.js").read_text(encoding="utf-8")
        self.assertIn("sow:r.item_sow", register)

    def test_qa_report_and_review_are_written_next_to_the_sow_and_never_fail(self):
        self.plan()
        created = json.loads(self.call("work_sow", action="create", item_id="n1",
                                       expected_version=self.store.read()["version"])["text"])
        folder = Path(created["path"]).parent
        evidence = self.workspace / "out" / "qa-1.log"
        evidence.parent.mkdir()
        evidence.write_text("5 rows = 5 rows", encoding="utf-8")
        lease = {"id": "a" * 32, "item_id": "n3", "workspace": {"path": str(self.workspace)}}
        args = {"evidence": "done", "detail": {"summary": "rows match", "qa_results": [
            {"id": "QA-1", "status": "pass", "command": "curl /lot-history", "actual": "5 = 5",
             "evidence_files": ["out/qa-1.log"]},
            {"id": "QA-2", "status": "not_run", "actual": "no browser", "evidence_files": ["missing.png"]}]}}
        written = sow.write_qa_report(self.store.read(), lease, args)
        report = Path(written).read_text(encoding="utf-8")
        self.assertIn("type: sow-qa-report", report)
        self.assertIn("| QA-1 | pass | curl /lot-history | 5 = 5 | out/qa-1.log |", report)
        self.assertIn("missing.png: not found", report)
        self.assertEqual("5 rows = 5 rows", (folder / "evidence" / "aaaaaaaa" / "qa-1.log").read_text(encoding="utf-8"))
        review = sow.write_review(self.store.read(), "n3", "a" * 32, {
            "evidence": "main read the log", "qa_verdicts": [{"id": "QA-1", "verdict": "pass", "note": "ok"}],
            "rework": {"failed_qa": ["QA-2"], "fix": "take the screenshot"}}, {"decision": "rework"})
        text = Path(review).read_text(encoding="utf-8")
        self.assertIn("type: sow-review", text)
        self.assertIn("rework", text)
        self.assertIn("| QA-1 | pass | ok |", text)
        self.assertIn("failed_qa", text)
        # No SOW: nothing is written and nothing fails.
        self.assertIsNone(sow.write_qa_report({"nodes": []}, {"id": "b", "item_id": "n9"}, {}))

    def test_settings_reach_every_surface_through_the_shared_path(self):
        config = {}
        saved = []
        absolute = str(self.directory / "sows")
        state = settings(config, {"key": "work_sow_dir", "value": absolute}, saved.append)
        row = next(r for r in state["settings"] if r["key"] == "work_sow_dir")
        self.assertEqual((absolute, absolute), (row["value"], row["effective_value"]))
        state = settings(config, {"key": "work_sow_reminder", "value": "off"}, saved.append)
        self.assertIs(False, next(r for r in state["settings"] if r["key"] == "work_sow_reminder")["value"])
        state = settings(config, {"key": "work_sow_dir", "value": ""}, saved.append)
        self.assertEqual("", next(r for r in state["settings"] if r["key"] == "work_sow_dir")["value"])
        self.assertEqual(Path("/ws") / "SOW", sow.sow_dir({}, "/ws"))

    def test_rest_commands_mark_and_carry_a_sow_like_mcp(self):
        from ciel_runtime_support.work_application import WorkApplication
        app = WorkApplication(self.store, config=self.config)
        app.command("plan_set", {"goal": "g", "sow": "SOW/n1 g/sow.md", "expected_version": 0}, "op-plan")
        root = next(n for n in self.store.read()["nodes"] if n["parent_id"] is None)
        self.assertEqual({"expected": True, "path": "SOW/n1 g/sow.md"}, root["sow"])
        app.command("node_add", {"parent_id": root["id"], "title": "typo", "sow_waiver": "one-line fix",
                                 "expected_version": self.store.read()["version"]}, "op-add")
        child = next(n for n in self.store.read()["nodes"] if n["title"] == "typo")
        self.assertEqual({"expected": True, "waiver": "one-line fix"}, child["sow"])
        off = WorkApplication(self.store, config={"work_sow": {"reminder": False}})
        off.command("node_add", {"parent_id": root["id"], "title": "plain",
                                 "expected_version": self.store.read()["version"]}, "op-off")
        self.assertNotIn("sow", next(n for n in self.store.read()["nodes"] if n["title"] == "plain"))

    def test_folder_names_are_windows_safe(self):
        self.assertEqual("n7 a b c d", sow.folder_name("n7", 'a<b>:c/d'))
        self.assertEqual(60, len(sow.folder_name("n1", "x" * 200)) - 3)


if __name__ == "__main__":
    unittest.main()
