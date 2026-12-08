"""Select an isolated router port for the current working directory."""

from __future__ import annotations

import concurrent.futures
import ctypes
import json
import os
import socket
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping


def workspace_identity(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return os.path.normcase(str(Path(text).resolve(strict=False)))
    except Exception:
        return os.path.normcase(text)


def workspace_digest(value: Any) -> str:
    import hashlib

    return hashlib.sha256(
        workspace_identity(value).encode("utf-8", errors="replace")
    ).hexdigest()[:12]


def probe_router_health(port: int, timeout: float = 0.15) -> dict[str, Any] | None:
    # An exclusive bind proves there is no listener to answer HTTP. Avoid the
    # full Windows loopback timeout on every closed port in the scan range.
    if port_is_free(port):
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
        return payload if isinstance(payload, dict) and payload.get("ok") is True else None
    except Exception:
        return None


def port_is_free(port: int) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _probe_router_ports(
    ports: list[int], health: Callable[[int], dict[str, Any] | None]
) -> dict[int, dict[str, Any] | None]:
    """Probe a bounded port set concurrently and preserve input order."""

    def probe(port: int) -> dict[str, Any] | None:
        try:
            return health(port)
        except Exception:
            # A failed probe is not proof that the port has no listener. Keep
            # it occupied for this selection instead of failing the whole scan.
            return {}

    if not ports:
        return {}
    workers = min(ROUTER_HEALTH_PROBE_WORKERS, len(ports))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        observed = list(pool.map(probe, ports))
    return dict(zip(ports, observed))


# Every workspace keeps its registry reservation between launches, so the
# range fills with reservations rather than live routers: on 2026-09-23 all 32
# ports (9464-9495) were reserved while only 6 were listening, and a new
# workspace could not start.
ROUTER_PORT_SCAN_SIZE = 50
ROUTER_HEALTH_PROBE_WORKERS = 4
ROUTER_LAUNCH_LEASE_SECONDS = 30.0
# Set by a launcher for the one child that continues its launch (the Windows
# self-update restart); the value is the launcher's PID.
LAUNCH_LEASE_HANDOFF_ENV = "CIEL_RUNTIME_LAUNCH_LEASE_HANDOFF"


def _process_identity(pid: int) -> str | None:
    """Return a live creation token, empty for dead, or None for unknown.

    Do not use pid_is_running's false result here: inspection failures must
    preserve reservations, rather than look like a verified dead process.
    """

    if pid <= 0:
        return None
    if os.name == "nt":
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.GetProcessTimes.argtypes = (ctypes.c_void_p,) + (ctypes.POINTER(ctypes.c_ulonglong),) * 4
            kernel32.GetProcessTimes.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                error = ctypes.get_last_error()
                return "" if error in (2, 3, 87) else None
            try:
                times = [ctypes.c_ulonglong() for _ in range(4)]
                if not kernel32.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
                    return None
                return "" if times[1].value else str(times[0].value)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    try:
        # The command in parentheses may itself contain spaces or parentheses.
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="ascii").rsplit(")", 1)[1].split()
        return fields[19]
    except FileNotFoundError:
        if Path("/proc/self/stat").exists():
            return ""
    except (OSError, ValueError, IndexError):
        pass
    return None


def _launch_record(target: str, port: int, reservation: str = "auto") -> dict[str, Any]:
    pid = os.getpid()
    return {
        "workspace": target,
        "port": port,
        "reservation": reservation,
        "launch_lease": {
            "pid": pid,
            "identity": _process_identity(pid),
            "expires_at": time.time() + ROUTER_LAUNCH_LEASE_SECONDS,
        },
    }


