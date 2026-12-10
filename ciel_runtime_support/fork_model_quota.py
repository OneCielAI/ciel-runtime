"""A CielAiRouter model whose account reports its quota used up is replaced by
the session's own model until the quota resets.

Andy (G:\\ciel-walkie) 2026-12-10: the P4/P5 fork model ``_Walkie_P4-5`` is a
gateway alias of a model whose account had no quota left for 76 hours. The
gateway answered every request with an ordinary assistant message, no error
status and no tokens, whose only text was ``⚠ Individual quota reached. Please
upgrade your subscription to increase your limits. Resets in 76h11m15s.``
Claude Code took that as the fork's answer; the forks did no work and every Stop
hook and coordinator nudge got the same text again.

The router now recognizes that exact notice before anything reaches the client,
records the model as out of quota until the stated reset, and sends the same
request with the provider's configured model (the model the session itself
runs on). While the record holds, later requests for that model go to the
configured model at once. Requests for the configured model itself are not
screened: there is no other model to use, and the session's own turns keep
their first bytes unheld. For CielAiRouter the request options do not depend
on the model (only the ``anthropic`` provider removes per-model sampling
keys), so the same body is valid for the configured model.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import threading
import time
from typing import Any, Callable, ContextManager

PROVIDER = "cielairouter"
NOTICE_PREFIX = "Individual quota reached"
_NOTICE = re.compile(
    r"\A\s*(?:\u26a0\ufe0f?\s*)?Individual quota reached\.\s.{0,300}?Resets in "
    r"(?:(?P<h>\d+)h)?\s*(?:(?P<m>\d+)m)?\s*(?:(?P<s>\d+)s)?\.?\s*\Z",
    re.S,
)
PEEK_LIMIT_BYTES = 16384
# Without a readable reset time the model is set aside for this long.
DEFAULT_HOLD_SECONDS = 3600.0
MAX_HOLD_SECONDS = 14 * 24 * 3600.0


def notice_reset_seconds(text: str) -> float | None:
    """Seconds until the quota resets when ``text`` is exactly the notice."""
    match = _NOTICE.match(text or "")
    if not match:
        return None
    hours, minutes, seconds = (int(match.group(k) or 0) for k in ("h", "m", "s"))
    total = hours * 3600 + minutes * 60 + seconds
    return float(min(total, MAX_HOLD_SECONDS)) if total > 0 else DEFAULT_HOLD_SECONDS


class QuotaRegistry:
    """Models out of quota until a wall-clock time, per router process."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._until: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def mark(self, provider: str, model: str, seconds: float) -> float:
        until = self._clock() + max(1.0, float(seconds))
        with self._lock:
            self._until[(provider, model)] = until
        return until

    def until(self, provider: str, model: str) -> float | None:
        with self._lock:
            until = self._until.get((provider, model))
            if until is not None and until <= self._clock():
                del self._until[(provider, model)]
                return None
            return until

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            now = self._clock()
            return {f"{p}/{m}": t for (p, m), t in self._until.items() if t > now}


REGISTRY = QuotaRegistry()


def substitute(provider: str, fallback: str, body: Any, model: str,
               log: Callable[[str, str], Any], registry: QuotaRegistry = REGISTRY) -> tuple[Any, str]:
    """The request for a model still out of quota goes to the configured model."""
    target = str(fallback or "")
    if provider != PROVIDER or not isinstance(body, dict) or not target or target == model:
        return body, model
    until = registry.until(provider, model)
    if until is None:
        return body, model
    log("WARN", f"fork_model_quota_fallback provider={provider} model={model} fallback={target} "
                f"until={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(until))} reason=recorded")
    return {**body, "model": target}, target


