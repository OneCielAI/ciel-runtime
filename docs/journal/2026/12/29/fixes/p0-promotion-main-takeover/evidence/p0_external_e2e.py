"""Isolated E2E: a goal raised to P0 from OUTSIDE main (the ctl command, the same REST command the web console posts).

Real launcher + claude CLI + ciel-work mods, loopback stub upstream, fake key.
Usage: p0_external_e2e.py SOURCE OUT

Main plans three P1 goals and starts none, so only a P0 activation can start a fork.
  1 idle:  main has been idle for 80 s, then goal 1 is raised to P0 with ctl
  2 busy:  main's own answer is held open (HOLD), then goal 2 is raised
  3 fresh: main's turn just ended, then goal 3 is raised
Recorded: seconds from the end of the ctl command to the P0 fork's first model request.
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
import urllib.parse
import urllib.request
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
MAIN_HOLD = threading.Event()      # main's answer to HOLD stays open: main is busy
P0_HOLD = threading.Event()        # the P0 fork's request stays open until the run ends
GOALS = ('Idle goal', 'Busy goal', 'Fresh goal')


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
            with LOCK:
                PROMPTS.setdefault(assignment.get('item_id'), {'at': time.time(), 'lease_id': assignment.get('lease_id'),
                                                               'p0': 'Execute exactly this P0 Work assignment' in blob})
            P0_HOLD.wait(600)
            return ('text', 'P0-FORK-DONE')
        if agent_id:
            return ('text', 'OTHER-AGENT')
        session_id = re.search(r'"session_id"\s*:\s*"([^"]+)"', blob + '\n' + system_blob)
        session_id = session_id.group(1) if session_id else ''
        loaded = search('search', 'work_plan_set')
        if loaded:
            return loaded
        for index, goal in enumerate(GOALS):
            if not have(f'plan{index}'):
                return ('tool', f'fixture_plan{index}', want('work_plan_set'), {
                    'session_id': session_id, 'goal': goal, 'priority': 'P1',
                    'children': [{'title': 'Phase 1', 'children': [{'title': 'Do the ' + goal}]}]})
        if any(text.strip() == 'HOLD' for text in user_texts(messages)) and not MAIN_HOLD.is_set():
            MAIN['held_at'] = time.time()
            MAIN_HOLD.wait(300)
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


def ctl(*args):
    """ciel-runtimectl from this source tree, on the isolated config."""
    done = subprocess.run([sys.executable, str(SOURCE / 'ciel_runtime.py'), 'work', *args], cwd=str(ws), env=env,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    return {'args': list(args), 'exit': done.returncode, 'stdout': done.stdout.strip(),
            'stderr': done.stderr.strip()[-600:]}


before = hashes()
result = {'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'checks': {}}
checks = result['checks']
session = None
STAMPS = {}


def raise_goal(name, root_id, item_id, seconds=100):
    """ctl raises the goal; how long until its P0 fork sends its first request?"""
    url = f'http://127.0.0.1:{rp}/ca/work/api/v1/board?session_id=' + urllib.parse.quote(result['session_id'])
    with urllib.request.urlopen(url, timeout=20) as answer:
        board = json.loads(answer.read().decode('utf-8'))
    board = board.get('board') or board
    asked = ctl('priority', root_id, 'P0', '--session', result['session_id'], '--expected-version', str(board['version']))
    done = time.time()
    while time.time() < done + seconds and not PROMPTS.get(item_id):
        time.sleep(0.25)
    prompt = PROMPTS.get(item_id)
    lease = next((row for row in leases().values() if row.get('item_id') == item_id), {})
    result[name] = {'ctl': asked, 'lease': {k: lease.get(k) for k in ('id', 'state', 'dispatch_name')},
                    'seconds_to_first_request': round(prompt['at'] - done, 1) if prompt else None}
    print(name, json.dumps(result[name], ensure_ascii=False)[:900], flush=True)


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
    session.write(b'plan three goals now\r')
    wait_for(lambda: 'plan2' in transcript_results(), 120)
    roots = [re.search(r'Plan for goal (n\d+) saved', transcript_results()[f'plan{index}']['text']).group(1)
             for index in range(3)]
    items = ['n' + str(int(root_id[1:]) + 2) for root_id in roots]
    time.sleep(80)
    raise_goal('idle', roots[0], items[0])
    session.write(b'HOLD\r')
    wait_for(lambda: MAIN.get('held_at'), 40)
    time.sleep(6)
    raise_goal('busy', roots[1], items[1])
    MAIN_HOLD.set()
    time.sleep(5)
    raise_goal('fresh', roots[2], items[2])
    for name in ('idle', 'busy', 'fresh'):
        took = result[name]['seconds_to_first_request']
        checks[name + '_p0_fork_starts_within_10s'] = took is not None and took <= 10
    result['prompts'] = PROMPTS
    result['errors'] = [e for e in EVENTS if 'error' in e]
finally:
    P0_HOLD.set()
    MAIN_HOLD.set()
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
                      'seconds': {name: (result.get(name) or {}).get('seconds_to_first_request') for name in ('idle', 'busy', 'fresh')},
                      'errors': result.get('errors')}, ensure_ascii=False, indent=1))