def _inactive_reservation(record: dict[str, Any], registry_path: Path) -> bool:
    """Prove inactivity without modifying instance files or processes."""

    if record.get("reservation", "auto") != "auto":
        return False
    workspace = workspace_identity(record.get("workspace"))
    if not workspace:
        return False
    try:
        lease = record.get("launch_lease")
        if lease is not None:
            if not isinstance(lease, dict):
                return False
            # A live/reused/unknown PID remains protected even after expiry.
            if _process_identity(int(lease["pid"])) != "":
                return False
            expires = float(lease["expires_at"])
            if not 0 < expires <= time.time():
                return False
        # Keep all recorded live owners, including PIDs reused by other
        # processes. Legacy instance files only carry PIDs, not birth tokens.
        if "owner_pid" in record and _process_identity(int(record["owner_pid"])) != "":
            return False
        root = registry_path.parent / "router-instances"
        instance = root / f"{int(record['port'])}-{workspace_digest(workspace)}"
        if instance.exists() and not instance.is_dir():
            return False
        pid_path = instance / "router.pid"
        if pid_path.exists() and _process_identity(int(pid_path.read_text().strip())) != "":
            return False
        clients = instance / "router-clients"
        if clients.exists():
            for path in clients.iterdir():
                if path.suffix != ".json":
                    continue
                client = json.loads(path.read_text(encoding="utf-8"))
                if _process_identity(int(client["pid"])) != "":
                    return False
        # stat, unlike exists(), keeps permission/IO failures explicit.
        for path in (root, instance, pid_path, clients):
            try:
                path.stat()
            except FileNotFoundError:
                pass
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def select_workspace_router_port(
    base_port: int,
    workspace: Path,
    environ: Mapping[str, str],
    *,
    health: Callable[[int], dict[str, Any] | None] = probe_router_health,
    available: Callable[[int], bool] = port_is_free,
    scan_size: int = ROUTER_PORT_SCAN_SIZE,
    registry_path: Path | None = None,
) -> int:
    """Select one stable, isolated port for a workspace.

    A complete health scan happens before any free port is accepted.  This is
    important when a lower port becomes free while this workspace's router is
    still alive on a later port.  An optional registry also reserves the port
    between launches and closes the race where two workspaces start together.
    """

    explicit_port = bool(str(environ.get("CIEL_RUNTIME_ROUTER_PORT") or "").strip())
    target = workspace_identity(
        environ.get("CIEL_RUNTIME_LAUNCH_CWD") or workspace
    )
    if registry_path is None:
        if explicit_port:
            return base_port
        maximum = min(65535, base_port + max(1, scan_size) - 1)
        ports = list(range(base_port, maximum + 1))
        observed_ports = _probe_router_ports(ports, health)
        return _select_port(
            base_port, target, observed_ports.get, available, scan_size, set()
        )

    registry_path = Path(registry_path)
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = registry_path.with_suffix(registry_path.suffix + ".lock")
    deadline = time.monotonic() + 8.0
    lock_fd: int | None = None
    while lock_fd is None:
        try:
            lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(lock_fd, json.dumps({"pid": os.getpid(), "identity": _process_identity(os.getpid())}).encode("ascii"))
        except FileExistsError:
            try:
                # A confirmed dead owner cannot finish initialization or
                # release its lock. Waiting 30s while admission times out at
                # 8s made immediate relaunch after a crash fail repeatedly.
                observed = lock_path.stat()
                owner = json.loads(lock_path.read_text(encoding="ascii"))
                lock_pid = int(owner.get("pid")) if isinstance(owner, dict) else int(owner)
                birth = owner.get("identity") if isinstance(owner, dict) else None
                current_birth = _process_identity(lock_pid)
                stale = lock_pid != os.getpid() and (
                    current_birth == "" or (bool(birth) and bool(current_birth) and birth != current_birth)
                )
                current = lock_path.stat()
                stale = stale and (observed.st_ino, observed.st_mtime_ns, observed.st_size) == (
                    current.st_ino, current.st_mtime_ns, current.st_size)
            except (OSError, ValueError, TypeError):
                stale = False
            if stale:
                try:
                    lock_path.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise RuntimeError(f"timed out locking workspace router registry: {registry_path}")
            time.sleep(0.05)
    try:
        registry = _load_registry(registry_path)
        records = registry.setdefault("workspaces", {})
        key = workspace_digest(target)
        if explicit_port:
            _claim_explicit_port(
                base_port,
                target,
                key,
                records,
                registry_path,
                registry,
                health,
                available,
                environ,
            )
            return base_port
        # Probe our mapped port first, then scan the whole bounded range. The
        # complete scan still happens before accepting an offline mapping: a
        # live same-workspace router may have moved to another port.
        maximum = min(65535, base_port + max(1, scan_size) - 1)
        own_record = records.get(key)
        mapped_port = _record_port(own_record)
        ports = list(range(base_port, maximum + 1))
        observed_ports: dict[int, dict[str, Any] | None] = {}
        if mapped_port:
            try:
                observed_ports[mapped_port] = health(mapped_port)
            except Exception:
                observed_ports[mapped_port] = {}
        remaining = [port for port in ports if port != mapped_port]
        observed_ports.update(_probe_router_ports(remaining, health))
        for port, observed in observed_ports.items():
            if isinstance(observed, dict) and workspace_identity(observed.get("workspace")) == target:
                if port == mapped_port and _lease_handed_off_by_parent(own_record, environ):
                    records[key] = _launch_record(target, port, own_record.get("reservation", "auto"))
                    _save_registry(registry_path, registry)
                elif port != mapped_port:
                    records[key] = {"workspace": target, "port": port, "reservation": "auto"}
                    _save_registry(registry_path, registry)
                return port

        if mapped_port and _lease_handed_off_by_parent(own_record, environ):
            records[key] = _launch_record(target, mapped_port, own_record.get("reservation", "auto"))
            _save_registry(registry_path, registry)
            return mapped_port

        if mapped_port and _lease_held_by_parent(own_record):
            return mapped_port

        if mapped_port and observed_ports[mapped_port] is None and available(mapped_port):
            _check_own_launch_lease(own_record)
            reservation = own_record.get("reservation", "auto")
            records[key] = _launch_record(target, mapped_port, reservation)
            _save_registry(registry_path, registry)
            return mapped_port

        reserved = {
            _record_port(record)
            for record_key, record in records.items()
            if record_key != key
        }
        try:
            selected = _select_port(
                base_port, target, observed_ports.get, available, scan_size, reserved
            )
        except RuntimeError:
            selected = 0
            for port in range(base_port, maximum + 1):
                owners = [record for record in records.values() if _record_port(record) == port]
                if not owners or observed_ports[port] is not None or not available(port):
                    continue
                if (
                    all(_inactive_reservation(record, registry_path) for record in owners)
                    and health(port) is None
                    and available(port)
                ):
                    selected = port
                    break
            if not selected:
                raise
            for record_key in list(records):
                if _record_port(records[record_key]) == selected:
                    del records[record_key]
        records[key] = _launch_record(target, selected)
        _save_registry(registry_path, registry)
        return selected
    finally:
        try:
            if lock_fd is not None:
                os.close(lock_fd)
        finally:
            for attempt in range(20):
                try:
                    lock_path.unlink(missing_ok=True)
                    break
                except PermissionError:
                    # Windows readers inspecting the owner briefly deny delete.
                    # Silently abandoning a live-PID sidecar strands all launches.
                    if attempt == 19:
                        raise
                    time.sleep(0.01)


