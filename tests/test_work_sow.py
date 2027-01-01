"""Statement of Work (SOW) for Work items: a reference, never a rule.

The user (2026-12-19): "우리툴에서는 sow의 형식을 강제하는게아니고.. 제안만해주는거지.
참조 템플릿처럼" and "에이전트들에겐 설정되어있는 템플릿파일의 경로를 주면서 참고해서
사용하라고만 하면 돼". Work board advice never enforces ("규칙의 강제가 아니라 올바른
방법에 대한 조언").
"""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from ciel_runtime_support import work_mcp_tools as m
from ciel_runtime_support import work_sow as sow
from ciel_runtime_support.work_live_settings import settings
from ciel_runtime_support.work_parallel_projection import _item_details
from ciel_runtime_support.work_plan_store import WorkPlanStore
from ciel_runtime_support.work_plan_tree import WorkPlanError
from ciel_runtime_support.work_texts import TEXTS

ROOT = Path(__file__).resolve().parents[1]


class WorkSowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="work-sow-test-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.store = WorkPlanStore(self.directory / "work-plan.json")
        self.config = {"work_sow": {"dir": str(self.directory / "sows")}}
        self.template = self.directory / "sows" / "sow-template.md"

    def call(self, name, **args):
        def respond(request_id, text, is_error=False):
            return {"id": request_id, "text": text, "error": is_error}
        args.setdefault("session_id", "claude:test-session")
        return m.dispatch_work_tool(7, name, args, load_config=lambda: self.config,
                                    state_dir=self.directory, respond=respond, store=self.store)

    def plan(self, **extra):
        response = self.call("work_plan_set", goal="3. INV lot history", children=[
            {"title": "phase", "children": [{"title": "one"}, {"title": "two"}]}], **extra)
        self.assertFalse(response["error"], response)
        return response

    def node(self, node_id):
        return next(n for n in self.store.read()["nodes"] if n["id"] == node_id)

    def test_a_new_goal_names_the_template_and_folder_and_nothing_is_required(self):
        response = self.plan()
        self.assertIn(str(self.template), response["text"])
        self.assertIn(str(self.directory / "sows"), response["text"])
        self.assertIn("참고용", response["text"])
        # No SOW is expected, marked or reminded: the item simply has none.
        self.assertNotIn("sow", self.node("n1"))
        execute = self.call("work_execute", expected_version=self.store.read()["version"])
        self.assertFalse(execute["error"], execute)
        self.assertEqual("executing", self.store.read()["phase"])
        # Advice about title-only steps, never a hold.
        self.assertIn("차단 아님", execute["text"])

    def test_main_is_told_which_steps_would_reach_a_fork_with_only_a_title(self):
        # User 2026-12-24: a fork must know exactly what to do. Eric's board had
        # 29 of 49 open steps with an empty note and no SOW.
        response = self.plan()
        self.assertIn("2개 스텝", response["text"])
        self.assertIn("n3, n4", response["text"])
        self.call("work_node_update", id="n3", note="edit a.py, run pytest -k a, expect exit 0",
                  expected_version=self.store.read()["version"])
        execute = self.call("work_execute", expected_version=self.store.read()["version"])
        self.assertIn("1개 스텝", execute["text"])
        self.assertNotIn("n3, n4", execute["text"])
        added = self.call("work_node_add", parent_id="n2", title="three", note="do x", within_scope=True,
                          expected_version=self.store.read()["version"])
        self.assertNotIn("제목만", added["text"])

    def test_a_written_but_unattached_sow_is_pointed_out_until_it_is_linked(self):
        self.plan()
        folder = self.directory / "sows"
        folder.mkdir(parents=True, exist_ok=True)
        written = folder / "n2 access.md"
        written.write_bytes("---\r\ntype: sow\r\nitem_id: old-board n2\r\n---\r\nsteps\r\n".encode())
        (folder / "other.md").write_text("---\ntype: sow\nitem_id: n99\n---\n", encoding="utf-8")
        (folder / "notes.md").write_text("item_id: n2\n", encoding="utf-8")
        execute = self.call("work_execute", expected_version=self.store.read()["version"])
        self.assertIn("n2 <- " + str(written), execute["text"])
        self.assertNotIn("other.md", execute["text"])
        self.assertNotIn("notes.md", execute["text"])
        self.assertNotIn("sow", self.node("n2"))  # advice only, nothing is attached
        # The fork of a step under it still gets the document.
        from ciel_runtime_support.work_parallel_mcp import _dispatched
        reserved = _dispatched(self.config, self.store, {"item_id": "n3", "priority": "P3", "lease_id": "x"})
        self.assertEqual([str(written)], reserved["sow_candidates"])
        self.assertEqual({"path": str(written.resolve()), "text": "---\ntype: sow\nitem_id: old-board n2\n---\nsteps\n",
                          "attached": False}, reserved["sow_document"])
        self.call("work_node_update", id="n2", sow=str(written), expected_version=self.store.read()["version"])
        added = self.call("work_node_add", parent_id="n2", title="three", within_scope=True,
                          expected_version=self.store.read()["version"])
        self.assertNotIn("연결 안 된 SOW", added["text"])
        self.assertNotIn("제목만", added["text"])
        linked = _dispatched(self.config, self.store, {"item_id": "n3", "priority": "P3", "lease_id": "x"})
        self.assertNotIn("sow_candidates", linked)
        self.assertTrue(linked["sow_document"]["attached"])

    def test_only_workspace_or_sow_folder_text_files_are_put_in_a_prompt(self):
        folder = self.directory / "sows"
        folder.mkdir(parents=True, exist_ok=True)
        root = self.directory / "workspace"
        root.mkdir()
        outside = self.directory / "secret.md"
        outside.write_text("token", encoding="utf-8")
        key = folder / "id_rsa"
        key.write_text("private", encoding="utf-8")
        for path in (outside, key, folder / "missing.md"):
            self.assertIsNone(sow.fork_document(self.config, str(path), root))
        long = folder / "long.md"
        # The whole document reaches the fork, whatever its size (user 2027-01-01).
        body = "a" * 120000 + "\n## last stage\n"
        long.write_text(body, encoding="utf-8")
        self.assertEqual(body, sow.fork_document(self.config, str(long), root)["text"])

    def test_the_default_template_is_written_once_and_a_configured_one_never(self):
        self.plan()
        text = self.template.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\ntype: sow\n"), text[:40])
        for heading in ("## 1. 오버뷰", "## 4. 벤치마킹", "## 5. 구현 구체화", "## 6. 목업", "## 7. QA 검증 방법", "참고용"):
            self.assertIn(heading, text)
        self.template.write_text("my own template\n", encoding="utf-8")
        self.call("work_node_add", title="another goal", expected_version=self.store.read()["version"])
        self.assertEqual("my own template\n", self.template.read_text(encoding="utf-8"))
        mine = self.directory / "elsewhere" / "mine.md"
        self.config["work_sow"]["template"] = str(mine)
        response = self.call("work_node_add", title="third goal", expected_version=self.store.read()["version"])
        self.assertIn(str(mine), response["text"])
        self.assertFalse(mine.exists())

    def test_an_unchanged_earlier_default_gets_the_current_template(self):
        # User 2026-12-24: every version upgrade must bring its template to a
        # workspace whose file nobody edited; an edited one stays.
        import hashlib
        from ciel_runtime_support.work_texts import TEXTS
        earlier = "---\ntype: sow\n---\nearlier default\n"
        digest = hashlib.sha256(earlier.encode()).hexdigest()
        self.template.parent.mkdir(parents=True, exist_ok=True)
        # A default written before the mark existed, with CRLF line ends.
        self.template.write_bytes(earlier.replace("\n", "\r\n").encode())
        with patch.object(sow, "_PREVIOUS_DEFAULTS", sow._PREVIOUS_DEFAULTS | {digest}):
            self.assertTrue(sow.upgrade_template(self.config, self.directory))
        current = self.template.read_text(encoding="utf-8")
        self.assertTrue(current.startswith(TEXTS["sow_template"]))
        self.assertFalse(sow.upgrade_template(self.config, self.directory))

    def test_every_later_version_replaces_the_default_it_wrote_and_keeps_an_edit(self):
        # No list to maintain: the written file says what it was.
        sow.ensure_template(self.config, self.directory)
        written = self.template.read_bytes().replace(b"\r\n", b"\n")
        for release in ("release two\n", "release three\n"):
            with patch.dict("ciel_runtime_support.work_workflow_prompts.DEFAULTS", {"sow_template": release}):
                self.assertTrue(sow.upgrade_template(self.config, self.directory))
            self.assertTrue(self.template.read_text(encoding="utf-8").startswith(release))
        # Saved with CRLF line ends it is still the unedited current default.
        self.template.write_bytes(written.replace(b"\n", b"\r\n"))
        self.assertFalse(sow.upgrade_template(self.config, self.directory))
        with patch.dict("ciel_runtime_support.work_workflow_prompts.DEFAULTS", {"sow_template": "release four\n"}):
            self.assertTrue(sow.upgrade_template(self.config, self.directory))
        for edited in (written.replace(b"##", b"###", 1), written + b"my note\n", b"my own template\n"):
            self.template.write_bytes(edited)
            self.assertFalse(sow.upgrade_template(self.config, self.directory))
            sow.ensure_template(self.config, self.directory)
            self.assertEqual(edited, self.template.read_bytes())

    def test_router_start_creates_no_template_and_leaves_a_configured_one(self):
        self.assertFalse(sow.upgrade_template(self.config, self.directory))
        self.assertFalse(self.template.exists())
        # An unreadable prompt store never stops router start.
        sow.ensure_template(self.config, self.directory)
        with patch("ciel_runtime_support.work_workflow_prompts.effective", side_effect=ValueError("bad store")):
            self.assertFalse(sow.upgrade_template(self.config, self.directory))
        self.template.unlink()
        mine = self.directory / "mine.md"
        mine.write_text("mine\n", encoding="utf-8")
        self.config["work_sow"]["template"] = str(mine)
        self.assertFalse(sow.upgrade_template(self.config, self.directory))
        self.assertEqual("mine\n", mine.read_text(encoding="utf-8"))

    def test_a_sow_reference_is_an_optional_field_at_creation_and_steps_inherit_it(self):
        response = self.plan(sow="C:/work/SOW/n1 x/sow.md")
        self.assertNotIn(str(self.template), response["text"])
        self.assertEqual({"path": "C:/work/SOW/n1 x/sow.md"}, self.node("n1")["sow"])
        details = _item_details(self.store.read())
        self.assertEqual({"path": "C:/work/SOW/n1 x/sow.md", "item_id": "n1"}, details["n4"]["item_sow"])
        added = self.call("work_node_add", parent_id="n2", title="three", sow="its own note",
                          within_scope=True, expected_version=self.store.read()["version"])
        self.assertFalse(added["error"], added)
        child = next(n for n in self.store.read()["nodes"] if n["title"] == "three")
        self.assertEqual({"path": "its own note"}, child["sow"])

    def test_nested_creation_preserves_sow_on_mcp_and_rest(self):
        from ciel_runtime_support.work_application import WorkApplication
        for surface in ("mcp", "rest"):
            with self.subTest(surface=surface):
                store = WorkPlanStore(self.directory / (surface + "-board.json"))
                def invoke(command, **args):
                    if surface == "rest":
                        return WorkApplication(store).command(command, args, "op-" + command)
                    response = m.dispatch_work_tool(
                        7, "work_" + command, {"session_id": "claude:test-session", **args},
                        load_config=lambda: self.config, state_dir=self.directory, store=store,
                        respond=lambda _id, text, is_error=False: {"text": text, "error": is_error})
                    self.assertFalse(response["error"], response)
                    return response
                invoke("plan_set", goal="created with SOW", sow="root.md", children=[
                    {"title": "phase", "sow": "phase.md", "children": [
                        {"title": "own", "sow": "leaf.md"}, {"title": "inherited"}]}], expected_version=0)
                nodes = {n["title"]: n for n in store.read()["nodes"]}
                self.assertEqual({"path": "phase.md"}, nodes["phase"].get("sow"))
                self.assertEqual({"path": "leaf.md"}, nodes["own"].get("sow"))
                details = _item_details(store.read())
                self.assertEqual("phase.md", details[nodes["inherited"]["id"]]["item_sow"]["path"])
                invoke("node_add", parent_id=nodes["phase"]["id"], title="added", sow="added.md",
                       children=[{"title": "added leaf", "sow": "added-leaf.md"}],
                       expected_version=store.read()["version"])
                nodes = {n["title"]: n for n in store.read()["nodes"]}
                self.assertEqual({"path": "added.md"}, nodes["added"].get("sow"))
                self.assertEqual({"path": "added-leaf.md"}, nodes["added leaf"].get("sow"))
                invoke("node_update", id=nodes["added leaf"]["id"], sow="updated.md",
                       expected_version=store.read()["version"])
                updated = next(n for n in store.read()["nodes"] if n["id"] == nodes["added leaf"]["id"])
                self.assertEqual({"path": "updated.md"}, updated["sow"])

    def test_creation_schemas_advertise_sow_on_children_and_update(self):
        schemas = {s["name"]: s for s in m.work_tool_schemas()}
        for name in ("work_plan_set", "work_node_add", "work_node_update"):
            self.assertIn("sow", schemas[name]["inputSchema"]["properties"])
        for name in ("work_plan_set", "work_node_add"):
            child = schemas[name]["inputSchema"]["properties"]["children"]["items"]
            self.assertIn("sow", child["properties"])

    def test_node_update_sets_and_clears_it_later_without_a_phase_change(self):
        self.plan()
        self.call("work_execute", expected_version=self.store.read()["version"])
        update = self.call("work_node_update", id="n1", sow="SOW/n1 lot/sow.md",
                           expected_version=self.store.read()["version"])
        self.assertFalse(update["error"], update)
        self.assertEqual({"path": "SOW/n1 lot/sow.md"}, self.node("n1")["sow"])
        self.assertEqual("executing", self.store.read()["phase"])
        version = self.store.read()["version"]
        again = self.call("work_node_update", id="n1", sow="SOW/n1 lot/sow.md", expected_version=version)
        self.assertIn("NO CHANGE", again["text"])
        cleared = self.call("work_node_update", id="n1", sow="", expected_version=version)
        self.assertFalse(cleared["error"], cleared)
        self.assertNotIn("sow", self.node("n1"))

    def test_any_value_is_accepted_and_bounded_never_refused(self):
        self.assertEqual({"path": "x" * sow.MAX_SOW}, sow.normalize("x" * 5000))
        self.assertIsNone(sow.normalize(None))
        self.assertIsNone(sow.normalize(42))
        self.assertEqual({"path": "a b"}, sow.normalize("  a\x00 b  "))
        # A board written by the 2026-12-18 build keeps its path; waiver/expected go.
        self.assertEqual({"path": "p.md"}, sow.normalize({"path": "p.md", "expected": True}))
        self.assertIsNone(sow.normalize({"waiver": "typo", "expected": True}))
        response = self.plan(sow="line one\nline two")
        self.assertFalse(response["error"], response)

    def test_missing_sow_and_missing_template_do_not_block_execution(self):
        missing = self.directory / "missing" / "reference.md"
        self.config["work_sow"]["template"] = str(missing)
        self.plan(sow=str(self.directory / "not-written-sow.md"))
        execute = self.call("work_execute", expected_version=self.store.read()["version"])
        self.assertFalse(execute["error"], execute)
        self.assertEqual("executing", self.store.read()["phase"])
        self.assertFalse(missing.exists())
        self.assertEqual("", self.node("n1").get("waiting_on", ""))
        updated = self.call("work_node_update", id="n3", status="done", evidence="verified command output",
                            expected_version=self.store.read()["version"])
        self.assertFalse(updated["error"], updated)
        self.assertEqual("done", self.node("n3")["status"])

    def test_status_names_the_template_and_folder(self):
        self.plan()
        state = json.loads(self.call("work_status", format="json")["text"])
        self.assertEqual({"template": str(self.template), "dir": str(self.directory / "sows"), "minutes": "10"}, state["sow"])

    def test_zero_minutes_is_unlimited_and_reset_restores_default(self):
        def apply(value):
            view = settings(self.config, {"key": sow.MINUTES_KEY, "value": value}, lambda _: None)
            return next(r["value"] for r in view["settings"] if r["key"] == sow.MINUTES_KEY)

        self.assertEqual(0, apply("0"))
        self.assertEqual(0, self.config["work_sow"]["minutes"])
        for invalid in ("-1", "1441", "abc", "0.5"):
            with self.subTest(invalid=invalid), self.assertRaises(WorkPlanError):
                apply(invalid)
        self.assertEqual(0, sow.minutes(self.config))
        advice = self.plan()["text"]
        self.assertIn("설정된 시간 제한이 없습니다", advice)
        self.assertIn("사용자가 시간을 말하면 그 시간을 따릅니다", advice)
        self.assertNotIn("0분", advice)
        self.assertNotIn("{time}", advice)
        state = json.loads(self.call("work_status", format="json")["text"])
        self.assertEqual("0", state["sow"]["minutes"])
        self.assertEqual(15, apply("15"))
        self.assertIn("기본 15분 안에 마칩니다", sow.guidance(self.config, self.directory))
        self.assertEqual(10, apply("default"))
        self.assertIn("기본 10분 안에 마칩니다", sow.guidance(self.config, self.directory))

    def test_no_sow_tool_and_no_rule_texts(self):
        names = {schema["name"] for schema in m.work_tool_schemas()}
        self.assertNotIn("work_sow", names)
        self.assertNotIn("work_sow", m.WORK_TOOL_NAMES)
        update = next(s for s in m.work_tool_schemas() if s["name"] == "work_node_update")
        self.assertIn("sow", update["inputSchema"]["properties"])
        for name in ("sow_reminder", "sow_tool_description", "sow_created_next"):
            self.assertNotIn(name, TEXTS)
        for name in ("mod_fork_rules", "mod_review_checks", "mod_instructions"):
            for rule in ("모두 수행", "qa_results", "qa-report.md", "work_sow", "waive"):
                self.assertNotIn(rule, TEXTS[name], name)
        register = (ROOT / "ciel_runtime_support" / "claude_mods" / "ciel-work" / "hooks"
                    / "register.js").read_text(encoding="utf-8")
        self.assertIn("sow:r.item_sow", register)
        self.assertIn("sow_template:cached.sow.template", register)
        self.assertNotIn("'work_sow'", register)

    def test_settings_reach_every_surface_through_the_shared_path(self):
        config = {}
        saved = []
        folder = str(self.directory / "sows")
        state = settings(config, {"key": "work_sow_dir", "value": folder}, saved.append)
        row = next(r for r in state["settings"] if r["key"] == "work_sow_dir")
        self.assertEqual((folder, folder), (row["value"], row["effective_value"]))
        template = next(r for r in state["settings"] if r["key"] == "work_sow_template")
        self.assertEqual(("", str(Path(folder) / "sow-template.md")), (template["value"], template["effective_value"]))
        mine = str(self.directory / "t.md")
        state = settings(config, {"key": "work_sow_template", "value": mine}, saved.append)
        self.assertEqual(mine, next(r for r in state["settings"] if r["key"] == "work_sow_template")["value"])
        state = settings(config, {"key": "work_sow_template", "value": "default"}, saved.append)
        self.assertEqual("", next(r for r in state["settings"] if r["key"] == "work_sow_template")["value"])
        with self.assertRaises(WorkPlanError):
            settings(config, {"key": "work_sow_reminder", "value": "off"}, saved.append)
        self.assertEqual(Path("/ws") / "SOW", sow.sow_dir({}, "/ws"))

    def test_sow_template_instructions_and_skill_specify_concrete_implementation_and_mockup_level(self):
        template = TEXTS["sow_template"]
        for phrase in (
            "SOW와 목업은 완성품이 아닙니다",
            "구현 포크가 추측하지 않도록",
            "바로 구현을 시작할 수 있는 수준의 완성도 높은 정적 시안",
            "좋은 퀄리티의 정적 시안(이미지·SVG·HTML 시안",
            "완성품 작성 금지",
            "프로덕션 코드나 JavaScript 동작 로직",
            "네가티브(피해야 할) 검수사항",
            "네가티브 기준 (나오면 즉시 실패)",
            "work_fork_review_min",
        ):
            self.assertIn(phrase, template)
        main = TEXTS["mod_instructions"]
        for phrase in (
            "SOW와 목업은 완성품이 아닙니다",
            "더 가벼운 모델일 수 있음",
            "바로 구현을 시작할 수 있도록 이미지·SVG·HTML 등 좋은 퀄리티의 정적 시안",
            "실제 프로덕션 코드·JS 동작 로직·완성본을 목업에 대신 구현하지 마십시오",
            "네가티브·피해야 할 검수사항",
            "work_fork_review_min",
        ):
            self.assertIn(phrase, main)
        skill = (ROOT / "ciel_runtime_support" / "claude_mods" / "ciel-work" / "skills"
                 / "work-operations" / "SKILL.md").read_text(encoding="utf-8")
        for phrase in (
            "Make mockups high-quality and fork-ready, but never finished code.",
            "High-quality static mockups (not finished code)",
            "negative / must-avoid",
            "네가티브(피해야 할) 검수사항",
            "work_fork_review_min",
        ):
            self.assertIn(phrase, skill)

    def test_rest_commands_carry_a_sow_like_mcp(self):
        from ciel_runtime_support.work_application import WorkApplication
        app = WorkApplication(self.store)
        app.command("plan_set", {"goal": "g", "sow": "SOW/n1 g/sow.md", "expected_version": 0}, "op-plan")
        root = next(n for n in self.store.read()["nodes"] if n["parent_id"] is None)
        self.assertEqual({"path": "SOW/n1 g/sow.md"}, root["sow"])
        app.command("node_add", {"parent_id": root["id"], "title": "plain",
                                 "expected_version": self.store.read()["version"]}, "op-add")
        child = next(n for n in self.store.read()["nodes"] if n["title"] == "plain")
        self.assertNotIn("sow", child)
        app.command("node_update", {"id": child["id"], "sow": "notes/plain.md",
                                    "expected_version": self.store.read()["version"]}, "op-update")
        self.assertEqual({"path": "notes/plain.md"}, self.node(child["id"])["sow"])


if __name__ == "__main__":
    unittest.main()
