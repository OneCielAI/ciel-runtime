"""A fork's report puts its tokens, by responding model, on its Work item."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_fork_usage as usage
from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.fork_turn_watch import subagents_dir
from ciel_runtime_support.work_fork_api_retry import fork_transcript
from ciel_runtime_support.work_plan_store import WorkPlanStore, session_work_plan_store

from test_work_fork_start_trace import HostFactBoard
from test_work_parallel_mcp import SCOPE, SECRET, _make_env


def reply(message_id, model, input=0, output=0, read=0, write=0):
    return {"type": "assistant", "message": {"id": message_id, "model": model, "usage": {
        "input_tokens": input, "output_tokens": output,
        "cache_read_input_tokens": read, "cache_creation_input_tokens": write}}}


def counts(replies, input=0, output=0, read=0, write=0):
    return {"replies": replies, "input": input, "output": output, "cache_read": read, "cache_write": write}


class ForkTokenTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.scope = {"runtime": "claude", "session_id": SCOPE.partition(":")[2],
                      "claude_config_dir": str(self.tmp / "claude"), "cwd": str(self.tmp / "repo")}
        active = patch("ciel_runtime_support.work_fork_api_retry._active_claude_scope", return_value=self.scope)
        active.start()
        self.addCleanup(active.stop)

    def transcript(self, agent, *rows):
        directory = subagents_dir(self.scope["claude_config_dir"], self.scope["cwd"], self.scope["session_id"])
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"agent-{agent}.jsonl"
        path.write_text("".join((row if isinstance(row, str) else json.dumps(row)) + "\n" for row in rows), "utf-8")
        return path

    def test_mixed_models_are_counted_apart_and_a_repeated_reply_once(self):
        path = self.transcript(
            "a1", {"type": "user", "message": {"content": "x"}},
            reply("1", "model-a", 10, 3, 30), reply("1", "model-a", 10, 5, 30),
            reply("2", "model-b", 4, 6, write=8), reply("3", "model-a", 1, 2),
            reply("4", None, 7, 1), reply("5", "<synthetic>"), {"type": "assistant", "message": {"id": "6", "model": "model-a"}}, "{broken")
        self.assertEqual({"models": {"model-a": counts(2, 11, 7, 30), "model-b": counts(1, 4, 6, write=8),
                                     "unknown": counts(1, 7, 1)}, "uncounted": 2}, usage.count(path))

    def test_the_session_board_keeps_each_fork_and_its_plan_version(self):
        board = session_work_plan_store(self.tmp / "state", SCOPE)
        board.transaction(lambda doc: tree.set_plan(doc, {"title": "Goal", "children": [{"title": "Leaf"}]}))
        version = board.read()["version"]
        leaf = next(n["id"] for n in board.read()["nodes"] if n["parent_id"])
        for lease_id, agent, output in (("first", "a1", 5), ("rework", "a2", 9), ("rework", "a2", 12)):
            self.transcript(agent, reply("1", "model-a", output=output))
            self.assertTrue(usage.record(board, {"id": lease_id, "scope": SCOPE, "item_id": leaf, "host_id": agent}, fork_transcript))
        doc = session_work_plan_store(self.tmp / "state", SCOPE).read()
        tokens = next(n for n in doc["nodes"] if n["id"] == leaf)["fork_tokens"]
        self.assertEqual({"first": 5, "rework": 12}, {k: v["models"]["model-a"]["output"] for k, v in tokens.items()})
        self.assertEqual(version, doc["version"])

    def test_the_sqlite_board_keeps_the_numbers(self):
        board = WorkPlanStore(self.tmp / "work-plan.json")
        board.transaction(lambda doc: tree.set_plan(doc, {"title": "Goal", "children": [{"title": "Leaf"}]}))
        board.migrate_storage(writers_quiesced=True)
        self.assertTrue(board._sqlite_enabled())
        leaf = next(n["id"] for n in board.read()["nodes"] if n["parent_id"])
        self.transcript("a1", reply("1", "model-a", 2, 3))
        self.assertTrue(usage.record(board, {"id": "l", "scope": SCOPE, "item_id": leaf, "host_id": "a1"}, fork_transcript))
        node = next(n for n in WorkPlanStore(board.path).read()["nodes"] if n["id"] == leaf)
        self.assertEqual({"l": {"models": {"model-a": counts(1, 2, 3)}, "uncounted": 0}}, node["fork_tokens"])

    def report(self, agent):
        store, board, config, _ = _make_env(self.tmp)
        config = {**config, "work_fork_review_min": 0}
        with patch.object(m, "ledger", return_value=store):
            def event(host, **args):
                return json.loads(m.run("work_parallel_event", {
                    "expected_version": store.read()["version"], "_host": {"token": SECRET, **host}, **args},
                    HostFactBoard(board), SCOPE, config, None))
            lease = event({"fork": True, "dispatch_name": "work-n3"}, event="reserve", item_id="n3")
            event({"host_id": agent, "agent_name": "work-n3"}, event="bind", lease_id=lease["lease_id"])
            result = json.loads(m.report({
                "lease_id": lease["lease_id"], "worker_token": lease["worker_token"], "event": "completion",
                "plan_version": board["version"], "artifact": "a" * 64, "evidence": "tests pass",
                "detail": {"summary": "done", "verification": "ok", "coverage": [{"item_id": "n3", "verified": True}]}},
                HostFactBoard(board), config))
        return result, lease["lease_id"], next(n for n in board["nodes"] if n["id"] == "n3")

    def test_a_completion_report_writes_the_numbers(self):
        self.transcript("a1", reply("1", "model-a", 2, 3), reply("2", "model-b", 4, 5))
        result, lease_id, node = self.report("a1")
        self.assertEqual("submitted", result["state"])
        self.assertEqual({"model-a": counts(1, 2, 3), "model-b": counts(1, 4, 5)}, node["fork_tokens"][lease_id]["models"])

    def test_a_report_without_a_transcript_is_taken_all_the_same(self):
        result, _, node = self.report("missing")
        self.assertEqual("submitted", result["state"])
        self.assertNotIn("fork_tokens", node)


if __name__ == "__main__":
    unittest.main()
