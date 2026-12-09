"""A running fork a sweep released while its conversation had no router is
revived on its own lease by that conversation's next host.

kimbob 2026-12-08: another session's sweep (12:27:58) released kimbob's running
lease f4c050af (n21) as orphaned between two of kimbob's processes; the relaunch
could not resume that fork and a new fork ran the item instead.
"""
import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_parallel_orphan_sweep as sweep_module
from ciel_runtime_support.work_parallel import (SWEEP_DEAD_PROOF, SWEEP_RESUMABLE_PROOF, WorkParallelError,
                                                WorkParallelStore,
                                                restart_revivable, worker_token_matches)
from ciel_runtime_support.work_parallel_mcp import _orphan_preview
from test_work_parallel_mcp import SCOPE, SECRET, _make_env


def candidate(name, priority="P1"):
    return dict(item_id=name, priority=priority, created_at=10, approved=True, focused=True,
                dependencies_done=True, plan_version=7, usage=.05, role="worker", mode="fork")


class RestartRevivalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = WorkParallelStore(Path(self.temp.name) / "work-parallel.json")
        self.store.configure({"paused": False}, capability_ready=True, expected_version=0)
        self.store.configure({"priority_limits": {"P1": 8, "P2": 8, "P3": 8, "P4": 8, "P5": 8}},
                             capability_ready=True, expected_version=self.store.read()["version"])
        self.now = 100

    def version(self):
        return self.store.read()["version"]

    def running(self, item="n21", scope="claude:kimbob", priority="P5", pid=11):
        self.now += 61
        _, ident = self.store.reserve([candidate(item, priority)], scope=scope, now=self.now,
                                      dispatch_name="work-auto-" + item,
                                      owner={"session_pid": pid, "identity": "birth-%d" % pid},
                                      report_hash="a" * 64, expected_version=self.version())
        self.store.bind(ident, "host-" + item, agent_name="work-auto-" + item, expected_version=self.version())
        return ident

    def sweep_dead(self, ident):
        """Another session's sweep: the owner is gone and no router serves the conversation."""
        with patch("ciel_runtime_support.work_parallel_mcp.process_identity", lambda pid: ""):
            result = sweep_module.sweep(self.store, set(), _orphan_preview)
        self.assertIn(ident, {row["lease_id"] for row in result["released"]})

    def test_a_swept_running_fork_is_revivable_and_fences_a_new_dispatch_of_its_item(self):
        ident = self.running()
        self.sweep_dead(ident)
        d = self.store.read()
        lease = d["leases"][ident]
        self.assertEqual(("orphaned", False, SWEEP_RESUMABLE_PROOF), (lease["state"], lease["slot"], lease["terminal"]["proof"]))
        self.assertTrue(restart_revivable(d, lease))
        # Before this change the pump reserved a second lease for n21 at once.
        self.now += 61
        with self.assertRaises(WorkParallelError):
            self.store.reserve([candidate("n21", "P5")], scope="claude:kimbob", now=self.now,
                               dispatch_name="work-auto-n21-b", expected_version=self.version())
        # Another conversation's item of the same id is not fenced.
        self.now += 61
        self.store.reserve([candidate("n21", "P5")], scope="claude:other", now=self.now,
                           dispatch_name="work-auto-other", expected_version=self.version())

    def test_revive_restores_the_same_lease_host_and_name_with_a_new_capability(self):
        ident = self.running()
        before = self.store.read()["leases"][ident]
        self.sweep_dead(ident)
        owner = {"session_pid": 22, "identity": "birth-22"}
        self.store.revive_orphaned(ident, owner=owner, report_hash="b" * 64, expected_version=self.version())
        lease = self.store.read()["leases"][ident]
        self.assertEqual(("running", True, None, owner), (lease["state"], lease["slot"], lease["terminal"], lease["owner"]))
        self.assertEqual((before["host_id"], before["agent_name"], before["dispatch_name"]),
                         (lease["host_id"], lease["agent_name"], lease["dispatch_name"]))
        self.assertTrue(worker_token_matches(lease, "unused") is False)
        self.assertEqual("b" * 64, lease["report_hash"])
        # Revived once: no second revival of the same lease.
        with self.assertRaisesRegex(WorkParallelError, "not a restart-orphaned fork"):
            self.store.revive_orphaned(ident, owner=owner, report_hash="c" * 64, expected_version=self.version())

    def test_revive_waits_for_a_free_slot_of_its_priority(self):
        self.store.configure({"priority_limits": {"P1": 5, "P2": 3, "P3": 1, "P4": 1, "P5": 1}},
                             capability_ready=True, expected_version=self.version())
        ident = self.running()
        self.sweep_dead(ident)
        self.running(item="n30")  # takes the only P5 slot meanwhile
        with self.assertRaisesRegex(WorkParallelError, "capacity reached for P5"):
            self.store.revive_orphaned(ident, owner=None, report_hash="b" * 64, expected_version=self.version())
        self.assertTrue(restart_revivable(self.store.read(), self.store.read()["leases"][ident]))

    def test_end_revival_frees_the_item_for_a_new_dispatch(self):
        ident = self.running()
        self.sweep_dead(ident)
        self.store.end_revival(ident, proof="restart revival ended: resume not delivered",
                               expected_version=self.version())
        d = self.store.read()
        self.assertFalse(restart_revivable(d, d["leases"][ident]))
        self.now += 61
        self.store.reserve([candidate("n21", "P5")], scope="claude:kimbob", now=self.now,
                           dispatch_name="work-auto-n21-b", expected_version=self.version())
        # A revived fork the host could not reach is ended the same way.
        other = self.running(item="n40")
        self.sweep_dead(other)
        self.store.revive_orphaned(other, owner=None, report_hash="b" * 64, expected_version=self.version())
        self.store.end_revival(other, proof="restart revival ended: resume not delivered",
                               expected_version=self.version())
        lease = self.store.read()["leases"][other]
        self.assertEqual(("orphaned", False, None), (lease["state"], lease["slot"], lease["report_hash"]))

    def test_only_a_sweep_release_of_a_bound_worker_without_result_is_revivable(self):
        operator = self.running(item="n50")
        d, _ = self.store.orphan_release(operator, proof="operator release from the Work pane",
                                         observation={"owner_state": "dead", "observed_identity": ""},
                                         expected_version=self.version())
        self.assertFalse(restart_revivable(d, d["leases"][operator]))
        # A later execution of the same item ends the revival chance.
        older = self.running(item="n60")
        self.sweep_dead(older)
        self.store.end_revival(older, proof="restart revival ended: test", expected_version=self.version())
        newer = self.running(item="n60")
        self.sweep_dead(newer)
        d = self.store.read()
        self.assertTrue(restart_revivable(d, d["leases"][newer]))
        self.assertFalse(restart_revivable(d, d["leases"][older]))

    def test_legacy_sweep_releases_and_swept_parked_workers_are_not_revivable(self):
        # 90 rows on the live ledger (11-15..12-07) carry the general sweep proof;
        # their items were handled otherwise long ago. They stay ended.
        legacy = self.running(item="n70")
        d, _ = self.store.orphan_release(legacy, proof=SWEEP_DEAD_PROOF,
                                         observation={"owner_state": "dead", "observed_identity": ""},
                                         expected_version=self.version())
        self.assertFalse(restart_revivable(d, d["leases"][legacy]))
        # A parked worker (slot already free) whose owner is gone is kept by the
        # sweep for its own resume path, so only running forks need revival.
        parked = self.running(item="n80")
        self.store.transition(parked, "waiting_input", plan_version=7, evidence="needs an answer",
                              expected_version=self.version())
        self.store.wait(parked, proof="question parked", expected_version=self.version())
        def preview(store):
            lease = store.read()["leases"][parked]
            return {"version": store.read()["version"], "leases": [
                {"lease_id": parked, "scope": lease["scope"], "item_id": lease["item_id"],
                 "priority": lease["priority"], "state": lease["state"], "owner_state": "dead",
                 "observed_identity": ""}]}
        result = sweep_module.sweep(self.store, set(), preview)
        self.assertEqual([], result["released"])
        d = self.store.read()
        self.assertEqual("waiting_input", d["leases"][parked]["state"])
        self.assertFalse(restart_revivable(d, d["leases"][parked]))


class RestartRevivalEventTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.env = _make_env(Path(temporary.name))

    def test_host_revives_its_conversation_fork_and_the_fork_reports_with_the_new_token(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True, "dispatch_name": "work-auto-n3", "session_pid": 11,
                                 "session_process_identity": "birth-11"}, event="reserve",
                       item_id="n3", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-n3"}, event="bind", lease_id=ident)
        with patch("ciel_runtime_support.work_parallel_mcp.process_identity", lambda pid: ""):
            store.orphan_release(ident, proof=SWEEP_RESUMABLE_PROOF,
                                 observation={"owner_state": "dead", "observed_identity": ""},
                                 expected_version=store.read()["version"])
        with patch.object(m, "ledger", return_value=store):
            status = json.loads(m.run("work_parallel_status", {"_host": {"token": SECRET, "internal": True}},
                                      type("B", (), {"read": lambda _s: board})(), SCOPE, config, None))
        self.assertIn("restart_revival", status["capabilities"])
        self.assertEqual([{"lease_id": ident, "item_id": "n3", "priority": reserved["priority"],
                           "host_id": "agent-1", "agent_name": "work-auto-n3"}], status["restart_revivable"])
        # A worker or a model call cannot revive.
        with self.assertRaisesRegex(WorkParallelError, "mod-internal Work host"):
            run("event", {"host_id": "agent-1"}, event="revive_orphaned", lease_id=ident)
        revived = run("event", {"internal": True}, event="revive_orphaned", lease_id=ident)
        self.assertEqual(("running", "agent-1", "work-auto-n3"),
                         (revived["state"], revived["host_id"], revived["agent_name"]))
        # The original assignment's token was revoked by the release; the new one reports.
        class Board:
            def read(_self):
                return board
        with patch.object(m, "ledger", return_value=store):
            with self.assertRaises(WorkParallelError):
                m.report({"lease_id": ident, "worker_token": reserved["worker_token"], "event": "result",
                          "plan_version": 7, "artifact": "a" * 64, "evidence": "old token"}, Board(), config)
            result = json.loads(m.report({"lease_id": ident, "worker_token": revived["worker_token"],
                                          "event": "result", "plan_version": 7, "artifact": "a" * 64,
                                          "evidence": "revived fork finished"}, Board(), config))
        self.assertEqual("submitted", result["state"])

    def test_a_revival_of_an_item_finished_on_the_board_is_ended_not_revived(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True, "dispatch_name": "work-auto-n3", "session_pid": 11,
                                 "session_process_identity": "birth-11"}, event="reserve",
                       item_id="n3", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-n3"}, event="bind", lease_id=ident)
        store.orphan_release(ident, proof=SWEEP_RESUMABLE_PROOF,
                             observation={"owner_state": "dead", "observed_identity": ""},
                             expected_version=store.read()["version"])
        next(row for row in board["nodes"] if row["id"] == "n3")["status"] = "done"
        reply = run("event", {"internal": True}, event="revive_orphaned", lease_id=ident)
        self.assertEqual((False, "orphaned"), (reply["revived"], reply["state"]))
        self.assertNotIn("worker_token", reply)
        self.assertIn("item n3 is done", store.read()["leases"][ident]["terminal"]["proof"])
        self.assertFalse(restart_revivable(store.read(), store.read()["leases"][ident]))

    def test_host_ends_a_revival_it_cannot_deliver(self):
        store, board, config, run = self.env
        run("configure", {}, changes={"enabled": True})
        reserved = run("event", {"fork": True, "dispatch_name": "work-auto-n3", "session_pid": 11,
                                 "session_process_identity": "birth-11"}, event="reserve",
                       item_id="n3", priority="P1")
        ident = reserved["lease_id"]
        run("event", {"host_id": "agent-1", "agent_name": "work-auto-n3"}, event="bind", lease_id=ident)
        store.orphan_release(ident, proof=SWEEP_RESUMABLE_PROOF,
                             observation={"owner_state": "dead", "observed_identity": ""},
                             expected_version=store.read()["version"])
        ended = run("event", {"internal": True}, event="revive_end", lease_id=ident,
                    reason="resume not delivered: agent unknown")
        self.assertEqual("orphaned", ended["state"])
        lease = store.read()["leases"][ident]
        self.assertFalse(restart_revivable(store.read(), lease))
        self.assertIn("resume not delivered", lease["terminal"]["proof"])


if __name__ == "__main__":
    unittest.main()
