"""A continued conversation sees where its predecessor's forks worked (Prody 2026-12-22).

Claude Code parked the conversation into a new one (``continued-in``). The board
followed, but the two interrupted leases are keyed by the old conversation id,
so the status read ``leases: {}`` and main had to search the worktrees by hand.
"""

import json
import unittest
from unittest import mock

from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support.work_lineage_leases import lineage_leases
from ciel_runtime_support.work_parallel import SWEEP_RESUMABLE_PROOF

OLD, NEW, OTHER = "claude:old", "claude:new", "claude:other"


def lease(ident, scope, item, state, **extra):
    row = {"id": ident, "scope": scope, "item_id": item, "state": state, "priority": "P2", "role": "worker",
           "slot": state == "running", "host_id": "host-" + ident, "agent_name": "agent-" + ident,
           "artifact": None, "terminal": None, "workspace": {"path": "C:/wt/" + ident, "branch": "b-" + ident}}
    row.update(extra)
    return row


def document(*rows):
    return {"leases": {row["id"]: row for row in rows}}


class Board:
    def __init__(self, scopes):
        self.scopes = scopes

    def lineage_scopes(self):
        return frozenset(self.scopes)


class LineageLeaseTests(unittest.TestCase):
    def test_interrupted_predecessor_leases_are_listed_with_their_workspaces(self):
        swept = lease("a", OLD, "n1", "orphaned", slot=False,
                      terminal={"reason": "orphaned", "proof": SWEEP_RESUMABLE_PROOF, "observed_at": 2.0})
        parked = lease("b", OLD, "n2", "waiting_input")
        ledger = document(swept, parked, lease("c", OLD, "n3", "done"), lease("d", OTHER, "n4", "running"),
                          lease("e", NEW, "n5", "running"))
        rows = lineage_leases(ledger, Board({OLD, NEW}), NEW)
        self.assertEqual(["a", "b"], [row["lease_id"] for row in rows])
        self.assertEqual(("C:/wt/a", OLD, "orphaned"),
                         (rows[0]["workspace"], rows[0]["conversation"], rows[0]["state"]))
        self.assertNotIn("host_id", rows[0])

    def test_finished_items_and_unrelated_boards_show_nothing(self):
        parked = lease("b", OLD, "n2", "waiting_input")
        done_here = lease("f", NEW, "n2", "done")
        self.assertEqual([], lineage_leases(document(parked, done_here), Board({OLD, NEW}), NEW))
        board = {"nodes": [{"id": "n2", "status": "done"}]}
        self.assertEqual([], lineage_leases(document(parked), Board({OLD, NEW}), NEW, board))
        self.assertEqual([], lineage_leases(document(parked), Board({NEW}), NEW))
        self.assertEqual([], lineage_leases(document(parked), object(), NEW))

    def status(self, board_store):
        store = mock.Mock(read=mock.Mock(return_value=document(lease("b", OLD, "n2", "waiting_input"))))
        with mock.patch.object(m, "ledger", return_value=store), \
                mock.patch.object(m, "project", return_value={"leases": {}}), \
                mock.patch.object(m, "_board_or_none", return_value=None):
            return json.loads(m.run("work_parallel_status", {}, board_store, NEW, {}, None))

    def test_the_model_status_read_carries_the_rows_and_what_they_mean(self):
        view = self.status(Board({OLD, NEW}))
        self.assertEqual({}, view["leases"])
        self.assertEqual(["b"], [row["lease_id"] for row in view["lineage_leases"]])
        self.assertIn("cannot be resumed here", view["lineage_leases_note"])

    def test_a_status_without_predecessors_is_unchanged(self):
        self.assertEqual({"leases": {}}, self.status(Board({NEW})))


if __name__ == "__main__":
    unittest.main()
