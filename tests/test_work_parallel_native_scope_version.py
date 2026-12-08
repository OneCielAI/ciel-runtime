"""Native fork evidence version is shared by every conversation on one config dir.

Andy 2026-12-08: another conversation's host wrote its observation every ~18 s,
while Andy's host status read (874 KB, paged) took longer than that, so every
Andy observation was refused as stale and its forks were never confirmed or
retried. Another conversation's writes must not refuse an observation; a change
to the observing conversation's own evidence still must.

Temporary ledgers only; no runtime session or router is started.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support.work_parallel import WorkParallelError
from ciel_runtime_support.work_parallel_native import NativeForkEvidence, scope_unchanged_since

from test_work_parallel_native import OTHER, SCOPE, Env


def running(lease, agent, item):
    return {"lease_id": lease, "agent_id": agent, "agent_name": "work-" + item, "status": "running"}


class NativeScopeVersionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = Env(Path(self.tmp.name))
        self.mine = self.env.launch("n1", "agent-mine")
        self.other = self.env.launch("n2", "agent-other", scope=OTHER)

    def tearDown(self):
        self.tmp.cleanup()

    def observe_at(self, version, rows, scope=SCOPE):
        return self.env.run("event", {}, scope=scope, event="native_observation", rows=rows, complete=True,
                            expected_evidence_version=version)

    def test_other_conversation_writes_do_not_refuse_this_observation(self):
        # This conversation's host reads its status (the version it will send).
        read_version = self.env.project()["forks"]["evidence_version"]
        # Meanwhile another conversation's host records two observations.
        self.env.observe([running(self.other, "agent-other", "n2")], scope=OTHER)
        self.env.observe([running(self.other, "agent-other", "n2")], scope=OTHER)
        evidence = m.native_evidence(self.env.store).read()
        self.assertNotEqual(read_version, evidence["version"])
        result = self.observe_at(read_version, [running(self.mine, "agent-mine", "n1")])
        self.assertEqual([self.mine], result["changed"])
        forks = self.env.project()["forks"]
        self.assertEqual(1, forks["confirmed_count"])
        self.assertEqual([self.mine], [r["lease_id"] for r in forks["confirmed"]])
        # The other conversation's record is untouched.
        other = m.native_evidence(self.env.store).read()["records"][self.other]
        self.assertEqual(("agent-other", "running"), (other["agent_id"], other["status"]))

    def test_own_evidence_change_since_the_read_still_refuses(self):
        read_version = self.env.project()["forks"]["evidence_version"]
        # This conversation's own evidence changes after the read (another
        # process of the same conversation observed first).
        self.env.observe([running(self.mine, "agent-mine", "n1")])
        with self.assertRaisesRegex(WorkParallelError, "native evidence changed; reread"):
            self.observe_at(read_version, [{**running(self.mine, "agent-mine", "n1"), "status": "idle"}])

    def test_a_version_never_served_to_this_conversation_keeps_the_strict_check(self):
        self.env.observe([running(self.other, "agent-other", "n2")], scope=OTHER)
        current = m.native_evidence(self.env.store).read()["version"]
        # No read ever returned this version (reserve/bind reads serve the others).
        with self.assertRaisesRegex(WorkParallelError, "native evidence changed; reread"):
            self.observe_at(current + 7, [running(self.mine, "agent-mine", "n1")])

    def test_served_versions_are_per_store_and_per_conversation(self):
        evidence = m.native_evidence(self.env.store)
        d = evidence.read(served_scope=SCOPE)
        self.assertTrue(scope_unchanged_since(evidence.path, SCOPE, d["version"], d))
        self.assertFalse(scope_unchanged_since(evidence.path, OTHER, d["version"] + 7, d))
        other_store = NativeForkEvidence(Path(self.tmp.name) / "elsewhere" / "work-parallel-native.json")
        self.assertFalse(scope_unchanged_since(other_store.path, SCOPE, d["version"], d))
        self.assertFalse(scope_unchanged_since(evidence.path, None, d["version"], d))

    def test_sqlite_storage_applies_the_same_scope_rule(self):
        evidence = m.native_evidence(self.env.store)
        evidence.path.write_text(__import__("json").dumps(evidence.read()), encoding="utf-8")
        self.assertEqual("migrated", evidence.migrate_storage(writers_quiesced=True)["status"])
        read_version = self.env.project()["forks"]["evidence_version"]
        self.env.observe([running(self.other, "agent-other", "n2")], scope=OTHER)
        self.assertNotEqual(read_version, m.native_evidence(self.env.store).read()["version"])
        result = self.observe_at(read_version, [running(self.mine, "agent-mine", "n1")])
        self.assertEqual([self.mine], result["changed"])
        stale = self.env.project()["forks"]["evidence_version"]
        self.env.observe([{**running(self.mine, "agent-mine", "n1"), "status": "idle"}])
        with self.assertRaisesRegex(WorkParallelError, "native evidence changed; reread"):
            self.observe_at(stale, [running(self.mine, "agent-mine", "n1")])

    def test_prune_keeps_the_strict_version_check(self):
        evidence = m.native_evidence(self.env.store)
        version = evidence.read(served_scope=SCOPE)["version"]
        self.env.observe([running(self.other, "agent-other", "n2")], scope=OTHER)
        with self.assertRaisesRegex(WorkParallelError, "native evidence changed; reread"):
            evidence.prune([self.mine, self.other], expected_version=version)


if __name__ == "__main__":
    unittest.main()
