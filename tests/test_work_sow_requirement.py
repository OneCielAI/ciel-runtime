"""Opt-in SOW presence at new-item creation, never retroactive execution policy."""
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_mcp_tools as m, work_sow
from ciel_runtime_support.work_application import WorkApplication
from ciel_runtime_support.work_live_settings import settings
from ciel_runtime_support.work_plan_store import WorkPlanStore
from ciel_runtime_support.work_plan_tree import WorkPlanError


class SowRequirementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = {"work_mode": True, "work_sow": {"dir": str(self.root / "SOW")}}
        self.store = WorkPlanStore(self.root / "board.json")

    def call(self, name, **args):
        return m.dispatch_work_tool(1, name, {"session_id": "claude:sow-test", **args},
            load_config=lambda: self.config, state_dir=self.root, store=self.store,
            respond=lambda _id, text, is_error=False: {"text": text, "error": is_error})

    def test_setting_default_reset_and_shared_surfaces(self):
        self.assertEqual("optional", work_sow.value({}, "work_sow_requirement"))
        for val in ("required", "optional", "default"):
            state = settings(self.config, {"key": "work_sow_requirement", "value": val}, lambda _c: None)
            row = next(r for r in state["settings"] if r["key"] == "work_sow_requirement")
            self.assertEqual("optional" if val == "default" else val, row["value"])
            self.assertEqual(["optional", "required"], row["choices"])
        with self.assertRaises(ValueError):
            work_sow.set_value(self.config, "work_sow_requirement", "maybe")

    def test_optional_creation_required_atomic_refusal_and_inherited_acceptance(self):
        response = self.call("work_plan_set", goal="old", children=[{"title": "phase", "children": [{"title": "old step"}, {"title": "second step"}]}])
        self.assertFalse(response["error"], response)
        work_sow.set_value(self.config, "work_sow_requirement", "required")
        before = self.store.read()
        response = self.call("work_plan_set", goal="missing", children=[{"title": "child", "sow": "child.md"}])
        self.assertTrue(response["error"], response)
        self.assertIn("SOW required", response["text"])
        self.assertEqual(before, self.store.read())
        response = self.call("work_plan_set", goal="with reference", sow="not-written.md",
                             children=[{"title": "inherits"}])
        self.assertFalse(response["error"], response)
        goal = next(n for n in self.store.read()["nodes"] if n["title"] == "with reference")
        response = self.call("work_node_add", parent_id=goal["id"], title="also inherits")
        self.assertFalse(response["error"], response)
        before = self.store.read()
        response = self.call("work_node_add", parent_id="n1", title="missing child")
        self.assertTrue(response["error"], response)
        self.assertEqual(before, self.store.read())
        # Enabling it cannot prevent updates or execution of pre-existing items.
        self.assertFalse(self.call("work_node_update", id="n1", sow="")["error"])
        execute = self.call("work_execute", root_id="n1", user_confirmed=True)
        self.assertFalse(execute["error"], execute)

    def test_rest_application_creation_and_replay(self):
        work_sow.set_value(self.config, "work_sow_requirement", "required")
        app = WorkApplication(self.store, config=self.config)
        with self.assertRaisesRegex(WorkPlanError, "SOW required"):
            app.command("plan_set", {"goal": "missing", "expected_version": 0}, "missing")
        self.assertEqual(0, self.store.read()["version"])
        payload = {"goal": "with", "sow": "root.md", "children": [{"title": "inherits"}], "expected_version": 0}
        result = app.command("plan_set", payload, "with")
        self.assertEqual(result, app.command("plan_set", payload, "with"))
        root = result["result"]["root_id"]
        result = app.command("node_add", {"parent_id": root, "title": "child",
                             "expected_version": self.store.read()["version"]}, "child")
        self.assertTrue(result["ok"])
