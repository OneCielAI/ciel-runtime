"""Metadata-only observer at the existing routed-request lifecycle boundary."""
from contextlib import contextmanager
import os
import threading
import time
import weakref

from .tui_observation import ObservedResponseWriter, OBSERVED_RUNTIME_PATHS, observe_runtime_response
from .work_runtime_status import RuntimeStatusTracker, RuntimeStatusScope

_OBSERVERS_LOCK = threading.RLock()
_OBSERVERS: "weakref.WeakSet[WorkRuntimeObserver]" = weakref.WeakSet()


def _header_value(headers, name):
    if headers is None:
        return ""
    lowered = name.lower()
    getter = getattr(headers, "get", None)
    if callable(getter):
        raw = getter(name)
        if raw is None and lowered != name:
            raw = getter(lowered)
        if raw is None:
            items = getattr(headers, "items", None)
            if callable(items):
                for key, val in items():
                    if str(key).lower() == lowered:
                        raw = val
                        break
        if isinstance(raw, str):
            return raw.strip()
    return ""


def is_fork_request_in_flight(scope, agent_id):
    """True while any live router observer holds an in-flight /v1/messages request for this exact fork."""
    if not isinstance(scope, str) or not scope.startswith("claude:") or not isinstance(agent_id, str) or not agent_id.strip():
        return False
    session_id = scope.split(":", 1)[1].strip()
    if not session_id:
        return False
    key = (session_id, agent_id.strip())
    with _OBSERVERS_LOCK:
        observers = list(_OBSERVERS)
    for observer in observers:
        with observer.lock:
            if observer._fork_active.get(key, 0) > 0:
                return True
    return False


class WorkRuntimeObserver:
    def __init__(self):
        self.tracker = RuntimeStatusTracker()
        self.lock = threading.RLock()
        self.active = {}
        self._fork_active = {}
        with _OBSERVERS_LOCK:
            _OBSERVERS.add(self)

    @contextmanager
    def combined(self, handler, path, provider, model, body, binding, bus):
        with self.observe(handler, path, provider, model, body, binding):
            with observe_runtime_response(handler, path, provider, model, body, bus):
                yield

    @contextmanager
    def observe(self, handler, path, provider, model, body, binding):
        runtime = "claude" if path == "/v1/messages" else "codex"
        fork_key = None
        if path == "/v1/messages":
            agent_id = _header_value(getattr(handler, "headers", None), "x-claude-code-agent-id")
            session_id = _header_value(getattr(handler, "headers", None), "x-claude-code-session-id")
            if agent_id and session_id:
                fork_key = (session_id, agent_id)
                with self.lock:
                    self._fork_active[fork_key] = self._fork_active.get(fork_key, 0) + 1
        try:
            scope = binding.request_scope(runtime, handler.headers, body) if path in OBSERVED_RUNTIME_PATHS else None
            exact = RuntimeStatusScope.from_value(scope)
            if exact is None:
                yield
                return
            self.tracker.bind(exact)
            request_id = "work-" + str(os.getpid()) + "-" + str(time.time_ns())
            self.tracker.observe_request(exact, request_id, provider, model)
            row = {"request_id": request_id, "provider": provider, "model": model,
                   "source": "routed_request", "observed_at": time.time(), "scope": exact.payload()}
            with self.lock:
                self.active[request_id] = row
            original = handler.wfile
            writer = MetadataWriter(original)
            handler.wfile = writer
            failure = None
            try:
                yield
            except Exception as exc:
                failure = "timeout" if isinstance(exc, TimeoutError) else "transport"
                raise
            finally:
                try:
                    writer.finish()
                    status = getattr(handler, "_ciel_runtime_response_status", None)
                    if failure or writer.failed or (isinstance(status, int) and status >= 400):
                        category = failure or ("timeout" if status == 504 else "authentication" if status in (401, 403) else "http_error")
                        self.tracker.observe_failure(exact, request_id, category=category, status=status)
                    else:
                        self.tracker.observe_response(exact, request_id, provider=provider,
                                                      model=writer.response_model, status=status)
                finally:
                    handler.wfile = original
                    with self.lock:
                        self.active.pop(request_id, None)
        finally:
            if fork_key is not None:
                with self.lock:
                    remaining = self._fork_active.get(fork_key, 0) - 1
                    if remaining > 0:
                        self._fork_active[fork_key] = remaining
                    else:
                        self._fork_active.pop(fork_key, None)

    def snapshot(self, scope):
        exact = RuntimeStatusScope.from_value(scope)
        data = self.tracker.snapshot()
        if exact is None or data.get("scope") != exact.payload():
            return {"in_flight": [], "last_observed": None, "last_error": None,
                    "observation_status": "unavailable"}
        with self.lock:
            active = [{k: v for k, v in row.items() if k != "scope"} for row in self.active.values()
                      if row["scope"] == exact.payload()]
        return {"in_flight": active, "last_observed": data["last_response"],
                "last_error": data["last_error"], "observation_status": "observed"}


class MetadataWriter(ObservedResponseWriter):
    def __init__(self, target):
        super().__init__(target, None, request_id="", provider="", model="")
        self.response_model = None
        self.failed = False

    def _publish_payload(self, event_name, payload):
        kind = payload.get("type") or event_name
        candidate = payload.get("message") if kind == "message_start" else payload.get("response")
        if isinstance(candidate, dict) and isinstance(candidate.get("model"), str):
            self.response_model = candidate["model"][:256]
        if kind in ("error", "response.failed"):
            self.failed = True

    def _observe_json(self, payload):
        if not isinstance(payload, dict):
            return
        if isinstance(payload.get("model"), str):
            self.response_model = payload["model"][:256]
        if payload.get("error"):
            self.failed = True

    def _observe_body(self, data):
        # Bound an incomplete SSE line too; observation never affects forwarding.
        if len(self._sse_buffer) + len(data) > 2_000_000:
            self._sse_buffer.clear()
            return
        super()._observe_body(data)
