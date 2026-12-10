"""Every thread's Python stack when the router stops answering.

Celly's router (2026-12-10) stopped writing router.log for 1.5 to 5 minutes
several times while its listener still accepted connections (the launcher
logged ``router_lifetime_keep_alive reason=listener_reachable_health_busy``),
and main's Work tool calls waited minutes. Nothing recorded what the router's
threads were doing, so the cause could not be named. Two watches write every
thread's stack to the fault record (``fault_log``) during such a stall:

- ``hold``: a C-level timer (``faulthandler.dump_traceback_later``) that a
  watch thread re-arms every few seconds. It fires only when that thread could
  not run for the whole window, that is when one thread held the GIL (a long
  C call) or the process was held. The timer reads the stacks without the GIL.
- ``probe``: the router's own ``GET /health``. When the listener does not
  answer in time while Python threads still run, the request threads are
  waiting on something, and their stacks show what.

Each stall writes one dump with a dated line before or after it, and one
``router_stall`` line in router.log. Dumps stop once the record exceeds its
size bound; the log lines go on.
"""

from __future__ import annotations

import faulthandler
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

HOLD_SECONDS = 30.0
BEAT_SECONDS = 5.0
PROBE_EVERY_SECONDS = 15.0
PROBE_TIMEOUT_SECONDS = 20.0
MAX_RECORD_BYTES = 16 * 1024 * 1024


@dataclass
class RouterStallWatch:
    handle: Any
    probe: Callable[[float], bool] | None
    log: Callable[[str, str], None]
    hold_seconds: float = HOLD_SECONDS
    beat_seconds: float = BEAT_SECONDS
    probe_every_seconds: float = PROBE_EVERY_SECONDS
    probe_timeout_seconds: float = PROBE_TIMEOUT_SECONDS
    max_record_bytes: int = MAX_RECORD_BYTES
    clock: Callable[[], float] = time.monotonic
    _stop: threading.Event = field(default_factory=threading.Event)
    _write: threading.Lock = field(default_factory=threading.Lock)
    _threads: list[threading.Thread] = field(default_factory=list)

    def start(self) -> "RouterStallWatch":
        names = [("ca-router-stall-hold", self._hold_loop)]
        if self.probe is not None:
            names.append(("ca-router-stall-probe", self._probe_loop))
        for name, target in names:
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def stop(self) -> None:
        self._stop.set()
        try:
            faulthandler.cancel_dump_traceback_later()
        except Exception:
            pass

    def _room(self) -> bool:
        try:
            return os.fstat(self.handle.fileno()).st_size < self.max_record_bytes
        except (OSError, ValueError, AttributeError):
            return False

    def _line(self, text: str) -> None:
        with self._write:
            try:
                self.handle.write("\n" + text + "\n")
                self.handle.flush()
            except (OSError, ValueError):
                pass

    @staticmethod
    def _now() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S")

    def _hold_loop(self) -> None:
        while not self._stop.is_set():
            armed = self._room()
            if armed:
                try:
                    faulthandler.dump_traceback_later(self.hold_seconds, repeat=False, file=self.handle)
                except (OSError, ValueError, RuntimeError):
                    armed = False
            started = self.clock()
            if self._stop.wait(self.beat_seconds):
                break
            held = self.clock() - started
            if held >= self.hold_seconds:
                # The timer fired while this thread could not run: the stacks
                # just above this line were written during the stall.
                self._line(f"=== router_stall kind=hold ended={self._now()} held_seconds={held:.1f} "
                           f"stacks={'above' if armed else 'skipped (record full)'}")
                self.log("WARN", f"router_stall kind=hold held_seconds={held:.1f} "
                                 f"stacks={'router-fault.log' if armed else 'skipped_record_full'}")
        try:
            faulthandler.cancel_dump_traceback_later()
        except Exception:
            pass

    def _probe_loop(self) -> None:
        stalled_since: float | None = None
        while not self._stop.wait(self.probe_every_seconds):
            started = self.clock()
            try:
                answered = bool(self.probe(self.probe_timeout_seconds))
            except Exception:
                answered = False
            waited = self.clock() - started
            if not answered and stalled_since is None:
                stalled_since = started
                room = self._room()
                self._line(f"=== router_stall kind=probe at={self._now()} health_unanswered_seconds={waited:.1f} "
                           f"stacks={'below' if room else 'skipped (record full)'}")
                if room:
                    with self._write:
                        try:
                            faulthandler.dump_traceback(file=self.handle, all_threads=True)
                            self.handle.flush()
                        except (OSError, ValueError, RuntimeError):
                            pass
                self.log("WARN", f"router_stall kind=probe health_unanswered_seconds={waited:.1f} "
                                 f"stacks={'router-fault.log' if room else 'skipped_record_full'}")
            elif answered and stalled_since is not None:
                lasted = self.clock() - stalled_since
                stalled_since = None
                self._line(f"=== router_stall kind=probe recovered={self._now()} lasted_seconds={lasted:.1f}")
                self.log("INFO", f"router_stall_recovered kind=probe lasted_seconds={lasted:.1f}")


def start(handle: Any, probe: Callable[[float], bool] | None, log: Callable[[str, str], None],
          **options: Any) -> Callable[[], None]:
    """Start both watches on the fault record ``handle``; returns their stop."""
    if handle is None:
        return lambda: None
    return RouterStallWatch(handle, probe, log, **options).start().stop


__all__ = ["RouterStallWatch", "start"]
