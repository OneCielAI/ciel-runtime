"""Per-session gate re-check round record (formerly sessions/<scope>/gate-check.json)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import work_state_documents as documents

STORE = 'gate_check_rounds'


class GateCheckRecord:
    def __init__(self, state_dir: Path | str, scope: str) -> None:
        self.root = Path(state_dir)
        self.scope = scope
        self.legacy = self.root / 'sessions' / scope / 'gate-check.json'
        # The existing cross-process lock name is retained during the rollout.
        self.lock_path = self.legacy

    def read(self) -> dict[str, Any] | None:
        # The legacy reader treated an unreadable record as no previous round.
        value = documents.read(self.root, STORE, self.scope, self.legacy, tolerant=True)
        return value if isinstance(value, dict) else None

    def write(self, value: dict[str, Any]) -> None:
        documents.write(self.root, STORE, self.scope, self.legacy, value)


def migrate_storage(state_dir: Path | str, *, writers_quiesced: bool = False) -> dict[str, Any]:
    root = Path(state_dir)
    sources = [(path.parent.name, path) for path in sorted((root / 'sessions').glob('*/gate-check.json'))]
    return documents.migrate(root, STORE, sources, writers_quiesced=writers_quiesced)
