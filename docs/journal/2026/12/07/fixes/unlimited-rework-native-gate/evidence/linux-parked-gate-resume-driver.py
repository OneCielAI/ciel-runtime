"""Actual non-root CLI + mods: park -> native gate -> main answer -> same fork resumes.
Uses existing OS-isolated Linux snapshot, loopback fake provider, no host home.
"""

import fcntl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time

SOURCE = Path(os.environ.get("FIXTURE_SOURCE", "/tmp/unlimited-current"))
sys.path.insert(0, str(SOURCE))
root = Path(tempfile.mkdtemp(prefix="park-gate-resume-"))
home, cfg, ccfg, ws = [root / n for n in ("home", "runtime", "claude", "workspace")]
for p in (home, cfg, ccfg, ws):
    p.mkdir()
(ws / "fixture.txt").write_text("isolated CI fixture\n")
for args in (
    ["init", "-q"],
    ["add", "."],
    [
        "-c",
        "user.name=fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "fixture",
    ],
):
    subprocess.run(["git", "-C", str(ws), *args], check=True, capture_output=True)
EVENTS = []
NEGATIVE = "--ci-failed" in sys.argv
STATE = {
    "sid": None,
    "round": None,
    "ci": "waiting",
    "parked": False,
    "diagnosis": None,
}


def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, list):
        for child in v:
            yield from strings(child)
    elif isinstance(v, dict):
        for child in v.values():
            yield from strings(child)


def tool_result(messages, ident):
    return next(
        (
            b
            for m in messages
            if isinstance(m.get("content"), list)
            for b in m["content"]
            if isinstance(b, dict)
            and b.get("type") == "tool_result"
            and b.get("tool_use_id") == ident
        ),
        None,
    )


