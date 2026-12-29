"""What actually happened to each effective-P0 goal (user requirement 2026-11-18).

Celly: "Side P0 queued <item> · fork starting" appeared for 9 of 10 goals before any
fork existed. The router now knows, per goal, the forks running or why there are none,
and each outcome of one activation is claimed for main once.
"""
import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_parallel import MAX_LEASES, WorkParallelError, WorkParallelStore
from ciel_runtime_support.work_parallel_p0 import p0_store

SECRET = "p" * 40
SCOPE = "claude:p0-outcomes"
FOREIGN = {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "GIT_CONFIG_NOSYSTEM": "1"}


class Board:
    def __init__(self):
        self.doc = tree.empty_document()

    def read(self):
        return self.doc


class P0OutcomeBase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.store = WorkParallelStore(self.tmp / "work-parallel.json")
        self.board = Board()
        self.config = {"work_parallel_host": {"token": SECRET, "capability_ready": True}}
        self.clock = 1

    def goal(self, title, leaves, *, p0=True, priority="P1", executing=False):
        doc = self.board.doc
        root = tree.add_node(doc, None, title, priority=priority, now=self.tick())
        ids = {name: tree.add_node(doc, root, name, now=self.tick()) for name in leaves}
        if executing:
            tree.set_phase(doc, tree.PHASE_EXECUTING, root)
        if p0:
            side = p0_store(self.store)
            created = next(node for node in doc["nodes"] if node["id"] == root)["created_at"]
            side.activate_root(SCOPE, root, created, set_by="user", expected_version=side.read()["version"], now=5.0)
        return root, ids

    def tick(self):
        self.clock += 1
        return self.clock

    def call(self, event, host=None, **args):
        args.setdefault("expected_version", self.store.read()["version"])
        args["event"] = event
        args["_host"] = {"token": SECRET, **(host or {})}
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.run("work_parallel_event", args, self.board, SCOPE, self.config, None))

    def launch(self, event="p0_reserve_next", name="agent"):
        reserved = self.call(event, {"fork": True, "dispatch_name": "work-auto-" + str(self.tick())}, role="worker")
        if "intent_id" in reserved:
            keys = {key: reserved[key] for key in ("intent_id", "lease_id", "dispatch_name")}
            self.call("p0_launch_assignment", {"internal": True}, **keys)
            self.call("p0_launch_spawning", {"internal": True}, **keys)
            agent_name = reserved["dispatch_name"]
        else:
            agent_name = self.store.read()["leases"][reserved["lease_id"]]["dispatch_name"]
        self.call("bind", {"host_id": f"{name}-{reserved['lease_id'][:6]}", "agent_name": agent_name},
                  lease_id=reserved["lease_id"])
        return reserved

    def host_view(self):
        with patch.object(m, "ledger", return_value=self.store):
            return m.project(self.store, SCOPE, self.board.doc, host_view=True)

    def goals(self):
        return {row["root_id"]: row for row in self.host_view()["p0_goals"]}


class P0LaneTests(P0OutcomeBase):
    def test_one_running_p0_fork_does_not_stop_the_other_p0_leaves(self):
        # Before: the newest P0 leaf stayed first while its fork ran, so the next
        # reserve failed with "coordination persistence failed".
        self.goal("first", ["a", "b"])
        self.goal("second", ["c"])
        items = [self.launch()["item_id"] for _ in range(3)]
        self.assertEqual(3, len(set(items)))
        with self.assertRaisesRegex(WorkParallelError, "no eligible candidate"):
            self.call("p0_reserve_next", {"fork": True}, role="worker")

    def test_a_running_p0_fork_does_not_stop_ordinary_dispatch(self):
        self.goal("urgent", ["a"])
        _, ordinary = self.goal("ordinary", ["b"], p0=False, priority="P2", executing=True)
        self.launch()
        reserved = self.launch("reserve_next")
        self.assertEqual(ordinary["b"], reserved["item_id"])

    def test_an_unbound_p0_launch_is_still_replayed(self):
        self.goal("urgent", ["a"])
        first = self.call("p0_reserve_next", {"fork": True}, role="worker")
        replay = self.call("p0_reserve_next", {"fork": True}, role="worker")
        self.assertEqual(first["lease_id"], replay["lease_id"])

    def test_a_refused_goal_goes_behind_the_others(self):
        from ciel_runtime_support.work_parallel_p0_outcomes import P0Outcomes
        _, first = self.goal("refused", ["x"])
        healthy, later = self.goal("healthy", ["y"])
        # Queue order (user 2026-11-23): the goal queued first is reserved first.
        self.assertEqual(first["x"], self.call("p0_reserve_next", {"fork": True}, role="worker")["item_id"])
        current = self.store.read()
        lease = next(iter(current["leases"]))
        self.assertTrue(lease)
        found = m._p0_outcome_key(self.store, self.board.doc, SCOPE, first["x"])
        P0Outcomes(self.store.path).note_refusal(found[0], first["x"], "workspace_prepare_failed", "boom")
        rows = m._p0_next_rows(self.store, self.board.doc, SCOPE)
        self.assertEqual([later["y"], first["x"]], [row["item_id"] for row in rows])
        self.assertTrue(healthy)