class _Prefixed:
    """Bytes already read from a response, then the rest of that response."""

    def __init__(self, response: Any, prefix: bytes):
        self._response = response
        self._prefix = io.BytesIO(prefix)
        self.closed = False

    def __getattr__(self, name):
        return getattr(self._response, name)

    def read(self, size=-1):
        prefix = self._prefix.read(size)
        if size is None or size < 0:
            return prefix + self._response.read()
        return prefix + (self._response.read(size - len(prefix)) if len(prefix) < size else b"")

    def read1(self, size=-1):
        prefix = self._prefix.read(size)
        if prefix:
            return prefix
        reader = getattr(self._response, "read1", self._response.read)
        return reader(size)

    def readline(self, size=-1):
        prefix = self._prefix.readline(size)
        if prefix.endswith(b"\n") or (size is not None and size >= 0 and len(prefix) >= size):
            return prefix
        rest = self._response.readline() if size is None or size < 0 else self._response.readline(size - len(prefix))
        return prefix + rest

    def readinto(self, buffer):
        data = self.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def readinto1(self, buffer):
        data = self.read1(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def __iter__(self):
        return self

    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self._response.close()
            except Exception:  # noqa: BLE001 - closing a finished stream must not raise
                pass


def _frames(raw: bytes) -> tuple[list[dict[str, Any]], bool]:
    """Decoded SSE data objects of the complete frames; whether one did not decode."""
    text = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    frames = text.split(b"\n\n")
    out, broken = [], False
    for frame in frames[:-1]:
        data = [line[5:].strip() for line in frame.split(b"\n") if line.startswith(b"data:")]
        if not data:
            continue
        try:
            value = json.loads(b"\n".join(data).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            broken = True
            continue
        if isinstance(value, dict):
            out.append(value)
    return out, broken


def _verdict(raw: bytes, ended: bool) -> tuple[str, str]:
    """("notice"|"other"|"more", text) for the bytes read so far."""
    events, broken = _frames(raw)
    if broken:
        return "other", ""
    text = ""
    for event in events:
        kind = event.get("type")
        if kind == "content_block_start" and (event.get("content_block") or {}).get("type") != "text":
            return "other", ""
        if kind == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") != "text_delta":
                return "other", ""
            text += str(delta.get("text") or "")
        if kind == "error":
            return "other", ""
        if kind == "message_stop":
            return ("notice" if notice_reset_seconds(text) is not None else "other"), text
    shown = text.lstrip().lstrip("\u26a0\ufe0f").lstrip()
    if shown and not (NOTICE_PREFIX.startswith(shown) or shown.startswith(NOTICE_PREFIX)):
        return "other", ""
    if ended:
        return ("notice" if notice_reset_seconds(text) is not None else "other"), text
    return "more", text


def screen(response: Any, *, limit: int = PEEK_LIMIT_BYTES) -> tuple[Any, str | None]:
    """Read just enough of a streamed answer to tell whether it is the notice.

    Returns the response to relay (the bytes read are put back in front) and
    the notice text when the whole answer was exactly the notice. Reading stops
    at the first sign of anything else: a non-text block, other text, an error,
    or ``limit`` bytes.
    """
    held = bytearray()
    reader = getattr(response, "read1", response.read)
    while len(held) < limit:
        chunk = reader(min(4096, limit - len(held)))
        if not chunk:
            verdict, text = _verdict(bytes(held), True)
            return _Prefixed(response, bytes(held)), (text if verdict == "notice" else None)
        held.extend(chunk)
        verdict, text = _verdict(bytes(held), False)
        if verdict == "notice":
            return _Prefixed(response, bytes(held)), text
        if verdict == "other":
            break
    return _Prefixed(response, bytes(held)), None


def screened_open(open_request: Callable[[Any, str], Any], provider: str, body: Any, model: str, *,
                  fallback: str, stream: bool, log: Callable[[str, str], Any],
                  fallback_scope: Callable[[], ContextManager[Any]] = contextlib.nullcontext,
                  registry: QuotaRegistry = REGISTRY) -> Any:
    """Open a request; a quota notice from a substitutable model is retried once.

    ``open_request(body, model)`` opens the upstream request and returns the
    response. ``fallback`` is the upstream id of the provider's configured
    model. Only a streamed CielAiRouter answer for another model is screened:
    the configured model's own requests are opened and relayed as before, so
    a session's main turns never wait on the screen.

    The notice was an answer, so the first open's transient-retry operation is
    already committed; the configured model's open runs inside
    ``fallback_scope()``, a new operation of the same client request.
    """
    body, model = substitute(provider, fallback, body, model, log, registry)
    response = open_request(body, model)
    target = str(fallback or "")
    if provider != PROVIDER or not stream or not isinstance(body, dict) or not target or target == model:
        return response
    relay, notice = screen(response)
    if notice is None:
        return relay
    seconds = notice_reset_seconds(notice) or DEFAULT_HOLD_SECONDS
    until = registry.mark(provider, model, seconds)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(until))
    log("WARN", f"fork_model_quota_notice provider={provider} model={model} until={stamp} "
                f"action=fallback fallback={target}")
    relay.close()
    with fallback_scope():
        return open_request({**body, "model": target}, target)
