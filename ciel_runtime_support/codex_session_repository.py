"""Read-only repository for the Codex local resume index."""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ciel_runtime_support.codex_config import (
    codex_config_paths_for_launch,
    toml_scalar_without_comment,
    unquote_toml_string,
)


def codex_sqlite_home(
    passthrough: list[str] | None = None,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> Path:
    launch_env = env or os.environ
    launch_cwd = (cwd or Path.cwd()).resolve()
    configured: str | None = None
    for path in codex_config_paths_for_launch(
        passthrough or [], env=launch_env, cwd=launch_cwd
    ):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        table = ""
        for line in text.splitlines():
            stripped = toml_scalar_without_comment(line)
            if not stripped:
                continue
            table_match = re.fullmatch(r"\[(.+)\]", stripped)
            if table_match:
                table = table_match.group(1).strip()
                continue
            if table:
                continue
            match = re.match(r"sqlite_home\s*=\s*(.+)$", stripped)
            if match:
                configured = unquote_toml_string(match.group(1))
    raw = configured or str(launch_env.get("CODEX_SQLITE_HOME") or "").strip()
    if raw:
        path = Path(os.path.expandvars(raw)).expanduser()
        return path if path.is_absolute() else launch_cwd / path
    return Path(launch_env.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()


class CodexSessionRepository:
    def __init__(self, database: Path, log: Callable[[str, str], None]) -> None:
        self.database = database
        self.log = log

    def provider_for_thread(self, thread_id: str) -> str | None:
        if not thread_id or not self.database.is_file():
            return None
        uri = self.database.resolve().as_uri() + "?mode=ro"
        try:
            with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as connection:
                row = connection.execute(
                    "SELECT model_provider FROM threads WHERE id = ?", (thread_id,),
                ).fetchone()
        except (OSError, sqlite3.Error) as exc:
            self.log("WARN", f"codex_resume_provider_read_failed error={type(exc).__name__}")
            return None
        return str(row[0]) if row and row[0] else None

    def resumable(
        self,
        limit: int = 200,
        *,
        include_non_interactive: bool = False,
        cwd: Path | None = None,
    ) -> list[dict[str, Any]]:
        if not self.database.is_file():
            return []
        sources = ["cli", "vscode"]
        if include_non_interactive:
            sources.extend(["exec", "app-server"])
        placeholders = ", ".join("?" for _ in sources)
        where = f"archived = 0 AND source IN ({placeholders})"
        parameters: list[Any] = list(sources)
        if cwd is not None:
            normalized_cwd = str(cwd.resolve()).replace("\\", "/").rstrip("/")
            slash_cwd = "REPLACE(cwd, CHAR(92), '/')"
            portable_cwd = (
                f"CASE WHEN {slash_cwd} LIKE '//?/UNC/%' "
                f"THEN '//' || SUBSTR({slash_cwd}, 9) "
                f"WHEN {slash_cwd} LIKE '//?/%' THEN SUBSTR({slash_cwd}, 5) "
                f"ELSE {slash_cwd} END"
            )
            cwd_expression = f"RTRIM(({portable_cwd}), '/')"
            if os.name == "nt":
                cwd_expression = f"LOWER({cwd_expression})"
                normalized_cwd = normalized_cwd.lower()
            where += f" AND {cwd_expression} = ?"
            parameters.append(normalized_cwd)
        uri = self.database.resolve().as_uri() + "?mode=ro"
        try:
            with contextlib.closing(
                sqlite3.connect(uri, uri=True, timeout=1.0)
            ) as connection:
                connection.row_factory = sqlite3.Row
                rows = connection.execute(
                    f"""
                    SELECT id, title, first_user_message, cwd, model_provider,
                           COALESCE(NULLIF(updated_at_ms, 0), updated_at * 1000) AS activity_ms
                    FROM threads
                    WHERE {where}
                    ORDER BY COALESCE(NULLIF(recency_at_ms, 0),
                                      NULLIF(updated_at_ms, 0), updated_at * 1000) DESC
                    LIMIT ?
                    """,
                    (*parameters, max(1, min(1000, int(limit)))),
                ).fetchall()
        except (OSError, sqlite3.Error) as exc:
            self.log(
                "WARN",
                f"codex_resume_index_read_failed error={type(exc).__name__}: {exc}",
            )
            return []
        return [dict(row) for row in rows]