class P0GoalRowTests(P0OutcomeBase):
    def test_each_goal_says_what_it_has_or_why_it_has_none(self):
        run_root, run = self.goal("runs", ["a"])
        empty = tree.add_node(self.board.doc, None, "empty", priority="P1", now=self.tick())
        node = next(row for row in self.board.doc["nodes"] if row["id"] == empty)
        side = p0_store(self.store)
        side.activate_root(SCOPE, empty, node["created_at"], set_by="user", expected_version=side.read()["version"], now=6.0)
        waits, wait = self.goal("waits", ["c"])
        tree.update_node(self.board.doc, wait["c"], waiting_on="vendor answer")
        pending, _ = self.goal("pending", ["b"])
        # Queue order (user 2026-11-23): "a", then the empty goal (itself a
        # leaf); "c" waits; "b" is queued last and gets no fork in two launches.
        self.launch()
        self.launch()
        rows = self.goals()
        self.assertEqual(("running", 1), (rows[run_root]["state"], rows[run_root]["forks"]))
        self.assertEqual(run["a"], rows[run_root]["fork_agents"][0]["item_id"])
        self.assertEqual(("pending", ""), (rows[pending]["state"], rows[pending]["code"]))
        self.assertEqual(("blocked", "waiting_on"), (rows[waits]["state"], rows[waits]["code"]))
        self.assertEqual("vendor answer", rows[waits]["waits"][0]["waiting_on"])
        self.assertEqual("running", rows[empty]["state"])
        self.assertEqual("planning", rows[run_root]["phase"])

    def test_open_lease_and_finished_fork_reasons(self):
        root, ids = self.goal("asked", ["a"])
        reserved = self.launch()
        ledger = self.store.read()
        ledger["leases"][reserved["lease_id"]].update(state="waiting_input", slot=False, usage=0, idle_proof="asked")
        self.store.path.write_text(json.dumps(ledger), encoding="utf-8")
        row = self.goals()[root]
        self.assertEqual(("blocked", "open_lease", {"waiting_input": 1}), (row["state"], row["code"], row["fenced_states"]))
        self.assertIn("open leases: waiting_input 1", row["reason"])
        self.assertTrue(ids)

    def test_a_lease_of_another_process_is_an_owner_failure(self):
        root, _ = self.goal("foreign", ["a"])
        reserved = self.launch()
        ledger = self.store.read()
        ledger["leases"][reserved["lease_id"]].update(state="submitted", slot=False, usage=0, artifact="a" * 64, idle_proof="x")
        self.store.path.write_text(json.dumps(ledger), encoding="utf-8")
        with patch.object(m, "_owner_classes", return_value={reserved["lease_id"]: "other_live"}):
            self.assertEqual("owner_failure", self.goals()[root]["code"])

    def taken_over(self):
        """One P1 goal: main took "a" over from its fork, "b" waits for "a" (Andy n4133)."""
        root, ids = self.goal("hotfix", ["a", "b"], p0=False, executing=True)
        tree.update_node(self.board.doc, ids["b"], waiting_on="a and main's own check")
        first = self.launch("reserve_next", "fork")
        self.assertEqual(ids["a"], first["item_id"])
        self.call("main_takeover", {"internal": True}, lease_id=first["lease_id"], reason="upstream 503")
        return root, ids, first["lease_id"]

    def promote(self, root):
        node = next(row for row in self.board.doc["nodes"] if row["id"] == root)
        side = p0_store(self.store)
        side.activate_root(SCOPE, root, node["created_at"], set_by="user",
                           expected_version=side.read()["version"], now=9.0)

    def test_a_leaf_main_took_over_is_mains_work_and_never_a_pending_launch(self):
        # Andy 2026-12-27: 48 minutes of "launch pending; no refusal seen" on n4133.
        root, ids, lease = self.taken_over()
        self.promote(root)
        row = self.goals()[root]
        self.assertEqual(("blocked", "main_takeover"), (row["state"], row["code"]))
        self.assertEqual((0, 1, 1, 0), (row["runnable"], row["main_held"], row["waiting"], row["fenced"]))
        self.assertIn("main took its runnable leaf over and works on it itself", row["reason"])
        self.assertIn("(" + ids["a"] + ")", row["reason"])
        self.assertEqual([{"item_id": ids["a"], "lease_id": lease}], row["held"])
        with self.assertRaisesRegex(WorkParallelError, "no eligible candidate"):
            self.launch()
        lane = self.host_view()["priority_diagnosis"]["rows"][0]
        self.assertEqual((0, 1, "goal_blocked"), (lane["candidates"], lane["blocked"]["main_takeover"], lane["state"]))

    def test_the_host_row_tells_main_how_to_hand_the_leaf_to_a_fork_and_it_then_starts(self):
        root, ids, lease = self.taken_over()
        self.promote(root)
        row = self.goals()[root]
        self.assertIn('"event": "main_takeover_release", "lease_id": "' + lease + '"', row["hint"])
        self.assertIn("main_takeover_done", row["hint"])
        self.assertNotIn("{", row["hint"].replace('{"event"', ""))
        # A model's own status names the reason, never the host-only rows.
        with patch.object(m, "ledger", return_value=self.store):
            model = m.project(self.store, SCOPE, self.board.doc)
        self.assertNotIn("p0_goals", model)
        self.assertNotIn("hint", model["priority_diagnosis"]["rows"][0]["goals"][0])
        # The bypass: the call in the hint, as it is, starts the P0 fork.
        call = json.loads(row["hint"].split("호출하십시오: ", 1)[1].split("}. ", 1)[0] + "}")
        self.call(call.pop("event"), {"internal": True}, reason="hand to a fork", **call)
        self.assertEqual("pending", self.goals()[root]["state"])
        again = self.launch()
        self.assertEqual(ids["a"], again["item_id"])
        self.assertNotEqual(lease, again["lease_id"])
        self.assertEqual("running", self.goals()[root]["state"])

    def test_an_ordinary_lane_does_not_call_mains_own_leaf_a_candidate(self):
        self.taken_over()
        lane = self.host_view()["priority_diagnosis"]["rows"][1]
        self.assertEqual((0, 1, "no_candidates"), (lane["candidates"], lane["blocked"]["main_takeover"], lane["state"]))
        self.assertIn("main took it over and works on it itself 1", lane["reason"])

    def test_the_change_to_p0_says_what_really_happens_to_the_fork(self):
        root, ids, lease = self.taken_over()
        self.promote(root)
        held = m.priority_dispatch(self.store, SCOPE, self.board.doc, root, "P0")
        self.assertEqual("none", held["dispatch"])
        self.assertIn(ids["a"], held["dispatch_reason"])
        self.assertIn(lease, held["dispatch_hint"])
        waits, wait = self.goal("waits", ["c"])
        tree.update_node(self.board.doc, wait["c"], waiting_on="vendor answer")
        answer = m.priority_dispatch(self.store, SCOPE, self.board.doc, waits, "P0")
        self.assertEqual(("none", "every remaining leaf waits or is blocked"),
                         (answer["dispatch"], answer["dispatch_reason"].split(";")[0]))
        self.assertNotIn("dispatch_hint", answer)
        ready, _ = self.goal("ready", ["d"])
        self.assertEqual({"dispatch": "immediate"}, m.priority_dispatch(self.store, SCOPE, self.board.doc, ready, "P0"))
        self.launch()
        self.assertEqual({"dispatch": "running"}, m.priority_dispatch(self.store, SCOPE, self.board.doc, ready, "P0"))
        self.assertEqual({"dispatch": "by_priority"}, m.priority_dispatch(self.store, SCOPE, self.board.doc, ready, "P2"))
        self.assertEqual({"dispatch": "unknown"}, m.priority_dispatch(self.store, SCOPE, None, ready, "P0"))

    def test_the_lease_bound_is_named_when_a_leaf_could_run(self):
        root, _ = self.goal("bound", ["a"])
        with patch("ciel_runtime_support.work_parallel.lease_bound_reached", return_value=True):
            self.assertEqual("lease_bound", self.goals()[root]["code"])
        self.assertGreater(MAX_LEASES, 0)

    def test_workspace_ownership_failure_is_reported_with_git_text(self):
        repo = self.tmp / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        for args in (["config", "user.name", "t"], ["config", "user.email", "t@example.invalid"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        (repo / "f.txt").write_text("x", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
        root, ids = self.goal("owned elsewhere", ["a"])
        empty = self.tmp / "gitconfig"
        empty.write_text("", encoding="utf-8")
        with patch.dict(os.environ, {**FOREIGN, "GIT_CONFIG_GLOBAL": str(empty), "CIEL_RUNTIME_LAUNCH_CWD": str(self.tmp)}):
            with self.assertRaisesRegex(WorkParallelError, "workspace_git_untrusted"):
                self.call("p0_reserve_next", {"fork": True, "workspace_repo": str(repo)}, role="worker")
        row = self.goals()[root]
        self.assertEqual(("blocked", "workspace_git_untrusted"), (row["state"], row["code"]))
        self.assertEqual(ids["a"], row["refusal"]["item_id"])
        self.assertIn("dubious ownership", row["refusal"]["detail"])
        # The next successful reservation ends the refusal.
        self.launch()
        self.assertEqual("running", self.goals()[root]["state"])
        self.assertIsNone(self.goals()[root]["refusal"])

    def test_a_denied_native_launch_is_the_exact_reason(self):
        root, _ = self.goal("denied", ["a"])
        reserved = self.call("p0_reserve_next", {"fork": True}, role="worker")
        keys = {key: reserved[key] for key in ("intent_id", "lease_id", "dispatch_name")}
        self.call("p0_launch_assignment", {"internal": True}, **keys)
        self.call("p0_launch_spawning", {"internal": True}, **keys)
        self.call("p0_launch_denied", {"internal": True, "proof": "native spawn denied before launch: no"}, **keys)
        row = self.goals()[root]
        self.assertEqual(("blocked", "spawn_denied"), (row["state"], row["code"]))
        self.assertIn("native spawn denied", row["refusal"]["detail"])

    def test_the_diagnosis_lists_goals_without_titles_or_refusal_text(self):
        root, wait = self.goal("Secret goal title", ["a"])
        tree.update_node(self.board.doc, wait["a"], waiting_on="Daniel answer")
        view = self.host_view()
        row = next(item for item in view["priority_diagnosis"]["rows"] if item["priority"] == "P0")
        self.assertEqual("goal_blocked", row["state"])
        self.assertEqual([root], [goal["root_id"] for goal in row["goals"]])
        self.assertIn(root + ":", row["reason"])
        self.assertIn("P0", view["priority_diagnosis"]["attention"])
        public = json.dumps(m.public_projection(view, SCOPE)["priority_diagnosis"])
        self.assertNotIn("Secret goal title", public)
        self.assertNotIn("Daniel", public)
        with patch.object(m, "ledger", return_value=self.store):
            self.assertNotIn("p0_goals", m.project(self.store, SCOPE, self.board.doc))


class P0OutcomeClaimTests(P0OutcomeBase):
    def claim(self, root, outcome, **args):
        return self.call("p0_outcome_claim", {"internal": True}, root_id=root, outcome=outcome, **args)["claimed"]

    def test_each_outcome_is_claimed_once_and_a_failed_delivery_releases_it(self):
        root, _ = self.goal("claimed", ["a"])
        self.assertTrue(self.claim(root, "blocked:waiting_on"))
        self.assertFalse(self.claim(root, "blocked:waiting_on"))
        self.assertTrue(self.claim(root, "started"))
        self.assertIn("started", self.goals()[root]["notified"])
        self.claim(root, "started", release=True)
        self.assertTrue(self.claim(root, "started"))

    def test_the_model_cannot_claim_and_a_plain_goal_has_nothing_to_claim(self):
        root, _ = self.goal("guarded", ["a"])
        with self.assertRaisesRegex(WorkParallelError, "mod-internal"):
            self.call("p0_outcome_claim", None, root_id=root, outcome="started")
        plain, _ = self.goal("plain", ["b"], p0=False)
        self.assertFalse(self.claim(plain, "started"))

    def test_p0_read_snapshot_retries_transient_windows_permission_error(self):
        # Celly 2026-12-01 16:51:18Z: lock-free read_snapshot() collided with
        # concurrent os.replace(tmp, work-parallel-p0.json) on Windows and raised
        # uncaught PermissionError 500 on /ca/mcp.
        side = p0_store(self.store)
        side.path.write_text('{"schema":1,"version":0,"roots":{},"intents":{},"clears":{},"sends":{}}',
                             encoding="utf-8")
        real_open = Path.open
        calls = {"n": 0}

        def flaky_open(self_path, *args, **kwargs):
            if self_path == side.path and calls["n"] < 2:
                calls["n"] += 1
                raise PermissionError(13, "Permission denied", str(self_path))
            return real_open(self_path, *args, **kwargs)

        with patch.object(Path, "open", flaky_open):
            state = side.read_snapshot()
        self.assertEqual(0, state["version"])
        self.assertEqual(2, calls["n"])


if __name__ == "__main__":
    unittest.main()
