"""Isolated E2E: a running Work fork survives /exit, another session's sweep, then --continue.

Variant of 2026-12-07 restart-fork-resume-e2e.py. kimbob 2026-12-08 12:27:58: while
kimbob was between processes (its router gone), another session's launch sweep
released kimbob's running lease f4c050af (n21) as orphaned (owner dead, no router
serving the conversation); kimbob's relaunch could not resume that fork. Here, after
/exit and the router's exit, the driver runs the same sweep another session runs
(sweep_at_launch) before relaunching with --continue.

(Original description follows.)

Real launcher + claude CLI + ciel-work mod, loopback stub upstream, fake key.

Phase 1: main (scripted stub) plans goal->phase->leaf, work_execute approves it;
the mod pump dispatches a native fork. The fork's first stub turn answers
WORK_FORK_READY, which ends its turn while the lease stays running+slot.
Driver sends /exit, waits for the launcher tree to die, and records the owner
process as dead (process_identity == '').

Phase 2: same scratch, same router port, relaunch with --continue. The launch
orphan sweep must NOT release the lease (router.log has no work_orphan_released
for it) and the new host's restart recovery must reach the fork: the stub sees
"Work recovery: continue" on the same fork conversation and answers with
work_parallel_report(completion) using the worker_token from the original
Assignment JSON. Success = still exactly one lease (same id, host_id,
workspace), state submitted.
"""
import hashlib
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession
from ciel_runtime_support.work_parallel import WorkParallelStore
from ciel_runtime_support.work_parallel_mcp import process_identity

root = pathlib.Path(tempfile.mkdtemp(prefix='fork-resume-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('fork resume probe\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
FORK_IN_FLIGHT = threading.Event()
FORK_RELEASE = threading.Event()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def sendj(self, value):
        raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.sendj({'object': 'list', 'data': [{'id': 'stub-model', 'object': 'model', 'context_window': 200000,
                                                'max_tokens': 8192, 'capabilities': {'tool_calling': True, 'thinking': True}}]})

    def reply(self, body):
        messages = body.get('messages') or []
        blob = '\n'.join(strings(messages))
        system_blob = '\n'.join(strings(body.get('system') or []))
        tool_names = [t.get('name') for t in body.get('tools') or [] if isinstance(t, dict)]
        have = lambda step: any(isinstance(m.get('content'), list) and any(
            isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('tool_use_id') == 'fixture_' + step
            for b in m['content']) for m in messages)
        session_id = re.search(r'"session_id"\s*:\s*"([^"]+)"', blob + '\n' + system_blob)
        session_id = session_id.group(1) if session_id else ''
        fork = 'Assignment JSON:' in blob
        recovery = 'Work recovery: continue' in blob or 'Work recovery: this session ended' in blob
        revived_token = re.findall(r'worker_token ([0-9a-f]{64})', blob)
        with LOCK:
            EVENTS.append({'fork': fork, 'recovery': recovery, 'revival_token': bool(revived_token), 'at': time.time(),
                           'marker_present': 'Write the probe marker' in blob,
                           'ack_present': '"work_ack"' in blob or 'ack_memo' in blob})
        if '"work_ack"' in blob or 'ack_memo' in blob:
            return ('text', json.dumps({'understanding': '상태 문의입니다.', 'decision': {'action': 'answer',
                    'kind': 'status', 'summary': '답변', 'reply': '확인 중입니다.'}}, ensure_ascii=False))
        if not fork:
            want = lambda suffix: next((n for n in tool_names if n == suffix or n.endswith('__' + suffix)), None)
            if not have('plan') and want('work_plan_set'):
                return ('tool', 'fixture_plan', want('work_plan_set'),
                        {'session_id': session_id, 'goal': 'Fork resume probe goal',
                         'children': [{'title': 'Phase 1', 'children': [{'title': 'Write the probe marker'}]}]})
            if not have('exec') and want('work_execute'):
                return ('tool', 'fixture_exec', want('work_execute'),
                        {'session_id': session_id, 'user_confirmed': True})
            return ('text', 'Fixture ready.')
        # Fork turns.
        assignment = {}
        tail = blob.split('Assignment JSON:', 1)[1].strip()
        try:
            assignment = json.JSONDecoder().raw_decode(tail)[0]
        except ValueError:
            pass
        if 'Write the probe marker' not in blob:
            return ('text', 'OTHER-FORK')
        if not recovery:
            # Hold the fork's first turn open: the driver exits the session
            # while the lease is running+slot, like a fork mid-task at /exit.
            FORK_IN_FLIGHT.set()
            FORK_RELEASE.wait(180)
            return ('text', 'WORK_FORK_READY')
        if have('report'):
            return ('text', 'FORK-REPORT-DONE')
        want = next((n for n in tool_names if n == 'work_parallel_report' or n.endswith('__work_parallel_report')), None)
        if not want:
            return ('text', 'FORK-NO-REPORT-TOOL')
        return ('tool', 'fixture_report', want,
                {'lease_id': assignment.get('lease_id'), 'worker_token': revived_token[-1] if revived_token else assignment.get('worker_token'),
                 'event': 'completion', 'plan_version': assignment.get('plan_version'),
                 'artifact': hashlib.sha256(b'fork resume result').hexdigest(),
                 'evidence': 'fork resume probe completed',
                 'detail': {'summary': 'fork resumed after /exit restart and finished',
                            'coverage': [{'item_id': assignment.get('item_id'), 'verified': True}],
                            'verification': 'work ledger state', 'workspace': None}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 100})
        try:
            out = self.reply(body)
        except Exception as error:  # keep the stream alive; the driver reports it
            with LOCK:
                EVENTS.append({'error': f'{type(error).__name__}: {error}'[:200]})
            out = ('text', 'STUB-ERROR')
        if out[0] == 'tool':
            _, call_id, name, inputs = out
            block = {'type': 'tool_use', 'id': call_id, 'name': name, 'input': inputs}
            reason = 'tool_use'
        else:
            block = {'type': 'text', 'text': out[1]}
            reason = 'end_turn'
        msg = {'id': 'msg_fixture', 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
               'content': [block], 'stop_reason': reason, 'stop_sequence': None,
               'usage': {'input_tokens': 100, 'output_tokens': 25}}
        if not body.get('stream'):
            return self.sendj(msg)
        is_tool = block['type'] == 'tool_use'
        initial = {**block, 'input': {}} if is_tool else {'type': 'text', 'text': ''}
        delta = ({'type': 'input_json_delta', 'partial_json': json.dumps(block['input'], ensure_ascii=False)}
                 if is_tool else {'type': 'text_delta', 'text': block['text']})
        events = [
            ('message_start', {'type': 'message_start', 'message': {**msg, 'content': [], 'stop_reason': None}}),
            ('content_block_start', {'type': 'content_block_start', 'index': 0, 'content_block': initial}),
            ('content_block_delta', {'type': 'content_block_delta', 'index': 0, 'delta': delta}),
            ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
            ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': reason, 'stop_sequence': None},
                               'usage': {'output_tokens': 25}}),
            ('message_stop', {'type': 'message_stop'}),
        ]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for name, value in events:
            self.wfile.write(('event: ' + name + '\ndata: ' + json.dumps(value, ensure_ascii=False) + '\n\n').encode('utf-8'))
            self.wfile.flush()
        self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