# ciel_runtime.py commands that neither launch nor serve a router. 2026-11-13:
# `ciel-runtimectl work set`, run 8 s after a menu started in the same
# workspace, died at import with "launch already reserved", because
# runtime_paths selected the port through the launch path below. These commands
# resolve the port read-only instead. Every other invocation, unknown ones
# included, keeps select_workspace_router_port and its lease.
LEASE_FREE_COMMANDS = frozenset((
    "work", "session-api-key", "status", "version", "env", "stop", "restart-session", "restart-router",
    "migrate-work-ledger", "router-registry",
))
CLI_ENTRYPOINT = "ciel_runtime.py"


def takes_launch_lease(argv: Any) -> bool:
    """False only for ``ciel_runtime.py <lease-free command> ...``."""

    arguments = [str(value) for value in (argv or [])]
    if len(arguments) < 2 or Path(arguments[0]).name.lower() != CLI_ENTRYPOINT:
        return True
    return arguments[1] not in LEASE_FREE_COMMANDS


def resolve_workspace_router_port(
    base_port: int,
    workspace: Path,
    environ: Mapping[str, str],
    *,
    health: Callable[[int], dict[str, Any] | None] = probe_router_health,
    available: Callable[[int], bool] = port_is_free,
    scan_size: int = ROUTER_PORT_SCAN_SIZE,
    registry_path: Path | None = None,
) -> int:
    """The port this workspace's router uses, read-only and lease-free.

    For commands that neither launch nor serve a router: a live router of this
    workspace (the same bounded /health scan) wins, then the workspace's
    registry mapping (also the port a starting launch has reserved), then the
    port a launch would pick now. The registry, its lock and the startup lease
    are never checked or written, so a launch in progress is neither blocked
    nor changed; the two-router protection stays on the launch path.
    """

    if str(environ.get("CIEL_RUNTIME_ROUTER_PORT") or "").strip():
        return base_port
    target = workspace_identity(environ.get("CIEL_RUNTIME_LAUNCH_CWD") or workspace)
    records: dict[str, Any] = {}
    if registry_path is not None:
        for attempt in range(5):
            # Writers replace the file atomically; on Windows a read that meets
            # the replace is denied briefly, so it is retried, never locked.
            try:
                payload = json.loads(Path(registry_path).read_text(encoding="utf-8"))
                records = payload.get("workspaces") if isinstance(payload, dict) else {}
                records = records if isinstance(records, dict) else {}
                break
            except FileNotFoundError:
                break
            except (OSError, ValueError):
                time.sleep(0.02 * (attempt + 1))
    key = workspace_digest(target)
    mapped_port = _record_port(records.get(key))
    maximum = min(65535, base_port + max(1, scan_size) - 1)
    observed: dict[int, dict[str, Any] | None] = {}
    if mapped_port:
        try:
            observed[mapped_port] = health(mapped_port)
        except Exception:
            observed[mapped_port] = {}
    observed.update(_probe_router_ports([port for port in range(base_port, maximum + 1) if port != mapped_port],
                                        health))
    for port, row in observed.items():
        if isinstance(row, dict) and workspace_identity(row.get("workspace")) == target:
            return port
    if mapped_port:
        return mapped_port
    reserved = {_record_port(record) for record_key, record in records.items() if record_key != key}
    try:
        return _select_port(base_port, target, observed.get, available, scan_size, reserved)
    except RuntimeError:
        return base_port


