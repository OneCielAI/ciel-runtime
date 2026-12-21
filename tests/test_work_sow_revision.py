"""Fresh optional SOW revisions on the real host projection, no live state."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support import work_sow_revision as rev
from ciel_runtime_support.work_parallel import WorkParallelStore
from ciel_runtime_support.work_parallel_projection import _item_details, _sow_revision_fields

SCOPE = "claude:sow-revision-tests"


class SowRevisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="sow-revision-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.doc = tree.empty_document()
        self.goal = tree.add_node(self.doc, None, "Goal", priority="P1", now=1)
        self.phase = tree.add_node(self.doc, self.goal, "Phase", now=2)
        self.leaf = tree.add_node(self.doc, self.phase, "Worker", now=3)
        self.file = self.root / "sow.md"
        self.file.write_bytes(b"first content")
        self.node(self.goal)["sow"] = {"path": "sow.md"}
        env = patch.dict(os.environ, {"CIEL_RUNTIME_LAUNCH_CWD": str(self.root)})
        env.start()
        self.addCleanup(env.stop)

    def node(self, ident):
        return next(row for row in self.doc["nodes"] if row["id"] == ident)

    def fields(self, ident=None):
        details = _item_details(self.doc)[ident or self.leaf]
        return _sow_revision_fields(details, {})

    def test_unchanged_stability_and_inheritance_nearest_override(self):
        inherited = self.fields()
        self.assertEqual(inherited, self.fields())
        self.assertEqual(self.goal, inherited["item_sow"]["item_id"])
        self.assertEqual("readable", inherited["item_sow"]["status"])
        self.assertEqual(hashlib.sha256(b"first content").hexdigest(),
                         inherited["item_sow"]["content_sha256"])
        self.assertEqual(str(self.file), inherited["item_sow"]["resolved_path"])
        # Same file from a nearer ancestor still changes effective provenance.
        self.node(self.phase)["sow"] = {"path": "sow.md"}
        nearer = self.fields()
        self.assertEqual(self.phase, nearer["item_sow"]["item_id"])
        self.assertNotEqual(inherited["item_sow_revision"], nearer["item_sow_revision"])
        other = self.root / "leaf.md"
        other.write_bytes(b"leaf")
        self.node(self.leaf)["sow"] = {"path": "leaf.md"}
        self.assertEqual(self.leaf, self.fields()["item_sow"]["item_id"])
        self.node(self.leaf).pop("sow")
        self.assertEqual(nearer, self.fields())

    def test_same_path_same_size_and_mtime_content_edit_is_detected(self):
        first = self.fields()
        before = self.file.stat()
        self.file.write_bytes(b"other content")
        os.utime(self.file, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(before.st_size, self.file.stat().st_size)
        self.assertEqual(before.st_mtime_ns, self.file.stat().st_mtime_ns)
        edited = self.fields()
        self.assertNotEqual(first["item_sow_revision"], edited["item_sow_revision"])
        self.assertEqual(edited, self.fields())
        self.assertNotIn("other content", json.dumps(edited))

    def test_reference_path_change_removal_and_missing_are_distinct(self):
        first = self.fields()
        copied = self.root / "copy.md"
        copied.write_bytes(self.file.read_bytes())
        self.node(self.goal)["sow"] = {"path": "copy.md"}
        self.assertNotEqual(first["item_sow_revision"], self.fields()["item_sow_revision"])
        copied.unlink()
        missing = self.fields()
        self.assertEqual("missing", missing["item_sow"]["status"])
        self.assertEqual(missing, self.fields())
        self.node(self.goal).pop("sow")
        self.assertEqual({"item_sow": None, "item_sow_revision": rev.ABSENT_REVISION}, self.fields())
        self.assertNotEqual(missing["item_sow_revision"], rev.ABSENT_REVISION)

    def test_unreadable_invalid_and_non_regular_are_nonblocking_stable_outcomes(self):
        first = self.fields()
        with patch.object(rev.os, "open", side_effect=PermissionError("private detail")):
            unreadable = self.fields()
            self.assertEqual("unreadable", unreadable["item_sow"]["status"])
            self.assertEqual(unreadable, self.fields())
        self.assertNotEqual(first["item_sow_revision"], unreadable["item_sow_revision"])
        self.assertEqual(first, self.fields())
        self.assertNotIn("private detail", json.dumps(unreadable))
        self.node(self.goal)["sow"] = {"path": str(self.root)}
        with patch.object(rev.os, "open", side_effect=AssertionError("must not open directory")):
            self.assertEqual("not_file", self.fields()["item_sow"]["status"])
        invalid = rev.reference_projection({"path": "bad\x00path", "item_id": "n1"}, self.root)
        self.assertEqual("unreadable", invalid["item_sow"]["status"])

    def test_hash_stream_reads_bounded_chunks_entire_content(self):
        content = b"a" * (rev.CHUNK_BYTES * 3 + 7)
        self.file.write_bytes(content)
        with patch.object(rev, "CHUNK_BYTES", 137):
            fields = self.fields()
        self.assertEqual(hashlib.sha256(content).hexdigest(), fields["item_sow"]["content_sha256"])
        self.assertEqual(len(content), fields["item_sow"]["size"])

    def test_memo_is_snapshot_only_and_preserves_full_metadata(self):
        details = _item_details(self.doc)
        memo = {}
        with patch.object(rev, "_file_digest", wraps=rev._file_digest) as reads:
            first = _sow_revision_fields(details[self.leaf], memo)
            same = _sow_revision_fields(details[self.phase], memo)
            self.assertEqual(first, same)
            self.assertEqual(1, reads.call_count)
        first["item_sow"]["path"] = "mutated copy"
        self.assertEqual("sow.md", _sow_revision_fields(details[self.leaf], memo)["item_sow"]["path"])
        # A new projection's memo never trusts an earlier content stat.
        self.file.write_bytes(b"second value!")
        self.assertNotEqual(same["item_sow_revision"], self.fields()["item_sow_revision"])

    def store_with_running_lease(self):
        store = WorkParallelStore(self.root / "work-parallel.json")
        store.configure({"enabled": True}, capability_ready=True, expected_version=0)
        candidate = dict(item_id=self.leaf, priority="P1", created_at=3, approved=True,
                         focused=False, dependencies_done=True, plan_version=1,
                         usage=0, role="worker", mode="fork")
        _, ident = store.reserve([candidate], scope=SCOPE, expected_version=store.read()["version"])
        store.bind(ident, "agent-sow", expected_version=store.read()["version"])
        return store, ident

    def test_real_host_projection_changes_at_same_ledger_and_board_version(self):
        store, ident = self.store_with_running_lease()
        one = m.project(store, SCOPE, self.doc, host_view=True)
        row = one["leases"][ident]
        self.assertEqual(self.fields(), {key: row[key] for key in ("item_sow", "item_sow_revision")})
        self.assertEqual(self.fields()["item_sow"]["revision"], row["item_sow_revision"])
        self.assertNotIn("item_sow_revision", m.project(store, SCOPE, self.doc)["leases"][ident])
        self.file.write_bytes(b"updated content")
        two = m.project(store, SCOPE, self.doc, host_view=True)
        self.assertEqual(one["version"], two["version"])
        self.assertNotEqual(row["item_sow_revision"], two["leases"][ident]["item_sow_revision"])
        self.node(self.goal).pop("sow")
        removed = m.project(store, SCOPE, self.doc, host_view=True)["leases"][ident]
        self.assertIsNone(removed["item_sow"])
        self.assertEqual(rev.ABSENT_REVISION, removed["item_sow_revision"])
        unknown = m.project(store, SCOPE, None, host_view=True)["leases"][ident]
        self.assertNotIn("item_sow_revision", unknown)


if __name__ == "__main__":
    unittest.main()
