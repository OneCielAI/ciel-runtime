"""Repro (scratch, not a repo test): Test1 2026-12-19 n427 lease 4ac61b5c.

Two workspace-less leases of the same item; the first is host-salvaged with
reason R. A second lease of that item salvaged with the same reason R builds a
byte-identical detail body, so the receipt digest is the first lease's.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "ciel_runtime_support").is_dir())
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_work_parallel_mcp as t  # noqa: E402
from ciel_runtime_support.work_parallel import WorkParallelError  # noqa: E402


class Repro(t.WorkParallelMCPTests):
    def test_second_salvage_same_item_same_reason(self):
        store, board, config, run = self.env
        from ciel_runtime_support import runtime_paths
        with patch.object(runtime_paths, "CONFIG_DIR", self.tmp_path / "cfg"):
            first = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-a"}, event="bind", lease_id=first["lease_id"])
            a = run("event", {"proof": "x"}, event="host_salvage",
                    lease_id=first["lease_id"], reason="native agent absent")
            run("event", {"proof": "salvage " + a["receipt_digest"]}, event="unreported",
                lease_id=first["lease_id"])
            print("first lease salvaged:", a["receipt_digest"][:12])
            second = run("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
            run("event", {"host_id": "fork-b"}, event="bind", lease_id=second["lease_id"])
            for reason in ("native agent absent", "native failed"):
                try:
                    b = run("event", {"proof": "x"}, event="host_salvage",
                            lease_id=second["lease_id"], reason=reason)
                    print(f"second lease reason={reason!r}: salvaged {b['receipt_digest'][:12]}")
                except WorkParallelError as error:
                    print(f"second lease reason={reason!r}: REFUSED {error}")
            lease = store.read()["leases"][second["lease_id"]]
            print("second lease state/slot:", lease["state"], lease["slot"])


if __name__ == "__main__":
    unittest.main(defaultTest="Repro.test_second_salvage_same_item_same_reason", verbosity=2)