def release_workspace_router_launch_lease(
    workspace: Path,
    environ: Mapping[str, str],
    *,
    registry_path: Path,
) -> bool:
    """Compatibility adapter for runtime_paths while launch assembly migrates."""

    return release_own_launch_lease(
        registry_path, environ.get("CIEL_RUNTIME_LAUNCH_CWD") or workspace
    )


def release_own_launch_lease(registry_path: Path, workspace: Any) -> bool:
    """Release only this process's lease, keeping its stable port reservation."""

    target = workspace_identity(workspace)
    pid = os.getpid()
    identity = _process_identity(pid)
    if not target or not identity:
        return False
    registry_path = Path(registry_path)
    lock_path = registry_path.with_suffix(registry_path.suffix + ".lock")
    deadline = time.monotonic() + 8.0
    lock_fd: int | None = None
    while lock_fd is None:
        try:
            lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(lock_fd, json.dumps({"pid": pid, "identity": identity}).encode("ascii"))
        except FileExistsError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
    try:
        registry = _load_registry(registry_path)
        record = registry.get("workspaces", {}).get(workspace_digest(target))
        lease = record.get("launch_lease") if isinstance(record, dict) else None
        if not isinstance(lease, dict):
            return False
        try:
            owned = int(lease["pid"]) == pid and lease.get("identity") == identity
        except (TypeError, ValueError, KeyError):
            return False
        if not owned:
            return False
        del record["launch_lease"]
        _save_registry(registry_path, registry)
        return True
    finally:
        try:
            if lock_fd is not None:
                os.close(lock_fd)
        finally:
            for attempt in range(20):
                try:
                    lock_path.unlink(missing_ok=True)
                    break
                except PermissionError:
                    if attempt == 19:
                        raise
                    time.sleep(0.01)


