"""Runtime log-level repository and rotating file logger."""

from __future__ import annotations

import os
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


LOG_LEVELS = {"SILENT": 0, "ERROR": 1, "WARN": 2, "INFO": 3, "DEBUG": 4, "TRACE": 5}
LOG_LEVEL_NAMES = {value: name for name, value in LOG_LEVELS.items()}


def normalize_log_level(value: str) -> str | None:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("log level is empty")
    upper = {
        "OFF": "SILENT",
        "NONE": "SILENT",
        "QUIET": "SILENT",
        "WARNING": "WARN",
        "WARNINGS": "WARN",
    }.get(raw.upper(), raw.upper())
    if upper in ("DEFAULT", "RESET", "UNSET", "AUTO"):
        return None
    if upper in LOG_LEVELS:
        return upper
    if upper.isdigit():
        return LOG_LEVEL_NAMES[max(0, min(5, int(upper)))]
    raise ValueError(f"unknown log level: {value}")


@dataclass(frozen=True, slots=True)
class LogLevelRepository:
    config_dir: Path
    path: Path
    cache: dict[str, Any]
    default_level: int
    environ: dict[str, str]
    # User requirement 2026-12-18: every setting is independent per workspace.
    # ``path`` is this workspace's file; the global file is only read while a
    # workspace has never set its own level. DEFAULT in the workspace file is
    # an explicit reset that does not fall back to the global file.
    fallback_path: Path | None = None

    def _effective_path(self) -> Path | None:
        if self.path.exists():
            return self.path
        if self.fallback_path is not None and self.fallback_path.exists():
            return self.fallback_path
        return None

    def current(self) -> int:
        now = time.time()
        if self.cache["value"] is not None and now - float(self.cache["checked_at"]) < 1.0:
            return int(self.cache["value"])
        level = self._file_level(now)
        if level is None:
            value = self.environ.get("CIEL_RUNTIME_LOG_LEVEL", "").strip().upper()
            if value in LOG_LEVELS:
                level = LOG_LEVELS[value]
            elif value.isdigit():
                level = max(0, min(5, int(value)))
        if level is None:
            level = self.default_level
        self.cache.update(value=level, checked_at=now)
        return level

    def _file_level(self, now: float) -> int | None:
        try:
            path = self._effective_path()
            if path is None:
                return None
            modified = (str(path), path.stat().st_mtime) if path != self.path else path.stat().st_mtime
            if self.cache["value"] is not None and modified == self.cache["file_mtime"]:
                self.cache["checked_at"] = now
                return int(self.cache["value"])
            text = path.read_text(encoding="utf-8").strip().upper()
            self.cache["file_mtime"] = modified
            if text == "DEFAULT":
                return None
            if text in LOG_LEVELS:
                return LOG_LEVELS[text]
            if text.isdigit():
                return max(0, min(5, int(text)))
        except Exception:
            pass
        return None

    def cached_allows(self, threshold: int) -> bool:
        """Level check from memory only; unknown or stale caches allow.

        Request threads use this before queueing a line. The writer still
        makes the authoritative ``current()`` check, which refreshes the cache.
        """
        value = self.cache.get("value")
        if value is None or time.time() - float(self.cache.get("checked_at") or 0.0) >= 1.0:
            return threshold > 0
        return 0 < threshold <= int(value)

    def reset_cache(self) -> None:
        self.cache.update(value=None, checked_at=0.0, file_mtime=0.0)

    def name(self, value: int | None = None) -> str:
        effective = self.current() if value is None else value
        return str(LOG_LEVEL_NAMES.get(int(effective), effective))

    def source(self) -> str:
        path = self._effective_path()
        if path is not None:
            try:
                explicit_default = path.read_text(encoding="utf-8").strip().upper() == "DEFAULT"
            except OSError:
                explicit_default = False
            if not explicit_default:
                return "file" if path == self.path else "global file"
        if self.environ.get("CIEL_RUNTIME_LOG_LEVEL", "").strip():
            return "env"
        return "default"

    def status(self) -> str:
        return f"{self.name()} ({self.source()})"

    def set(self, value: str) -> list[str]:
        try:
            level = normalize_log_level(value)
        except ValueError as error:
            return [f"{error}. Known levels: {', '.join(LOG_LEVELS)}, DEFAULT."]
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if level is None:
            if self.fallback_path is not None and self.fallback_path.exists():
                # Keep this workspace on the default instead of the global seed.
                self.path.write_text("DEFAULT\n", encoding="utf-8")
            else:
                try:
                    self.path.unlink()
                except FileNotFoundError:
                    pass
            self.reset_cache()
            return [f"Log level reset to {self.status()}."]
        self.path.write_text(level + "\n", encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except Exception:
            pass
        self.reset_cache()
        return [f"Log level set to {level}."]


@dataclass(frozen=True, slots=True)
class LogLevelApi:
    """Explicit compatibility adapter for a late-bound log repository."""

    repository_factory: Callable[[], LogLevelRepository]

    def current(self) -> int:
        return self.repository_factory().current()

    def reset_cache(self) -> None:
        self.repository_factory().reset_cache()

    def name(self, value: int | None = None) -> str:
        return self.repository_factory().name(value)

    def source(self) -> str:
        return self.repository_factory().source()

    def status(self) -> str:
        return self.repository_factory().status()

    def set(self, value: str) -> list[str]:
        return self.repository_factory().set(value)


class RouterLogDispatcher:
    """Keep filesystem IO off HTTP threads; serialize writes and rotation.

    Only the serving process enables this dispatcher. CLI commands retain
    synchronous logging. Queue entries capture the logger and occurrence time,
    so delayed writes neither change paths nor pretend to be new events.
    """

    # Celly's busiest minute wrote 954 lines; its longest recorded G: IO took
    # 368 s. This bound holds about an hour of that rate in memory; lines past
    # it are counted and the count is written once the device answers again.
    MAX_PENDING = 50_000

    def __init__(self, max_pending: int = MAX_PENDING) -> None:
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max_pending)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._enabled = False
        self._dropped = 0

    def start(self) -> None:
        with self._lock:
            if self._enabled:
                return
            self._thread = threading.Thread(target=self._run, name="ca-router-log-writer", daemon=True)
            self._thread.start()
            self._enabled = True

    def write(self, logger: RouterFileLogger, level: str, message: str) -> None:
        with self._lock:
            enabled = self._enabled
        if not enabled:
            logger.write(level, message)
            return
        if not logger.levels.cached_allows(LOG_LEVELS.get(level, 0)):
            return
        try:
            self._queue.put_nowait((logger, level, message, time.strftime("%Y-%m-%dT%H:%M:%S")))
        except queue.Full:
            with self._lock:
                self._dropped += 1

    def flush(self, timeout: float = 2.0) -> bool:
        """Wait for prior records without hanging shutdown on stalled storage."""
        with self._lock:
            if not self._enabled:
                return True
        barrier = threading.Event()
        try:
            self._queue.put(barrier, timeout=timeout)
        except queue.Full:
            return False
        return barrier.wait(timeout)

    def _run(self) -> None:
        while True:
            entry = self._queue.get()
            if isinstance(entry, threading.Event):
                entry.set()
                continue
            logger, level, message, stamp = entry
            try:
                logger.write(level, message, timestamp=stamp)
                with self._lock:
                    dropped, self._dropped = self._dropped, 0
                if dropped:
                    logger.write("WARN", f"router_log_dropped lines={dropped} reason=writer_backlog_full "
                                         f"max_pending={self._queue.maxsize}")
            except Exception:
                # A malformed record must not permanently stop later logging.
                pass


