"""SQLite authority for workflow JSON state, excluding actual evidence files."""
from pathlib import Path

from . import work_state_documents as documents

STORE = 'workflow_state'


def location(path):
    path = Path(path).absolute()
    for parent in path.parents:
        if parent.parent.name == 'work-sessions':
            root = parent.parent.parent
            return root, path.relative_to(root / 'work-sessions').as_posix()
    # Standalone stores used by local library callers keep their existing JSON
    # behavior unless their exact scope has been explicitly migrated.
    return path.parent, path.name


def read(path, *, tolerant=False):
    root, scope = location(path)
    return documents.read(root, STORE, scope, Path(path), tolerant=tolerant)


def write(path, value):
    root, scope = location(path)
    documents.write(root, STORE, scope, Path(path), value)


def migrate_storage(root, *, writers_quiesced=False):
    root = Path(root)
    # Evidence copies are real artifacts addressed by their digest, not state.
    paths = sorted(path for path in (root / 'work-sessions').glob('*/workflow/**/*.json')
                   if 'evidence' not in path.relative_to(root / 'work-sessions').parts)
    sources = [(path.relative_to(root / 'work-sessions').as_posix(), path) for path in paths]
    return documents.migrate(root, STORE, sources, writers_quiesced=writers_quiesced)
