"""SQLite ledger backend: migration, row-scoped writes, and parallel writers."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ciel_runtime_support.work_parallel import (
    WorkParallelConflict, WorkParallelError, WorkParallelStateUnavailable, WorkParallelStore, default_policy,
)
from ciel_runtime_support.work_parallel_sqlite import SqliteStateBackend, sqlite_path_for


def _doc(leases=None, version=1):
    return dict(schema=1, version=version, policy=default_policy(), leases=leases or {}, launches=[])


def _lease(ident, *, scope="scope", state="reserved", slot=True, item="n1"):
    row = dict(id=ident, scope=scope, item_id=item, priority="P2", created_at=10, role="worker",
               mode="fork", plan_version=7, state=state, host_id=None, slot=slot, usage=.05,
               artifact=None, rework=0, evidence=None, idle_proof=None, cleanup_proof=None)
    if state != "reserved":
        row["host_id"] = "host-1"
    if not slot:
        row["idle_proof"] = "released"
    return row


def candidate(name="n1"):
    return dict(item_id=name, priority="P2", created_at=10, approved=True, focused=True,
                dependencies_done=True, plan_version=7, usage=.05, role="worker", mode="fork")


class SqliteMigrationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_legacy_json_is_migrated_once_and_kept(self):
        path = self.root / "parallel.json"
        row = _lease("a")
        doc = _doc({"a": row}, version=7)
        path.write_text(json.dumps(doc), encoding="utf-8")
        store = WorkParallelStore(path)
        self.assertEqual("migrated", store.migrate_storage())
        self.assertTrue(sqlite_path_for(path).exists())
        self.assertEqual("already", store.migrate_storage())
        self.assertEqual(7, store.read()["version"])
        self.assertIn("a", store.read()["leases"])
        original = path.read_bytes()
        store.bind("a", "host-1", expected_version=7)
        self.assertEqual(original, path.read_bytes())
        self.assertEqual("running", WorkParallelStore(path).read()["leases"]["a"]["state"])

    def test_concurrent_first_run_imports_once(self):
        from threading import Barrier

        path = self.root / "parallel.json"
        doc = _doc({"a": _lease("a")}, version=7)
        path.write_text(json.dumps(doc), encoding="utf-8")
        barrier = Barrier(20)

        def launch(_):
            store = WorkParallelStore(path)
            barrier.wait(timeout=10)
            status = store.migrate_storage()
            self.assertEqual(doc, store.read())
            return status

        with ThreadPoolExecutor(max_workers=20) as pool:
            statuses = list(pool.map(launch, range(20)))
        self.assertEqual(1, statuses.count("migrated"))
        self.assertEqual(19, statuses.count("already"))

    def test_unreadable_json_is_left_untouched(self):
        path = self.root / "parallel.json"
        path.write_text('{"schema": 1, "schema": 2}', encoding="utf-8")
        store = WorkParallelStore(path)
        original = path.read_bytes()
        with self.assertRaises(WorkParallelStateUnavailable):
            store.migrate_storage()
        self.assertEqual(original, path.read_bytes())
        with self.assertRaises(WorkParallelStateUnavailable):
            store.read()
        path.write_text(json.dumps(_doc(version=7)), encoding="utf-8")
        self.assertEqual("migrated", store.migrate_storage())
        self.assertEqual(7, store.read()["version"])

    def test_a_new_workspace_starts_on_sqlite_after_migration(self):
        # The install/launch migration is what moves a workspace; once it has
        # run, a fresh workspace's writes go to SQLite and no JSON appears.
        path = self.root / "parallel.json"
        store = WorkParallelStore(path)
        self.assertEqual("created", store.migrate_storage())
        store.configure(dict(paused=True), capability_ready=True, expected_version=0)
        self.assertTrue(sqlite_path_for(path).exists())
        self.assertFalse(path.exists())
        self.assertTrue(store.read()["policy"]["paused"])


class SqliteStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "parallel.json"
        self.store = WorkParallelStore(self.path)
        self.store.migrate_storage()
        self.store.configure(dict(paused=True), capability_ready=True, expected_version=0)
        self.store.configure(dict(paused=False), capability_ready=True,
                             expected_version=self.store.read()["version"])

    def test_cas_conflict_is_reported_and_retry_succeeds(self):
        version = self.store.read()["version"]
        self.store.configure(dict(paused=True), capability_ready=True, expected_version=version)
        with self.assertRaises(WorkParallelConflict):
            self.store.configure(dict(paused=False), capability_ready=True, expected_version=version)
        self.store.configure(dict(paused=False), capability_ready=True,
                             expected_version=self.store.read()["version"])

    def test_reserve_then_bind_updates_only_that_row(self):
        reserved = self.store.reserve([candidate()], scope="scope",
                                      expected_version=self.store.read()["version"])
        ident = reserved[1]
        self.store.bind(ident, "host-1", expected_version=self.store.read()["version"])
        lease = self.store.read()["leases"][ident]
        self.assertEqual(("running", "host-1"), (lease["state"], lease["host_id"]))

    def test_concurrent_reservations_all_succeed_or_retry(self):
        self.store.configure(dict(priority_limits=dict(P1=5, P2=16, P3=1, P4=1, P5=1),
                                  launches_per_minute=60), capability_ready=True,
                             expected_version=self.store.read()["version"])
        # Each writer is its own session (the 10-20 session target).

        def reserve(index):
            for _ in range(40):
                try:
                    row = candidate()
                    row['priority'] = 'P1' if index < 4 else 'P2'
                    client = WorkParallelStore(self.path)
                    return client.reserve([row], scope=f"claude:session-{index}",
                                          expected_version=client.read()["version"])[1]
                except WorkParallelConflict:
                    continue
            raise AssertionError("reservation never committed")

        with ThreadPoolExecutor(max_workers=20) as pool:
            idents = list(pool.map(reserve, range(20)))
        self.assertEqual(20, len(set(idents)))

        def finish(pair):
            index, ident = pair
            client = WorkParallelStore(self.path)
            for action in (
                lambda version: client.bind(ident, f"fork-{index}", expected_version=version),
                lambda version: client.report_completion(ident, plan_version=7, artifact='a' * 64,
                                                         evidence='fixture result', expected_version=version),
            ):
                for _ in range(40):
                    try:
                        action(client.read()["version"])
                        break
                    except WorkParallelConflict:
                        continue
                else:
                    raise AssertionError('worker transition never committed')

        with ThreadPoolExecutor(max_workers=20) as pool:
            list(pool.map(finish, enumerate(idents)))
        leases = self.store.read()["leases"]
        self.assertEqual(20, len(leases))
        for index, ident in enumerate(idents):
            self.assertEqual((f"claude:session-{index}", f"fork-{index}", 'submitted'),
                             (leases[ident]['scope'], leases[ident]['host_id'], leases[ident]['state']))

    def test_binding_rejects_duplicate_native_identity_even_when_parked(self):
        scope = 'claude:main'
        _, first = self.store.reserve([candidate('n1')], scope=scope, expected_version=self.store.read()['version'])
        self.store.bind(first, 'fork-1', expected_version=self.store.read()['version'])
        self.store.report_question(first, plan_version=7, evidence='question', expected_version=self.store.read()['version'])
        self.assertFalse(self.store.read()['leases'][first]['slot'])
        _, second = self.store.reserve([candidate('n2')], scope=scope, expected_version=self.store.read()['version'])
        version = self.store.read()['version']
        with self.assertRaisesRegex(WorkParallelError, 'host already bound'):
            self.store.bind(second, 'fork-1', expected_version=version)
        self.assertEqual(version, self.store.read()['version'])
        self.store.bind(second, 'fork-2', expected_version=version)

    def test_board_reservation_preserves_main_takeover(self):
        scope = 'claude:main'
        _, ident = self.store.reserve([candidate()], scope=scope, expected_version=self.store.read()['version'])
        self.store.bind(ident, 'fork-1', expected_version=self.store.read()['version'])
        self.store.main_takeover(ident, proof='fixture takeover', expected_version=self.store.read()['version'])
        with self.assertRaisesRegex(WorkParallelError, 'no eligible candidate'):
            self.store.reserve([candidate()], scope=scope, expected_version=self.store.read()['version'])
        _, other = self.store.reserve([candidate('n2')], scope=scope, expected_version=self.store.read()['version'])
        self.assertNotEqual(ident, other)
        self.store.main_takeover_finish(ident, proof='finished', expected_version=self.store.read()['version'])
        _, replacement = self.store.reserve([candidate()], scope=scope, expected_version=self.store.read()['version'])
        self.assertNotEqual(ident, replacement)

    def test_retention_preserves_active_recent_and_takeover_rows(self):
        now = 4_000_000
        old = 1_000_000

        def fixture(doc):
            for ident, stamp, reason in (
                ('expired', old, 'handoff'), ('recent', now - 10, 'handoff'),
                ('taken', old, 'main_takeover'),
            ):
                row = _lease(ident, state='unreported', slot=False)
                row.update(usage=0, terminal=dict(reason=reason, observed_at=stamp, proof='fixture'))
                doc['leases'][ident] = row
            doc['leases']['active'] = _lease('active')

        backend = SqliteStateBackend(self.path)
        backend.change(fixture, self.store.read()['version'])
        self.assertEqual(1, self.store.expire_terminal_history(now=now, expected_version=self.store.read()['version']))
        self.assertEqual({'recent', 'taken', 'active'}, set(self.store.read()['leases']))



class SqliteBackendDoc(unittest.TestCase):
    def test_backend_rejects_a_version_mismatch(self):
        with TemporaryDirectory() as directory:
            backend = SqliteStateBackend(Path(directory) / "parallel.json")
            backend.migrate_from_json(lambda: _doc(version=0))
            with self.assertRaises(WorkParallelConflict):
                backend.change(lambda d: None, 99)


if __name__ == "__main__":
    unittest.main()
