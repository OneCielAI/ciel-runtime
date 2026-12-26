"""Isolated E2E: what a Work fork's children, auxiliary calls and resumed turn send.

Real launcher + claude CLI + ciel-work mods, loopback stub upstream, fake key.

Phase 1: main plans and approves one leaf; the mod dispatches a native fork.
The fork reads the fixture (Read), starts a general-purpose child (Agent), then
holds its turn open. While it holds, the driver records every request with its
x-claude-code-* headers (progress summaries, the child's steps), then compacts
main with /compact (main's boundary now lies after the fork's parent point),
then /exit.

Phase 2: --continue on the same scratch. Restart recovery resumes the fork; the
stub records the tool list of every resumed-fork request.

Questions measured (no assertion is assumed):
  Q1 the child's model (P3 slot or main's)
  Q2 which requests carry the fork's agent id header but are not its turn steps,
     and their model and request class
  Q3 the resumed fork's tool list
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
HOLD_SECONDS = int(sys.argv[3]) if len(sys.argv) > 3 else 75
# 'unresolvable': before the relaunch, the fork's parent point names a uuid main's
# transcript lacks (test1 a9301471: the parent row was never written).
VARIANT = sys.argv[4] if len(sys.argv) > 4 else ''
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession
from ciel_runtime_support.work_parallel import WorkParallelStore
from ciel_runtime_support.work_parallel_mcp import process_identity

root = pathlib.Path(tempfile.mkdtemp(prefix='aux-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('aux probe fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
FORK_IN_FLIGHT = threading.Event()
FORK_RELEASE = threading.Event()
PHASE = {'value': 1}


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


def last_text(messages):
    for message in reversed(messages):
        content = message.get('content')
        if isinstance(content, str):
            return content[-240:]
        if isinstance(content, list):
            for block in reversed(content):
                if isinstance(block, dict) and block.get('type') == 'text' and block.get('text'):
                    return block['text'][-240:]
    return ''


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
        self.sendj({'object': 'list', 'data': [{'id': name, 'object': 'model', 'context_window': 200000,
                                                'max_tokens': 8192, 'capabilities': {'tool_calling': True, 'thinking': True}}
                                               for name in ('stub-model', 'stub-fork-p3')]})

    def reply(self, body, headers):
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
        child = 'AUX-CHILD-PROBE' in blob and not fork
        recovery = 'Work recovery: continue' in blob
        hdr = {k.lower(): v for k, v in headers.items() if k.lower().startswith('x-claude-code')}
        tail = last_text(messages)
        row = {'phase': PHASE['value'], 'at': round(time.time(), 2), 'model': body.get('model'),
               'agent_id': hdr.get('x-claude-code-agent-id'), 'request_class': hdr.get('x-claude-code-request-class'),
               'fork': fork, 'child': child, 'recovery': recovery, 'msgs': len(messages),
               'tools_count': len(tool_names), 'tools': sorted(tool_names) if len(tool_names) <= 30 else None,
               'tool_search': 'ToolSearch' in tool_names, 'max_tokens': body.get('max_tokens'),
               'tail': tail[-160:], 'header_keys': sorted(hdr)}
        with LOCK:
            EVENTS.append(row)
        cls = (hdr.get('x-claude-code-request-class') or '').lower()
        if cls and cls not in ('main', 'subagent'):
            # Auxiliary/compaction/summary requests get a short text answer.
            return ('text', 'Fixture summary: reading fixture.' if cls != 'compaction' else 'Fixture compact summary.')
        if child:
            return ('text', 'AUX-CHILD-DONE')
        if not fork:
            if 'summar' in tail.lower() and not tool_names:
                return ('text', 'Fixture summary.')
            want = lambda suffix: next((n for n in tool_names if n == suffix or n.endswith('__' + suffix)), None)
            if not (want('work_plan_set') and want('work_execute')) and 'ToolSearch' in tool_names and not have('search'):
                return ('tool', 'fixture_search', 'ToolSearch', {'query': 'select:mcp__ciel-runtime-router__work_plan_set,'
                                                                 'mcp__ciel-runtime-router__work_execute'})
            if not have('plan') and want('work_plan_set'):
                return ('tool', 'fixture_plan', want('work_plan_set'),
                        {'session_id': session_id, 'goal': 'Aux probe goal',
                         'children': [{'title': 'Phase 1', 'children': [{'title': 'Write the aux marker'}]}]})
            if not have('exec') and want('work_execute'):
                return ('tool', 'fixture_exec', want('work_execute'),
                        {'session_id': session_id, 'user_confirmed': True})
            return ('text', 'Fixture ready.')
        assignment = {}
        after = blob.split('Assignment JSON:', 1)[1].strip()
        try:
            assignment = json.JSONDecoder().raw_decode(after)[0]
        except ValueError:
            pass
        if 'Write the aux marker' not in blob:
            return ('text', 'OTHER-FORK')
        if not recovery:
            if not have('fread') and 'Read' in tool_names:
                return ('tool', 'fixture_fread', 'Read', {'file_path': str(ws / 'fixture.txt')})
            if not have('fchild') and 'Agent' in tool_names:
                return ('tool', 'fixture_fchild', 'Agent', {'description': 'aux child probe',
                        'prompt': 'AUX-CHILD-PROBE: answer with one word.', 'subagent_type': 'general-purpose'})
            if not FORK_IN_FLIGHT.is_set():
                FORK_IN_FLIGHT.set()
                FORK_RELEASE.wait(600)
                return ('text', 'WORK_FORK_READY')
            return ('text', 'FORK-OTHER-REQUEST')
        if have('report'):
            return ('text', 'FORK-REPORT-DONE')
        want = next((n for n in tool_names if n == 'work_parallel_report' or n.endswith('__work_parallel_report')), None)
        if not want and 'ToolSearch' in tool_names and not have('fsearch'):
            return ('tool', 'fixture_fsearch', 'ToolSearch', {'query': 'select:mcp__ciel-runtime-router__work_parallel_report'})
        if not want:
            return ('text', 'FORK-NO-REPORT-TOOL')
        return ('tool', 'fixture_report', want,
                {'lease_id': assignment.get('lease_id'), 'worker_token': assignment.get('worker_token'),
                 'event': 'completion', 'plan_version': assignment.get('plan_version'),
                 'artifact': hashlib.sha256(b'aux probe result').hexdigest(),
                 'evidence': 'aux probe completed',
                 'detail': {'summary': 'aux probe resumed after restart and finished',
                            'coverage': [{'item_id': assignment.get('item_id'), 'verified': True}],
                            'verification': 'work ledger state', 'workspace': None}})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 100})
        try:
            out = self.reply(body, self.headers)
        except Exception as error:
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
    'work_parallel_start_delays': {f'P{n}': 0 for n in range(6)},
    'work_parallel_models': {'cielairouter': {f'P{n}': 'stub-fork-p3' for n in range(1, 6)}},
    'providers': {'cielairouter': {'base_url': f'http://127.0.0.1:{up}', 'api_key': 'fixture-not-real',
                                   'current_model': 'stub-model', 'context_window': 200000, 'max_output_tokens': 8192}},
}), encoding='utf-8')
(ccfg / '.claude.json').write_text(json.dumps({
    'hasCompletedOnboarding': True, 'numStartups': 3, 'bypassPermissionsModeAccepted': True,
    'projects': {key: {'hasTrustDialogAccepted': True, 'allowedTools': [], 'mcpServers': {},
                       'enabledMcpjsonServers': [], 'disabledMcpjsonServers': ['ciel-runtime-router']}
                 for path in (str(ws), ws.as_posix()) for key in (path, path.lower(), path.replace('Temp', 'temp'))},
}), encoding='utf-8')
(ws / '.mcp.json').write_text(json.dumps({'mcpServers': {'ciel-runtime-router': {'command': 'never-started',
    'args': ['fixture-only']}}}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(rp), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(ccfg), TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_STARTUP_AUTO_ANSWER='1',
           DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1')
# ~/.claude.json is rewritten by every live claude session on this machine; the
# isolated launch must leave the live hooks/statusline settings alone.
guard = [pathlib.Path.home() / '.claude/settings.json']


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


before = hashes()
result = {'scratch': str(root), 'source': str(SOURCE), 'checks': {}, 'hold_seconds': HOLD_SECONDS}
session = None
try:
    session = WindowsConPtySession(['cmd.exe', '/c', str(launch_script('launch1.cmd', ' -- --debug'))], env,
                                   log=lambda *_: None, mirror_output=False, forward_stdin=False)
    health = wait_for(lambda: next(iter(cfg.rglob('work-mode-health/*.json')), None), 150)
    if not health:
        (OUT / 'terminal1.raw').write_bytes(session.output_tail())
        raise RuntimeError('No native mode observation')
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    result['session_id'] = sid
    session.write(b'plan and run the aux probe now\r')
    end = time.time() + 240
    lease_before = None
    while time.time() < end:
        data = session.output_tail()
        (OUT / 'terminal1.raw').write_bytes(data)
        text = data.decode('utf-8', 'replace')
        if 'Yes, I trust this folder' in text or 'Yes, I accept' in text:
            session.write(b'\r')
        rows = [lease for lease in leases().values() if lease.get('scope') == sid]
        lease_before = next((lease for lease in rows if lease.get('state') == 'running'
                             and lease.get('slot') and lease.get('host_id')), None)
        if lease_before and FORK_IN_FLIGHT.is_set():
            break
        time.sleep(1)
    result['checks']['fork_running_with_slot'] = bool(lease_before)
    if not lease_before:
        raise RuntimeError('no running fork lease in phase 1')
    lease_id = lease_before['id']
    result['fork_host_id'] = lease_before.get('host_id')
    # Let auxiliary requests (progress summaries, the child's steps) arrive.
    time.sleep(HOLD_SECONDS)
    (OUT / 'terminal1.raw').write_bytes(session.output_tail())
    # Main compacts while the fork is out: main's boundary now follows the fork's parent point.
    session.write(b'/compact\r')
    compacted = wait_for(lambda: any(e.get('request_class') == 'compaction' and not e.get('agent_id') for e in EVENTS), 90)
    result['checks']['main_compacted'] = bool(compacted)
    time.sleep(8)
    (OUT / 'terminal1b.raw').write_bytes(session.output_tail())
    session.write(b'/exit\r')
    exited = wait_for(lambda: session.poll() is not None, 60)
    FORK_RELEASE.set()
    if not exited:
        kill_session(session)
    session = None
    if VARIANT == 'unresolvable':
        forks = [f for f in ccfg.rglob('subagents/agent-' + str(result['fork_host_id']) + '.jsonl')]
        result['rewritten_ref'] = []
        for fork_file in forks:
            lines = fork_file.read_text(encoding='utf-8').splitlines()
            head = json.loads(lines[0])
            if head.get('type') == 'fork-context-ref':
                result['rewritten_ref'].append({'before': head.get('parentLastUuid')})
                head['parentLastUuid'] = '00000000-0000-4000-8000-000000000000'
                lines[0] = json.dumps(head, separators=(',', ':'))
                fork_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    PHASE['value'] = 2
    session = WindowsConPtySession(['cmd.exe', '/c', str(launch_script('launch2.cmd', ' -- --continue --debug'))], env,
                                   log=lambda *_: None, mirror_output=False, forward_stdin=False)
    end = time.time() + 240
    lease_after = None
    while time.time() < end:
        (OUT / 'terminal2.raw').write_bytes(session.output_tail())
        lease_after = leases().get(lease_id)
        if lease_after and lease_after.get('state') == 'submitted':
            break
        time.sleep(1)
    time.sleep(5)
    result['lease_after_state'] = (lease_after or {}).get('state')
    host = result['fork_host_id']
    fork_rows = [e for e in EVENTS if e.get('agent_id') == host]
    result['fork_requests'] = fork_rows
    result['child_requests'] = [e for e in EVENTS if e.get('child')]
    result['main_requests'] = [e for e in EVENTS if not e.get('agent_id')]
    result['other_agent_requests'] = [e for e in EVENTS if e.get('agent_id') and e.get('agent_id') != host and not e.get('child')]
    result['errors'] = [e for e in EVENTS if 'error' in e]
finally:
    result.setdefault('events', EVENTS)
    if session:
        try:
            session.write(b'/exit\r')
            time.sleep(1)
        except Exception:
            pass
        kill_session(session)
    server.shutdown()
    result['checks']['guard_unchanged'] = before == hashes()
    result['events'] = EVENTS
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    summary = [{k: e.get(k) for k in ('phase', 'model', 'agent_id', 'request_class', 'fork', 'child', 'recovery', 'msgs', 'tools_count', 'tools')}
               for e in EVENTS if 'error' not in e]
    print(json.dumps({'checks': result['checks'], 'lease_after_state': result.get('lease_after_state'),
                      'fork_host_id': result.get('fork_host_id'), 'events': summary}, ensure_ascii=False, indent=0)[:20000])
