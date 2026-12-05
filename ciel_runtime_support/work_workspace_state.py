"""Device-scoped workspace ownership state, not Git worktrees or artifacts."""
from pathlib import Path
from . import work_state_documents as documents
from .work_sqlite_store import device_db_path, is_sqlite_authoritative, transaction, _decode, _encode
import time

STORE = 'workspace_ownership'


def enabled(path):
    return is_sqlite_authoritative(device_db_path(Path(path).parent.parent), STORE)


def read(path):
    path = Path(path)
    with transaction(device_db_path(path.parent.parent)) as db:
        row = db.execute('SELECT body FROM work_documents WHERE store_name=? AND scope_key=?',
                         (STORE, path.name)).fetchone()
        return _decode(row[0]) if row else None


def write(path, value):
    path = Path(path)
    with transaction(device_db_path(path.parent.parent), write=True) as db:
        db.execute('INSERT INTO work_documents VALUES(?,?,1,?,?) '
                   'ON CONFLICT(store_name,scope_key) DO UPDATE SET version=work_documents.version+1,'
                   'updated_at=excluded.updated_at,body=excluded.body WHERE work_documents.body!=excluded.body',
                   (STORE, path.name, time.time(), _encode(value)))


def exists(path):
    if enabled(path):
        return read(path) is not None
    return Path(path).exists()


def delete(path):
    path = Path(path)
    if not enabled(path):
        path.unlink(missing_ok=True)
        return
    with transaction(device_db_path(path.parent.parent), write=True) as db:
        db.execute('DELETE FROM work_documents WHERE store_name=? AND scope_key=?', (STORE, path.name))


def migrate_storage(config_dir, *, writers_quiesced=False):
    # Reuse the atomic document importer against the device DB without creating
    # a second database. Its implementation accepts a database filename below.
    root = Path(config_dir)
    paths = [path for path in sorted((root / 'work-parallel-workspaces').iterdir())
             if path.is_file() and not path.name.endswith(('.lock', '.tmp'))] if (root / 'work-parallel-workspaces').is_dir() else []
    return documents.migrate(root, STORE, [(path.name, path) for path in paths],
                             writers_quiesced=writers_quiesced, db_path=device_db_path(root))