up, rp = free_port(), free_port()
server = Server(('127.0.0.1', up), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
(cfg / 'config.json').write_text(json.dumps({
    'current_provider': 'cielairouter', 'language': 'en', 'work_mode': True, 'work_auto_continue': False,
    'providers': {'cielairouter': {'base_url': f'http://127.0.0.1:{up}', 'api_key': 'fixture-not-real',
                                   'current_model': 'stub-model', 'context_window': 200000, 'max_output_tokens': 8192}},
}), encoding='utf-8')
# Any MCP server key in the fixture user config makes Claude Code ask about
# MCP servers in a resurrected fork worktree's .mcp.json at launch
# (mcpConfiguration). Project MCP servers are disabled before the launch; the
# workspace's own file carries the disabled list.
(ccfg / '.claude.json').write_text(json.dumps({
    'hasCompletedOnboarding': True, 'numStartups': 3, 'bypassPermissionsModeAccepted': True,
    'projects': {str(ws): {'hasTrustDialogAccepted': True, 'allowedTools': [], 'mcpServers': {},
                           'disabledMcpServers': ['ciel-runtime-router'],
                           'enabledMcpjsonServers': [], 'disabledMcpjsonServers': ['ciel-runtime-router']}},
}), encoding='utf-8')
(ws / '.mcp.json').write_text(json.dumps({'mcpServers': {'ciel-runtime-router': {'command': 'never-started',
    'args': ['fixture-only']}}}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(rp), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(ccfg), TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_STARTUP_AUTO_ANSWER='1',
           DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1')
guard = [pathlib.Path.home() / '.claude/settings.json', pathlib.Path.home() / '.claude.json']


def hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in guard}


def launch_script(name, extra):
    script = root / name
    script.write_text('@echo off\ncd /d "' + str(ws) + '"\n"' + sys.executable + '" "' + str(SOURCE / 'ciel_runtime.py')
                      + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check '
                      + '--dangerously-skip-permissions' + extra + '\n', encoding='utf-8')
    return script


def leases():
    path = cfg / 'work-parallel.json'
    if not (cfg / 'work-parallel.db').exists() and not path.exists():
        return {}
    try:
        return WorkParallelStore(path).read().get('leases') or {}
    except Exception:
        return {}


def short(lease):
    return {'id': lease.get('id'), 'scope': lease.get('scope'), 'item_id': lease.get('item_id'),
            'state': lease.get('state'), 'slot': lease.get('slot'), 'host_id': lease.get('host_id'),
            'agent_name': lease.get('agent_name') or lease.get('dispatch_name'),
            'workspace': str((lease.get('workspace') or {}).get('path') or '').replace(str(root), '<root>'),
            'owner_pid': (lease.get('owner') or {}).get('session_pid'),
            'owner_identity': bool((lease.get('owner') or {}).get('identity'))}


def orphan_lines(lease_id=''):
    rows = []
    for log_path in sorted(cfg.rglob('router*.log*')):
        try:
            for line in log_path.read_text(encoding='utf-8', errors='replace').splitlines():
                if 'work_orphan_released' in line and (not lease_id or lease_id[:12] in line):
                    rows.append(line[-200:])
        except OSError:
            pass
    return rows


def wait_for(predicate, seconds):
    end = time.time() + seconds
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(1)
    return predicate()


def kill_session(session):
    if not session:
        return
    subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
    session.close()


TYPED = {'count': 0}


def typed(session, data: bytes):
    TYPED['count'] += 1
    session.write(data)


before = hashes()
result = {'scratch': str(root), 'source': str(SOURCE), 'checks': {}}
session = None
try:
    # ----- phase 1: fresh launch, plan, approve, native fork starts
    session = WindowsConPtySession(['cmd.exe', '/c', str(launch_script('launch1.cmd', ''))], env,
                                   log=lambda *_: None, mirror_output=False, forward_stdin=False)
    health = wait_for(lambda: next(iter(cfg.rglob('work-mode-health/*.json')), None), 150)
    if not health:
        raise RuntimeError('No native mode observation')
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    result['session_id'] = sid
    # A person types the first line; the scripted main then plans + approves.
    typed(session, b'plan and run the fork resume probe now\r')
    end = time.time() + 240
    lease_before = None
    while time.time() < end:
        data = session.output_tail()
        (OUT / 'terminal1.raw').write_bytes(data)
        text = data.decode('utf-8', 'replace')
        if 'Yes, I trust this folder' in text or 'Yes, I accept' in text:
            typed(session, b'\r')
        rows = [lease for lease in leases().values() if lease.get('scope') == sid]
        lease_before = next((lease for lease in rows if lease.get('state') == 'running'
                             and lease.get('slot') and lease.get('host_id')), None)
        if lease_before and FORK_IN_FLIGHT.is_set():
            break
        time.sleep(1)
    result['checks']['fork_running_with_slot'] = bool(lease_before)
    result['checks']['fork_turn_in_flight_at_exit'] = FORK_IN_FLIGHT.is_set()
    if not lease_before:
        raise RuntimeError('no running fork lease in phase 1')
    result['lease_before'] = short(lease_before)
    lease_id = lease_before['id']
    owner_pid = (lease_before.get('owner') or {}).get('session_pid')
    result['orphan_lines_phase1'] = orphan_lines(lease_id)

    # ----- /exit: the recorded owner dies by design. The user report is the
    # process ending; no live session is restarted by this driver.
    typed(session, b'/exit\r')
    exited = wait_for(lambda: session.poll() is not None, 60)
    FORK_RELEASE.set()
    if not exited:
        kill_session(session)
    session = None
    result['owner_identity_after_exit'] = (process_identity(owner_pid)
                                           if isinstance(owner_pid, int) and owner_pid > 0 else None)
    result['checks']['owner_dead_after_exit'] = result['owner_identity_after_exit'] == ''
    # The session's router exits once its owner launcher is gone (owner_dead_no_clients).
    def router_gone():
        try:
            pid = int((cfg / 'router.pid').read_text(encoding='utf-8').strip())
        except (OSError, ValueError):
            return True
        return process_identity(pid) == ''
    result['checks']['router_exited_while_away'] = bool(wait_for(router_gone, 60))
    # Another Claude session on the device sweeps while no router serves this conversation.
    # Another workspace's launch: its own cwd, no port of this session's workspace.
    sweep_env = {k: v for k, v in env.items() if k != 'CIEL_RUNTIME_ROUTER_PORT'}
    other_ws = root / 'other-workspace'
    other_ws.mkdir(exist_ok=True)
    other_code = '''
import sys, traceback
sys.path.insert(0, sys.argv[1])
from pathlib import Path
try:
    from ciel_runtime_support.runtime_paths import CONFIG_DIR, ROUTER_INSTANCE_DIR
    from ciel_runtime_support.work_parallel_mcp import _orphan_preview, ledger, process_identity
    from ciel_runtime_support.work_parallel_orphan_sweep import live_router_scopes
    print("scopes", live_router_scopes(Path(CONFIG_DIR), process_identity, current_instance_dir=Path(ROUTER_INSTANCE_DIR)))
    print("preview", [(r["lease_id"][:8], r["state"], r["owner_state"]) for r in _orphan_preview(ledger(), include_dead_parked=True)["leases"]])
except Exception:
    traceback.print_exc()
from ciel_runtime_support.work_parallel_orphan_sweep import sweep_at_launch
print(sweep_at_launch(lambda level, line: print(level, line)))
'''
    other = subprocess.run([sys.executable, '-c', other_code, str(SOURCE)],
                           env=sweep_env, cwd=str(other_ws), capture_output=True, text=True, timeout=120)
    result['other_session_sweep'] = {'rc': other.returncode, 'stdout': other.stdout[-1500:], 'stderr': other.stderr[-800:]}
    rows = leases()
    result['lease_after_exit'] = short(rows[lease_id]) if lease_id in rows else None
    result['lease_after_other_sweep'] = dict(result['lease_after_exit'] or {}, terminal=(rows.get(lease_id) or {}).get('terminal'))
    result['swept_while_away'] = bool(rows.get(lease_id)) and rows[lease_id]['state'] == 'orphaned'

    # ----- phase 2: relaunch the same conversation with --continue
    session = WindowsConPtySession(['cmd.exe', '/c', str(launch_script('launch2.cmd', ' -- --continue'))], env,
                                   log=lambda *_: None, mirror_output=False, forward_stdin=False)
    scope_path = cfg / 'compaction-scope.json'
    bound = wait_for(lambda: (json.loads(scope_path.read_text(encoding='utf-8')).get('session_id') == sid.removeprefix('claude:')
                              if scope_path.exists() else None), 150)
    result['checks']['resume_bound_same_session'] = bool(bound)
    end = time.time() + 300
    lease_after = None
    while time.time() < end:
        (OUT / 'terminal2.raw').write_bytes(session.output_tail())
        lease_after = leases().get(lease_id)
        if lease_after and lease_after.get('state') == 'submitted':
            break
        time.sleep(1)
    result['lease_after'] = short(lease_after) if lease_after else None
    result['lease_count_after'] = len(leases())
    result['orphan_lines_after'] = orphan_lines(lease_id)
    result['stub_events'] = EVENTS[-40:]
    checks = result['checks']
    checks['no_orphan_release_for_lease'] = not result['orphan_lines_after']
    checks['recovery_request_reached_fork'] = any(e.get('recovery') for e in EVENTS)
    checks['same_lease_submitted'] = bool(lease_after) and lease_after.get('state') == 'submitted'
    checks['same_host_id'] = bool(lease_after) and lease_after.get('host_id') == lease_before.get('host_id')
    checks['same_workspace'] = (str((lease_after or {}).get('workspace', {}).get('path'))
                                == str((lease_before or {}).get('workspace', {}).get('path')))
    checks['no_second_generation_lease'] = result['lease_count_after'] == 1
    checks['guard_unchanged'] = before == hashes()
    result['success'] = all(checks.values())
finally:
    result.setdefault('stub_events', EVENTS[-40:])
    result.setdefault('fork_in_flight', FORK_IN_FLIGHT.is_set())
    if session:
        try:
            session.write(b'/exit\r')
            time.sleep(1)
        except Exception:
            pass
        kill_session(session)
    server.shutdown()
    after_hashes = hashes()
    result['guard'] = {path: before[path] == after_hashes[path] for path in before}
    result['checks']['guard_unchanged'] = before == after_hashes
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'success': result.get('success'), 'checks': result['checks'],
                      'lease_before': result.get('lease_before'), 'lease_after': result.get('lease_after'),
                      'orphan_lines': result.get('orphan_lines_after')}, ensure_ascii=False, indent=1))