def result_json(block):
    if not block:
        return None
    for text in strings(block.get("content")):
        try:
            value = json.loads(text)
            if isinstance(value, dict):
                return value
        except ValueError:
            pass
    return None


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def sendj(self, value):
        raw = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/fixture-ci":
            EVENTS.append(
                {"kind": "fixture_ci_get", "status": STATE["ci"], "at": time.time()}
            )
            return self.sendj({"status": STATE["ci"], "fixture": "park-gate-resume"})
        self.sendj(
            {
                "object": "list",
                "data": [
                    {
                        "id": "stub-model",
                        "object": "model",
                        "context_window": 200000,
                        "max_output_tokens": 8192,
                        "capabilities": {"tool_calling": True, "thinking": True},
                    }
                ],
            }
        )

    def response(self, body):
        messages = body.get("messages", [])
        blob = "\n".join(strings(messages))
        checker = (
            '"source_kind": "gate_check"' in blob
            or '"source_kind":"gate_check"' in blob
        )
        worker = "Assignment JSON:" in blob and not checker
        names = [t.get("name", "") for t in body.get("tools", [])]

        def tool(ident, suffix, args):
            name = next(
                (n for n in names if n == suffix or n.endswith("__" + suffix)), None
            )
            if not name:
                EVENTS.append({"kind": "missing_tool", "suffix": suffix})
                return {
                    "type": "text",
                    "text": "FIXTURE-MISSING-TOOL-" + suffix,
                }, "end_turn"
            return {
                "type": "tool_use",
                "id": ident,
                "name": name,
                "input": args,
            }, "tool_use"

        EVENTS.append(
            {
                "kind": "checker" if checker else "worker" if worker else "main",
                "at": time.time(),
            }
        )
        if checker:
            if not tool_result(messages, "fixture_ci_lookup"):
                import shlex

                code = (
                    "import urllib.request; print(urllib.request.urlopen("
                    + repr(
                        "http://127.0.0.1:" + str(server.server_port) + "/fixture-ci"
                    )
                    + ").read().decode())"
                )
                return tool(
                    "fixture_ci_lookup",
                    "Bash",
                    {
                        "command": "python -c " + shlex.quote(code),
                        "description": "Read isolated fixture CI status",
                    },
                )
            lookup = result_json(tool_result(messages, "fixture_ci_lookup"))
            if not lookup or lookup.get("status") not in ("success", "failed"):
                return {"type": "text", "text": "FIXTURE-CI-STILL-WAITING"}, "end_turn"
            if not STATE["round"] and "cycle" in globals():
                s = cycle.status()
                STATE["round"] = s.get("round_id") or s.get("report_round_id")
            for operation, extra in [
                ("page", {"offset": 0}),
                (
                    "report",
                    {
                        "entries": [
                            {
                                "item_id": "n3",
                                "finding": "Fixture CI "
                                + lookup["status"]
                                + "; main must decide, never treat failure as success.",
                                "evidence": "Read-only loopback fixture-ci status="
                                + STATE["ci"],
                            }
                        ]
                    },
                ),
                ("finish", {}),
            ]:
                ident = "fixture_gate_" + operation
                if not tool_result(messages, ident):
                    return tool(
                        ident,
                        "work_side_investigation",
                        {
                            "unified": True,
                            "operation": operation,
                            "round_id": STATE["round"],
                            **extra,
                        },
                    )
            return {
                "type": "text",
                "text": json.dumps(
                    {
                        "understanding": "Fixture CI "
                        + lookup["status"]
                        + "; only main may resume.",
                        "decision": {
                            "action": "answer",
                            "kind": "info",
                            "ask_main": True,
                            "summary": "Fixture CI " + lookup["status"],
                            "reply": "Fixture CI "
                            + lookup["status"]
                            + " verified; main must decide the parked worker recovery.",
                        },
                    }
                ),
            }, "end_turn"
        if worker:
            try:
                assignment = json.JSONDecoder().raw_decode(
                    blob.split("Assignment JSON:", 1)[1].strip()
                )[0]
            except ValueError:
                return {"type": "text", "text": "FIXTURE-NO-ASSIGNMENT"}, "end_turn"
            resumed = (
                "FIXTURE-MAIN-ANSWER" in blob
                or "Ciel Work: the wait on your Work item" in blob
            )
            if not resumed:
                if not tool_result(messages, "fixture_question"):
                    return tool(
                        "fixture_question",
                        "work_parallel_report",
                        {
                            "lease_id": assignment["lease_id"],
                            "worker_token": assignment["worker_token"],
                            "event": "question",
                            "plan_version": assignment["plan_version"],
                            "evidence": "fixture CI not complete",
                            "detail": {
                                "question": "May I continue after the fixture CI result?",
                                "blocking_todos": [assignment["item_id"]],
                                "decision_needed": "Main verifies fixture CI success",
                                "waiting_on": "fixture CI result",
                                "release_hint": {
                                    "condition": "Fixture CI status is success",
                                    "lookup": "GET http://127.0.0.1:"
                                    + str(server.server_port)
                                    + "/fixture-ci",
                                },
                            },
                        },
                    )
                return {"type": "text", "text": "FIXTURE-PARKED-WAITING"}, "end_turn"
            if not tool_result(messages, "fixture_completion"):
                return tool(
                    "fixture_completion",
                    "work_parallel_report",
                    {
                        "lease_id": assignment["lease_id"],
                        "worker_token": assignment["worker_token"],
                        "event": "completion",
                        "plan_version": assignment["plan_version"],
                        "artifact": hashlib.sha256(
                            b"fixture CI resumed completion"
                        ).hexdigest(),
                        "evidence": "fixture CI success verified by main; resumed exact lease and worktree",
                        "detail": {
                            "summary": "Fixture parked fork resumed after gate report and main answer",
                            "coverage": [
                                {"item_id": assignment["item_id"], "verified": True}
                            ],
                            "verification": "loopback CI success and exact lease identity",
                            "workspace": None,
                        },
                    },
                )
            return {"type": "text", "text": "FIXTURE-RESUMED-COMPLETED"}, "end_turn"
        if not tool_result(messages, "fixture_plan"):
            return tool(
                "fixture_plan",
                "work_plan_set",
                {
                    "session_id": STATE["sid"],
                    "goal": "Parked gate resume fixture",
                    "children": [
                        {
                            "title": "Fixture CI verification phase",
                            "children": [{"title": "Verify fixture CI then finish"}],
                        }
                    ],
                },
            )
        if not tool_result(messages, "fixture_execute"):
            return tool(
                "fixture_execute",
                "work_execute",
                {"session_id": STATE["sid"], "user_confirmed": True},
            )
        if STATE.get("gate_finished") and STATE.get("lease"):
            if STATE["ci"] != "success":
                STATE["main_refused_failed_ci"] = True
                return {
                    "type": "text",
                    "text": "FIXTURE-MAIN-REFUSES-FAILED-CI: keep the exact wait and do not resume.",
                }, "end_turn"
            diag = tool_result(messages, "fixture_diagnose")
            if not diag:
                return tool(
                    "fixture_diagnose",
                    "work_parallel_event",
                    {"event": "fork_diagnose", "lease_id": STATE["lease"]},
                )
            if not tool_result(messages, "fixture_recover"):
                d = result_json(diag) or {}
                recovery = d.get("recovery", {})
                STATE["diagnosis"] = {
                    "state": recovery.get("state"),
                    "event": recovery.get("event"),
                }
                if recovery.get("event") != "recover_parked_worker":
                    return {
                        "type": "text",
                        "text": "FIXTURE-DIAGNOSIS-NOT-RECOVERABLE",
                    }, "end_turn"
                return tool(
                    "fixture_recover",
                    "work_parallel_event",
                    {
                        "event": "recover_parked_worker",
                        "lease_id": STATE["lease"],
                        "generation": recovery["generation"],
                        "detail_digest": recovery["detail_digest"],
                        "evidence": "FIXTURE-MAIN-ANSWER: fixture CI status success; continue original approved assignment in exact workspace.",
                        "clear_wait": True,
                        "expected_board_version": recovery["board_version"],
                    },
                )
        return {"type": "text", "text": "FIXTURE-MAIN-IDLE"}, "end_turn"

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if "count_tokens" in self.path:
            return self.sendj({"input_tokens": 100})
        block, stop = self.response(body)
        value = {
            "id": "msg_fixture",
            "type": "message",
            "role": "assistant",
            "model": body.get("model"),
            "content": [block],
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 30},
        }
        if not body.get("stream"):
            return self.sendj(value)
        tool = block["type"] == "tool_use"
        events = [
            (
                "message_start",
                {
                    "type": "message_start",
                    "message": {**value, "content": [], "stop_reason": None},
                },
            ),
            (
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {**block, "input": {}}
                    if tool
                    else {"type": "text", "text": ""},
                },
            ),
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": json.dumps(block["input"]),
                    }
                    if tool
                    else {"type": "text_delta", "text": block["text"]},
                },
            ),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            (
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": stop, "stop_sequence": None},
                    "usage": {"output_tokens": 30},
                },
            ),
            ("message_stop", {"type": "message_stop"}),
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for name, event in events:
            self.wfile.write(
                ("event: " + name + "\ndata: " + json.dumps(event) + "\n\n").encode()
            )
            self.wfile.flush()


