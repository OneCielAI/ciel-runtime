"""Router lifecycle and CLI entry points for Work ledger storage."""
import json
import sys
from pathlib import Path

from .work_parallel import WorkParallelStore
from .work_parallel_receipts import coordination_store
from .work_parallel_sqlite import sqlite_path_for


def cli_migrate(config_dir, *, unisolated) -> int:
    """Move this workspace's Work ledger JSON to SQLite (idempotent)."""
    if unisolated:
        print('ciel-runtimectl migrate-work-ledger: test isolation required', file=sys.stderr)
        return 1
    try:
        store = WorkParallelStore(Path(config_dir) / "work-parallel.json")
        status = store.migrate_storage()
        doc = store.read()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'ciel-runtimectl migrate-work-ledger: {exc}', file=sys.stderr)
        return 1
    print(json.dumps({"status": status, "leases": len(doc["leases"]), "version": doc["version"]}))
    return 0


def expire(config_dir, now: float) -> int:
    store = WorkParallelStore(Path(config_dir) / 'work-parallel.json')
    if not sqlite_path_for(store.path).exists():
        return 0
    receipts = coordination_store(store)
    receipts.expire_history(now=now, expected_version=receipts.read()['version'])
    return store.expire_terminal_history(now=now, expected_version=store.read()['version'])


def migrate_on_start(config_dir, router_log) -> None:
    """Move this workspace's Work ledger to SQLite before the router starts."""
    try:
        status = WorkParallelStore(Path(config_dir) / "work-parallel.json").migrate_storage()
        if status not in ("absent", "already"):
            router_log("INFO", f"work_ledger_migrated storage=sqlite status={status}")
    except (OSError, ValueError) as exc:
        router_log("ERROR", f"work_ledger_migration_failed error={type(exc).__name__}: {exc}")
