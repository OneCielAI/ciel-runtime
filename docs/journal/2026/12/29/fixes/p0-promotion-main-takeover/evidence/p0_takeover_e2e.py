"""Isolated E2E: a goal raised to P0 while main itself holds its only runnable leaf.

Real launcher + claude CLI + ciel-work mods, loopback stub upstream, fake key.
Usage: p0_takeover_e2e.py SOURCE OUT

The Andy 2026-12-27 case (n4133): a P1 goal has leaf A (runnable) and leaf B
(waits for A). Its fork runs, main takes A over, then main raises the goal to P0.
The driver types one word at a time; the stub main turns it into one tool call.
  TAKEOVER  work_parallel_event(main_takeover) for A's lease
  PROMOTE   work_node_update(id=goal, priority=P0): what does the reply say?
  STATUS    work_parallel_status: what does the diagnosis say?
  RELEASE   the call the reply gave, as it is (only when it gave one)
Recorded: the replies, the P0 goal row, the notice main got, and when a P0 fork started.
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
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)

root = pathlib.Path(tempfile.mkdtemp(prefix='p0-takeover-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
# Nothing of the live session reaches this process's imports or its children.
for key in [key for key in os.environ if key.upper().startswith('CIEL_RUNTIME_')]:
    del os.environ[key]
os.environ.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_TEST_ISOLATED='1', TEMP=str(tmp), TMP=str(tmp))
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402
from ciel_runtime_support.work_parallel import WorkParallelStore  # noqa: E402

(ws / 'fixture.txt').write_text('p0 takeover fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
PROMPTS = {}
MAIN = {}
FORK_HOLD = threading.Event()      # the first fork's request stays open until main took over
P0_HOLD = threading.Event()        # the P0 fork's request stays open until the run ends
LEAF = 'Fix the hotfix path'
STEPS = ('TAKEOVER', 'PROMOTE', 'STATUS', 'RELEASE')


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


def user_texts(messages):
    """Text a user row carries outside tool results (prompts, wakes, hook feedback)."""
    for message in messages:
        if message.get('role') != 'user':
            continue
        content = message.get('content')
        if isinstance(content, str):
            yield content
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get('type') == 'text' and isinstance(block.get('text'), str):
                    yield block['text']


def block_text(content):
    """The text of a tool result: its string, or its text blocks joined."""
    if isinstance(content, str):
        return content
    return '\n'.join(block.get('text', '') for block in content or []
                     if isinstance(block, dict) and block.get('type') == 'text')


def tool_result(messages, call_id):
    """The latest result sent back for one scripted call, or None."""
    found = None
    for message in messages:
        content = message.get('content')
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get('type') == 'tool_result' and block.get('tool_use_id') == call_id:
                found = {'text': block_text(block.get('content')), 'is_error': bool(block.get('is_error'))}
    return found


def transcript_results():
    """What claude wrote into its own transcripts for every scripted call (main and forks)."""
    found = {}
    for path in sorted(ccfg.rglob('*.jsonl')):
        try:
            lines = path.read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                content = (json.loads(line).get('message') or {}).get('content')
            except (ValueError, AttributeError):
                continue
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get('type') == 'tool_result' and str(
                        block.get('tool_use_id', '')).startswith('fixture_'):
                    found[block['tool_use_id'][len('fixture_'):]] = {
                        'text': block_text(block.get('content')), 'is_error': bool(block.get('is_error')),
                        'transcript': path.name}
    return found


def ledger_path():
    found = sorted(cfg.rglob('work-parallel.json')) + [p.with_suffix('.json') for p in sorted(cfg.rglob('work-parallel.db'))]
    return found[0] if found else cfg / 'work-parallel.json'


def leases():
    try:
        return WorkParallelStore(ledger_path()).read().get('leases') or {}
    except Exception:
        return {}


def lease_state(lease_id):
    return (leases().get(lease_id) or {}).get('state')


def first_lease():
    """The lease of the fork main takes over: the oldest one of leaf A."""
    rows = [lease for lease in leases().values() if lease.get('role') == 'worker']
    return min(rows, key=lambda row: row.get('created_at') or 0) if rows else {}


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
        have = lambda step: tool_result(messages, 'fixture_' + step) is not None
        want = lambda suffix: next((n for n in tool_names if n == suffix or n.endswith('__' + suffix)), None)
        hdr = {k.lower(): v for k, v in headers.items() if k.lower().startswith('x-claude-code')}
        agent_id = hdr.get('x-claude-code-agent-id')
        cls = (hdr.get('x-claude-code-request-class') or '').lower()
        fork = bool(agent_id) and 'Assignment JSON:' in blob
        with LOCK:
            EVENTS.append({'at': round(time.time(), 2), 'agent_id': agent_id, 'request_class': cls, 'fork': fork, 'msgs': len(messages)})
        if cls and cls not in ('main', 'subagent'):
            return ('text', 'Fixture summary.')

        def search(step, *names):
            if all(want(name) for name in names) or 'ToolSearch' not in tool_names or have(step):
                return None
            return ('tool', 'fixture_' + step, 'ToolSearch',
                    {'query': 'select:' + ','.join('mcp__ciel-runtime-router__' + name for name in names)})
        if fork:
            try:
                assignment = json.JSONDecoder().raw_decode(blob.rsplit('Assignment JSON:', 1)[1].strip())[0]
            except (ValueError, IndexError):
                assignment = {}
            p0 = 'Execute exactly this P0 Work assignment' in blob
            with LOCK:
                PROMPTS.setdefault('p0' if p0 else 'first', {'at': time.time(), 'lease_id': assignment.get('lease_id'),
                                                            'item_id': assignment.get('item_id'), 'agent_id': agent_id})
            if not p0:
                FORK_HOLD.wait(300)
                return ('text', 'FIRST-FORK-DONE')
            P0_HOLD.wait(300)
            return ('text', 'P0-FORK-DONE')
        if agent_id:
            return ('text', 'OTHER-AGENT')
        session_id = re.search(r'"session_id"\s*:\s*"([^"]+)"', blob + '\n' + system_blob)
        session_id = session_id.group(1) if session_id else ''
        loaded = search('search', 'work_plan_set', 'work_execute', 'work_node_update', 'work_parallel_event', 'work_parallel_status')
        if loaded:
            return loaded
        if not have('plan'):
            return ('tool', 'fixture_plan', want('work_plan_set'), {
                'session_id': session_id, 'goal': 'Hotfix goal', 'priority': 'P1', 'children': [{'title': 'Phase 1', 'children': [
                    {'title': LEAF}, {'title': 'Release', 'waiting_on': 'Fix the hotfix path and main check'}]}]})
        if not have('exec'):
            return ('tool', 'fixture_exec', want('work_execute'), {'session_id': session_id, 'user_confirmed': True})
        texts = list(user_texts(messages))
        for step in STEPS:
            if not any(text.strip() == step for text in texts):
                break
            key = step.lower()
            if have(key):
                continue
            lease = first_lease()
            if step == 'TAKEOVER':
                return ('tool', 'fixture_takeover', want('work_parallel_event'), {
                    'session_id': session_id, 'event': 'main_takeover', 'lease_id': lease.get('id'), 'reason': 'fork failed; main finishes it'})
            if step == 'PROMOTE':
                return ('tool', 'fixture_promote', want('work_node_update'), {'session_id': session_id, 'id': MAIN['root'], 'priority': 'P0'})
            if step == 'STATUS':
                return ('tool', 'fixture_status', want('work_parallel_status'), {'session_id': session_id})
            promoted = tool_result(messages, 'fixture_promote') or {'text': ''}
            found = re.search(r'\{\\?"event\\?": \\?"main_takeover_release\\?".*?\}', promoted['text'])
            if not found:
                return ('text', 'NO-HANDOVER-IN-THE-REPLY')
            call = json.loads(found.group(0).replace('\\"', '"'))
            return ('tool', 'fixture_release', want('work_parallel_event'), {'session_id': session_id, **call, 'reason': 'hand the P0 leaf to a fork'})
        return ('text', 'Fixture ready.')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 100})
        try:
            out = self.reply(body, self.headers)
        except Exception as error:
            with LOCK:
                EVENTS.append({'error': f'{type(error).__name__}: {error}'[:300]})
            out = ('text', 'STUB-ERROR')
        if out[0] == 'tool':
            _, call_id, name, inputs = out
            block = {'type': 'tool_use', 'id': call_id, 'name': name, 'input': inputs}
            reason = 'tool_use'
        else:
            block = {'type': 'text', 'text': out[1]}
            reason = 'end_turn'
        # One id per answer: claude merges assistant rows that share a message id.
        msg = {'id': 'msg_fixture_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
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
# The isolated launch must leave the live hooks/statusline settings alone.
guard = [pathlib.Path.home() / '.claude/settings.json']


def hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in guard}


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
result = {'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'checks': {}}
checks = result['checks']
session = None
STAMPS = {}


def goal_row():
    """The P0 lane's row for the goal, as the web console reads it."""
    import urllib.parse
    import urllib.request
    url = f'http://127.0.0.1:{rp}/ca/work/api/v1/parallel?session_id=' + urllib.parse.quote(result['session_id'])
    with urllib.request.urlopen(url, timeout=20) as answer:
        view = json.loads(answer.read().decode('utf-8'))
    lane = next(row for row in view['priority_diagnosis']['rows'] if row['priority'] == 'P0')
    return next((row for row in lane.get('goals') or [] if row['root_id'] == MAIN['root']), None)