server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
(cfg / "config.json").write_text(
    json.dumps(
        {
            "current_provider": "cielairouter",
            "language": "en",
            "work_mode": True,
            "work_auto_continue": False,
            "work_side_intake": {"enabled": True, "session": "fresh"},
            "work_gate_check_minutes": 10,
            "providers": {
                "cielairouter": {
                    "base_url": "http://127.0.0.1:" + str(server.server_port),
                    "api_key": "fixture-not-real",
                    "current_model": "stub-model",
                    "context_window": 200000,
                    "max_output_tokens": 8192,
                }
            },
        }
    )
)
(ccfg / ".claude.json").write_text(
    json.dumps(
        {
            "hasCompletedOnboarding": True,
            "bypassPermissionsModeAccepted": True,
            "projects": {str(ws): {"hasTrustDialogAccepted": True, "allowedTools": []}},
        }
    )
)
env = {
    k: v
    for k, v in os.environ.items()
    if not k.upper().startswith(
        ("CIEL_RUNTIME_", "CLAUDE", "ANTHROPIC_", "OPENAI_", "CODEX_")
    )
}
env.update(
    HOME=str(home),
    CLAUDE_CONFIG_DIR=str(ccfg),
    PATH="/tmp/ciel-cli-fixture/package-2p8beh54/package:" + env.get("PATH", ""),
    CIEL_RUNTIME_CONFIG_DIR=str(cfg),
    CIEL_RUNTIME_TEST_ISOLATED="1",
    CIEL_RUNTIME_STARTUP_AUTO_ANSWER="1",
    DISABLE_AUTOUPDATER="1",
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    DISABLE_TELEMETRY="1",
    TERM="xterm-256color",
)
master, slave = pty.openpty()
fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
proc = subprocess.Popen(
    [
        sys.executable,
        str(SOURCE / "ciel_runtime.py"),
        "cli",
        "--ca-runtime",
        "claude",
        "--ca-no-update-check",
        "--ca-no-self-update-check",
        "--dangerously-skip-permissions",
        "--debug-file",
        str(root / "debug.log"),
    ],
    cwd=ws,
    env=env,
    stdin=slave,
    stdout=slave,
    stderr=slave,
    start_new_session=True,
)
os.close(slave)
terminal = bytearray()
result = {
    "scratch": str(root),
    "success": False,
    "host_home_mounted": False,
    "source_checkpoint": str(SOURCE),
}


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([master], [], [], 0.2)
        if r:
            try:
                terminal.extend(os.read(master, 65536))
            except OSError:
                return
        if proc.poll() is not None:
            return