_ROTATE_FAIL_COOLDOWN_SECONDS = 30.0
_ROTATE_FAIL_UNTIL: dict[str, float] = {}


@dataclass(frozen=True, slots=True)
class RouterFileLogger:
    config_dir: Path
    path: Path
    max_bytes: int
    levels: LogLevelRepository

    def write(self, level: str, message: str, *, timestamp: str | None = None) -> None:
        threshold = LOG_LEVELS.get(level, 0)
        if threshold <= 0 or threshold > self.levels.current():
            return
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            self._rotate_if_needed()
            stamp = timestamp or time.strftime("%Y-%m-%dT%H:%M:%S")
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp} [{level}] {message}\n")
        except Exception:
            pass

    def _rotate_if_needed(self) -> None:
        """Rotate over the cap; keep the line when rotation is impossible.

        ``Path.replace`` fails on Windows while another process holds either
        file open, and swallowing that used to drop every later line: on
        2026-09-22 instance 9469 went silent at 1,000,046 bytes for hours,
        exactly while the evidence was needed.  A failed rotation now leaves
        the file in place so the record survives, and backs off briefly so a
        locked file does not trigger failing ``replace`` syscalls on every line.
        """
        key = os.path.normcase(str(self.path))
        now = time.monotonic()
        if now < _ROTATE_FAIL_UNTIL.get(key, 0.0):
            return
        try:
            if not self.path.exists() or self.path.stat().st_size <= self.max_bytes:
                return
        except OSError:
            return
        try:
            self.path.replace(self.path.with_suffix(".log.1"))
            _ROTATE_FAIL_UNTIL.pop(key, None)
            return
        except OSError:
            pass
        try:
            self.path.replace(self.path.with_name(f"{self.path.name}.{int(time.time())}.1"))
            _ROTATE_FAIL_UNTIL.pop(key, None)
        except OSError:
            _ROTATE_FAIL_UNTIL[key] = now + _ROTATE_FAIL_COOLDOWN_SECONDS
            return