def step(name, seconds=60):
    """Type one word and wait until the transcript holds main's result for it."""
    STAMPS[name] = time.time()
    session.write(name.encode() + b'\r')
    return wait_for(lambda: transcript_results().get(name.lower()), seconds)


try:
    script = root / 'launch.cmd'
    script.write_text('@echo off\ncd /d "' + str(ws) + '"\n"' + sys.executable + '" "' + str(SOURCE / 'ciel_runtime.py')
                      + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check '
                      + '--dangerously-skip-permissions -- --debug\n', encoding='utf-8')
    session = WindowsConPtySession(['cmd.exe', '/c', str(script)], env,
                                   log=lambda *_: None, mirror_output=False, forward_stdin=False)
    health = wait_for(lambda: next(iter(cfg.rglob('work-mode-health/*.json')), None), 150)
    if not health:
        (OUT / 'terminal.raw').write_bytes(session.output_tail())
        raise RuntimeError('No native mode observation')
    result['session_id'] = json.loads(health.read_text(encoding='utf-8'))['session_id']
    MAIN['root'] = 'n1'
    session.write(b'plan the hotfix now\r')
    wait_for(lambda: 'first' in PROMPTS and first_lease().get('state') == 'running', 150)
    checks['first_fork_running'] = first_lease().get('state') == 'running'
    held = first_lease()
    result['takeover'] = step('TAKEOVER')
    FORK_HOLD.set()
    wait_for(lambda: (first_lease().get('terminal') or {}).get('reason') == 'main_takeover', 30)
    checks['main_holds_the_leaf'] = (first_lease().get('terminal') or {}).get('reason') == 'main_takeover'
    time.sleep(4)
    result['promote'] = step('PROMOTE')
    time.sleep(12)
    result['leases_12s_after_promote'] = [{k: row.get(k) for k in ('id', 'item_id', 'state', 'dispatch_name')} for row in leases().values()]
    checks['no_second_worker_on_mains_leaf'] = len(leases()) == 1
    result['goal_row_after_promote'] = goal_row()
    result['status'] = step('STATUS')
    reply = (result['promote'] or {}).get('text', '')
    answer = json.loads(reply) if reply.startswith('{') else {}
    result['promote_answer'] = answer
    row = result['goal_row_after_promote'] or {}
    checks['reply_does_not_claim_a_dispatch'] = answer.get('dispatch') == 'none'
    checks['reply_names_the_leaf_and_the_handover'] = (held.get('item_id', '?') in answer.get('dispatch_reason', '')
                                                       and held.get('id', '?') in answer.get('dispatch_hint', ''))
    checks['diagnosis_says_main_holds_it'] = (row.get('state'), row.get('code'), row.get('runnable')) == ('blocked', 'main_takeover', 0)
    checks['model_status_says_so_too'] = 'main took its runnable leaf over' in (result['status'] or {}).get('text', '')
    # What claude really sent to the model: its own record of the request blocks.
    sent = set()
    for path in ccfg.rglob('*.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines() if 'subagents' not in str(path) else []:
            if 'no P0 fork (' in line and json.loads(line).get('type') == 'api-request-blob':
                sent |= {text for text in strings(json.loads(line).get('message')) if 'no P0 fork (' in text}
    result['notices'] = sorted(sent)
    checks['main_got_one_notice_with_the_handover'] = sum(
        'no P0 fork (main_takeover)' in text and 'main_takeover_release' in text for text in result['notices']) == 1
    result['release'] = step('RELEASE', 30)
    started = wait_for(lambda: PROMPTS.get('p0'), 90)
    if started:
        result['seconds_from_release_to_p0_fork'] = round(started['at'] - STAMPS['RELEASE'], 1)
    checks['p0_fork_starts_after_the_handover'] = bool(started) and started['item_id'] == held.get('item_id')
    wait_for(lambda: any(str(row.get('dispatch_name')).startswith('work-p0-') and row.get('state') == 'running' for row in leases().values()), 30)
    result['leases_end'] = [{k: row.get(k) for k in ('id', 'item_id', 'state', 'dispatch_name')} for row in leases().values()]
    result['prompts'] = PROMPTS
    result['errors'] = [e for e in EVENTS if 'error' in e]
finally:
    P0_HOLD.set()
    FORK_HOLD.set()
    if session:
        try:
            (OUT / 'terminal.raw').write_bytes(session.output_tail())
            session.write(b'/exit\r')
            time.sleep(2)
        except Exception:
            pass
        kill_session(session)
    server.shutdown()
    checks['guard_unchanged'] = before == hashes()
    result['requests'] = len(EVENTS)
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'checks': checks, 'failed': [k for k, v in checks.items() if not v],
                      'seconds_from_release_to_p0_fork': result.get('seconds_from_release_to_p0_fork'),
                      'leases': result.get('leases_end'), 'errors': result.get('errors')}, ensure_ascii=False, indent=1))