def _record_port(record: Any) -> int:
    try:
        port = int(record.get("port") or 0) if isinstance(record, dict) else 0
        return port if 1 <= port <= 65535 else 0
    except (TypeError, ValueError):
        return 0


def _lease_held_by_parent(record: Any) -> bool:
    """Return whether the live launch lease belongs to this process's parent.

    The menu takes the lease when it starts, before any router exists, and
    then runs helpers such as `cli backup create` that import runtime_paths.
    Menu backups on Regina (2026-10-24 20:48 and 10-25 02:02 UTC) failed
    against their own parent's lease. A direct child belongs to the same
    launch: it reuses the port and leaves the parent's lease untouched.
    """

    lease = record.get("launch_lease") if isinstance(record, dict) else None
    if not isinstance(lease, dict):
        return False
    try:
        pid = int(lease["pid"])
        identity = lease.get("identity")
        return bool(identity) and pid == os.getppid() and _process_identity(pid) == identity
    except (TypeError, ValueError, KeyError):
        return False


def _lease_handed_off_by_parent(record: Any, environ: Mapping[str, str]) -> bool:
    """Return whether the live parent explicitly handed its launch to us.

    On Windows the self-update restart runs the new version as a child and
    waits for it, so the updater stays alive holding the lease. Sharing it
    like a helper left the lease with the updater, and the restarted
    launcher's own helpers and managed router (the updater's grandchildren)
    then failed with "launch already reserved". Only a parent that names
    itself in the handoff marker transfers its lease.
    """

    if not _lease_held_by_parent(record):
        return False
    try:
        marker = int(str(environ.get(LAUNCH_LEASE_HANDOFF_ENV) or "").strip())
        return marker == int(record["launch_lease"]["pid"])
    except (TypeError, ValueError, KeyError):
        return False


def _check_own_launch_lease(record: dict[str, Any]) -> None:
    lease = record.get("launch_lease")
    if lease is None:
        return
    holder = "another or unknown process"
    try:
        pid = int(lease["pid"])
        holder = f"another or unknown process (pid {pid})"
        current = _process_identity(pid)
        if pid == os.getpid() and current and current == lease.get("identity"):
            return
        expires_at = float(lease["expires_at"])
        # A verified-dead owner cannot still be launching, even if its short
        # lease had not elapsed when the process disappeared.
        if current == "":
            return
        # A launch lease is a short startup mutex, not ownership of every
        # long-running helper. Once its deadline passes, a live backup/helper
        # cannot still be "starting" the router and must not block a new CLI.
        # The stable port mapping and /health scan still prevent two routers.
        if 0 < expires_at <= time.time():
            return
    except (TypeError, ValueError, KeyError):
        pass
    workspace = workspace_identity(record.get("workspace")) or "this workspace"
    raise RuntimeError(
        f"workspace router launch already reserved by {holder} for {workspace}: "
        "another Ciel Runtime launch of this workspace is still starting or running. "
        "Wait for it to finish or close it, then retry; nothing was stopped."
    )