try:
    deadline = time.time() + 110
    health = None
    while time.time() < deadline:
        pump(1)
        found = list(cfg.rglob("work-mode-health/*.json"))
        if found:
            health = found[0]
            break
        if proc.poll() is not None:
            raise RuntimeError("CLI exited before mode health")
        text = terminal[-12000:].decode(errors="replace")
        if "Yes, I trust this folder" in text or "Yes, I accept" in text:
            os.write(master, b"\r")
    if health is None:
        raise TimeoutError("mode health missing")
    STATE["sid"] = json.loads(health.read_text())["session_id"]
    state = health.parent.parent
    os.environ.update(
        CIEL_RUNTIME_CONFIG_DIR=str(cfg),
        CIEL_RUNTIME_TEST_ISOLATED="1",
        CLAUDE_CONFIG_DIR=str(ccfg),
    )
    from ciel_runtime_support.work_parallel import WorkParallelStore
    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_gate_cycle import GateCycle
    from ciel_runtime_support.channel_message_repository import exclusive_file_lock

    ledger = WorkParallelStore(cfg / "work-parallel.json")
    board = session_work_plan_store(state, STATE["sid"])
    cycle = GateCycle(state, STATE["sid"])
    os.write(master, b"Plan and execute the isolated parked gate resume fixture.\r")
    deadline = time.time() + 220
    before = None
    seeded = False
    while time.time() < deadline:
        pump(1)
        leases = ledger.read()["leases"]
        parked = next(
            (
                v
                for v in leases.values()
                if v["scope"] == STATE["sid"]
                and v["state"] == "waiting_input"
                and not v["slot"]
            ),
            None,
        )
        if parked and before is None:
            before = {
                "id": parked["id"],
                "host_id": parked.get("host_id"),
                "workspace": (parked.get("workspace") or {}).get("path"),
            }
            STATE.update(
                lease=parked["id"], parked=True, ci="failed" if NEGATIVE else "success"
            )
            result["lease_before"] = before
        status = cycle.status()
        if (
            before
            and status.get("idle_since") is not None
            and time.time() - status["idle_since"] >= 10
            and not seeded
        ):
            with exclusive_file_lock(cycle.record.lock_path):
                raw = cycle.record.read()
                u = raw["unified"]
                u["idle_since"] = time.time() - 610
                u["instructions"] = {
                    "epoch": int(u.get("instruction_epoch", 0)),
                    "text": "Inspect fixture CI read-only; report result to main. Do not clear waits or resume.",
                }
                cycle.record.write(raw)
            seeded = True
        STATE["round"] = (
            STATE["round"] or status.get("round_id") or status.get("report_round_id")
        )
        if STATE["round"] and not STATE.get("gate_finished"):
            report = cycle.report_page(round_id=STATE["round"])
            if report.get("finished"):
                STATE["gate_finished"] = True
                result["gate_report"] = report
        if NEGATIVE and STATE.get("main_refused_failed_ci"):
            pump(4)
            final = ledger.read()["leases"][before["id"]]
            result["checks"] = {
                "parked_slot_released": bool(before),
                "native_gate_report_finished": bool(STATE.get("gate_finished")),
                "failed_ci_read": any(
                    e.get("kind") == "fixture_ci_get" and e.get("status") == "failed"
                    for e in EVENTS
                ),
                "main_refused_failed_ci": True,
                "wait_not_cleared": next(
                    n for n in board.read()["nodes"] if n["id"] == "n3"
                ).get("waiting_on")
                == "fixture CI result",
                "same_parked_lease": final["id"] == before["id"]
                and final["state"] == "waiting_input"
                and not final["slot"],
                "single_lease": len(ledger.read()["leases"]) == 1,
            }
            break
        if before:
            after = leases.get(before["id"])
            if after and after["state"] in (
                "submitted",
                "verifying",
                "reviewing",
                "accepted",
                "cleanup_pending",
                "done",
            ):
                result["lease_after"] = {
                    "id": after["id"],
                    "host_id": after.get("host_id"),
                    "workspace": (after.get("workspace") or {}).get("path"),
                    "state": after["state"],
                }
                break
    after = result.get("lease_after", {})
    success_checks = {
        "parked_slot_released": bool(before),
        "native_gate_report_finished": bool(STATE.get("gate_finished")),
        "same_lease": bool(before) and after.get("id") == before["id"],
        "same_native_fork": bool(before) and after.get("host_id") == before["host_id"],
        "same_worktree": bool(before and before["workspace"])
        and after.get("workspace") == before["workspace"],
        "completion_received": bool(after),
        "single_lease": len(ledger.read()["leases"]) == 1,
        "main_diagnosed": STATE["diagnosis"] is not None,
        "read_only_ci_lookup_executed": any(
            e.get("kind") == "fixture_ci_get" and e.get("status") == "success"
            for e in EVENTS
        ),
    }
    if not NEGATIVE:
        result["checks"] = success_checks
    result["diagnosis"] = STATE["diagnosis"]
    result["events"] = EVENTS
    result["idle_proof_aged"] = seeded
    result["success"] = all(result["checks"].values())
except Exception as e:
    result["error"] = type(e).__name__ + ": " + str(e)
finally:
    try:
        os.write(master, b"\x03\x03/exit\r")
        pump(2)
    except OSError:
        pass
    if proc.poll() is None:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    os.close(master)
    server.shutdown()
    (root / "terminal.raw").write_bytes(terminal)
    (root / "result.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
sys.exit(0 if result["success"] else 1)