def _select_port(
    base_port: int,
    target: str,
    health: Callable[[int], dict[str, Any] | None],
    available: Callable[[int], bool],
    scan_size: int,
    reserved: set[int],
) -> int:
    free_ports: list[int] = []
    unknown_base_health = False
    maximum = min(65535, base_port + max(1, scan_size) - 1)
    for port in range(base_port, maximum + 1):
        observed = health(port)
        if observed is not None:
            running_workspace = workspace_identity(observed.get("workspace"))
            if running_workspace and running_workspace == target:
                return port
            if port == base_port and not running_workspace:
                unknown_base_health = True
            continue
        if port not in reserved and available(port):
            free_ports.append(port)
    for port in free_ports:
        if port != base_port or not unknown_base_health:
            return port
    raise RuntimeError(
        f"no free ciel-runtime router port found in {base_port}-{maximum}"
    )


def _claim_explicit_port(
    port: int,
    target: str,
    key: str,
    records: dict[str, Any],
    registry_path: Path,
    registry: dict[str, Any],
    health: Callable[[int], dict[str, Any] | None],
    available: Callable[[int], bool],
    environ: Mapping[str, str],
) -> None:
    for record_key, record in records.items():
        if record_key == key or not isinstance(record, dict):
            continue
        try:
            reserved_port = int(record.get("port") or 0)
        except (TypeError, ValueError):
            continue
        if reserved_port == port:
            owner = workspace_identity(record.get("workspace")) or record_key
            raise RuntimeError(
                f"ciel-runtime port {port} is reserved by workspace {owner}; "
                f"choose a different CIEL_RUNTIME_ROUTER_PORT for {target}"
            )
    observed = health(port)
    if observed is not None:
        running_workspace = workspace_identity(observed.get("workspace"))
        if running_workspace != target:
            owner = running_workspace or "an unidentified local service"
            raise RuntimeError(
                f"ciel-runtime port {port} is already used by {owner}; "
                f"choose a different CIEL_RUNTIME_ROUTER_PORT for {target}"
            )
    elif not available(port):
        raise RuntimeError(
            f"ciel-runtime port {port} is already used by another local service; "
            f"choose a different CIEL_RUNTIME_ROUTER_PORT for {target}"
        )
    own_record = records.get(key)
    # The router child inherits an explicit endpoint from its launcher. It
    # must neither turn that automatic claim into an explicit one nor steal
    # the launcher's lease while it imports runtime_paths.
    inherited = False
    handed_off = False
    if isinstance(own_record, dict) and _record_port(own_record) == port:
        lease = own_record.get("launch_lease")
        if isinstance(lease, dict):
            try:
                owner_pid = int(environ.get("CIEL_RUNTIME_ROUTER_OWNER_PID") or 0)
                inherited = (
                    environ.get("CIEL_RUNTIME_MANAGED_ROUTER") == "1"
                    and owner_pid == os.getppid() == int(lease["pid"])
                    and bool(lease.get("identity"))
                    and _process_identity(owner_pid) == lease["identity"]
                )
            except (TypeError, ValueError, KeyError):
                pass
        # Other helpers of the launcher (backup with an explicit port) share
        # the launch the same way.
        inherited = inherited or _lease_held_by_parent(own_record)
        handed_off = _lease_handed_off_by_parent(own_record, environ)
        if observed is None and not inherited:
            _check_own_launch_lease(own_record)
    if handed_off:
        records[key] = _launch_record(target, port, own_record.get("reservation", "explicit"))
        _save_registry(registry_path, registry)
    elif not inherited:
        records[key] = _launch_record(target, port, "explicit")
        _save_registry(registry_path, registry)


def _load_registry(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"version": 1, "workspaces": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("workspaces"), dict):
        return {"version": 1, "workspaces": {}}
    return payload


def _save_registry(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


__all__ = [
    "LEASE_FREE_COMMANDS",
    "port_is_free",
    "probe_router_health",
    "release_own_launch_lease",
    "release_workspace_router_launch_lease",
    "resolve_workspace_router_port",
    "select_workspace_router_port",
    "takes_launch_lease",
    "workspace_digest",
    "workspace_identity",
]
