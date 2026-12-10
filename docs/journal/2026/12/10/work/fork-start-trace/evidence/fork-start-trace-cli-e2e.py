"""Fork start trace on the Work board: real-launcher E2E (isolated config, loopback stub only).

User 2026-12-10: once a dispatched fork's start delay applies, the board records
the real start time. This run checks node n3's fork_starts over REST and
ciel-runtimectl after the delayed fork binds, and with --hold keeps the live
session so the web Work console can be screenshot.

Based on the per-priority fork start delay E2E:

User requirement 2026-12-10: a dispatched fork waits its priority's start delay
with its slot reserved, then starts. A real ciel-runtime launch (router, Claude
Code, the ciel-work mod) gets an executing unranked goal (P3 by default) and a
P3 delay of 20 s set over REST; the mod's pump reserves the item, holds it, and
the fork's first model request reaches the stub only after the delay.


User 2026-12-10 (Celly): a restarted CLI whose items are all waiting or blocked,
with main and the forks idle, must get the gate checker without a person turn.
Celly had instructions stored for an older instruction epoch (the epoch advances
with every fork run or released wait), so 6785b35's session-start check, which
went on only with instructions for the current epoch, stopped.

A. First launch: board seeded with waiting items, interval 1 minute, nobody types.
   Expected: main is asked for instructions with no person turn; main stores
   them; round 1 runs and main gets the report.
B. /exit; while no router runs, the stored instructions are made stale (the
   instruction epoch moves one ahead, as fork runs do); relaunch with --continue.
   Expected: main is asked again with no person turn; round 2 runs.
If an expectation does not come, a person turn follows and what it does is recorded.

usage: python start-delay-cli-e2e.py <source tree> <evidence dir>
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
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding='utf-8', errors='replace')
SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
HOLD = '--hold' in sys.argv
# The previous process ran Work forks (Ganti did): its stored fork epoch is not
# the new process's '0'. Written while no router runs, before the relaunch.
PRIOR_FORKS = '--prior-forks' in sys.argv
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='start-delay-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('gate checker fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'],
             ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
STOP = threading.Event()
EVENTS = []          # ordered timeline of what the stub saw and what the driver did
ACTOR_CALLS = []     # gate actor tool calls (operation, round_id)
MAIN_GATE_CALLS = []  # main's gate tool calls
INSTRUCTIONS_TEXT = 'Fixture: for each item read fixture.txt and its release_hint lookup; report met/unmet with the line.'


def stamp(kind, **fields):
    row = {'t': round(time.time() - T0, 1), 'kind': kind, **fields}
    with LOCK:
        EVENTS.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)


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


def first_json(text):
    """The first decodable JSON object inside text."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{', text):
        try:
            value, _ = decoder.raw_decode(text[match.start():])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def tool_results(message):
    out = {}
    if isinstance(message.get('content'), list):
        for block in message['content']:
            if isinstance(block, dict) and block.get('type') == 'tool_result':
                out[block.get('tool_use_id')] = '\n'.join(strings(block.get('content')))
    return out


def last_user(body):
    """Every user message after the last assistant message, as one message.

    Claude Code sends the typed prompt and its attachments (skills, date) as
    separate trailing user messages.
    """
    trailing = []
    for message in reversed(body.get('messages') or []):
        if message.get('role') != 'user':
            break
        trailing.insert(0, message)
    content = []
    for message in trailing:
        value = message.get('content')
        content.extend(value if isinstance(value, list) else [{'type': 'text', 'text': str(value or '')}])
    return {'role': 'user', 'content': content}


def gate_tool(body):
    for tool in body.get('tools') or []:
        name = tool.get('name', '')
        if name.endswith('__work_side_gate_check'):
            return name
    return None



FORK_REQUESTS = []


def main_reply(body):
    message = last_user(body)
    text = '\n'.join(strings(message.get('content')))
    blob = '\n'.join(strings(body.get('messages') or []))
    if 'Execute exactly this approved Work assignment' in blob:
        lease = (re.search(r'"lease_id"\s*:\s*"([0-9a-f]{32})"', blob) or [None, None])[1]
        item = (re.search(r'"item_id"\s*:\s*"(n\d+)"', blob) or [None, None])[1]
        if not any(r['lease_id'] == lease for r in FORK_REQUESTS):
            FORK_REQUESTS.append({'t': round(time.time() - T0, 1), 'wall': time.time(), 'lease_id': lease, 'item_id': item})
            stamp('fork_first_request', lease_id=lease, item_id=item)
        return [{'type': 'text', 'text': 'Fixture fork: nothing to change.'}], 'end_turn'
    if 'hello start delay' in text:
        stamp('main_person_turn')
    return [{'type': 'text', 'text': 'Fixture ready.'}], 'end_turn'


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

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 100})
        try:
            blocks, stop = main_reply(body)
        except Exception as error:  # noqa: BLE001 - the stub reports, never crashes the run
            stamp('stub_error', error=repr(error))
            blocks, stop = [{'type': 'text', 'text': 'Fixture ready.'}], 'end_turn'
        msg = {'id': 'msg_' + uuid.uuid4().hex[:12], 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
               'content': blocks, 'stop_reason': stop, 'stop_sequence': None,
               'usage': {'input_tokens': 100, 'output_tokens': 25}}
        if not body.get('stream'):
            return self.sendj(msg)
        block = blocks[0]
        is_tool = block['type'] == 'tool_use'
        initial = {**block, 'input': {}} if is_tool else {'type': 'text', 'text': ''}
        delta = ({'type': 'input_json_delta', 'partial_json': json.dumps(block['input'], ensure_ascii=False)} if is_tool
                 else {'type': 'text_delta', 'text': block['text']})
        events = [
            ('message_start', {'type': 'message_start', 'message': {**msg, 'content': [], 'stop_reason': None}}),
            ('content_block_start', {'type': 'content_block_start', 'index': 0, 'content_block': initial}),
            ('content_block_delta', {'type': 'content_block_delta', 'index': 0, 'delta': delta}),
            ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
            ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': stop, 'stop_sequence': None},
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


ANSI = re.compile(rb'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]')


def screen_text(raw):
    text = ANSI.sub(b'', raw).decode('utf-8', 'replace').replace('\r', '\n')
    return '\n'.join(line.rstrip() for line in text.split('\n') if line.strip())


up, rp = free_port(), free_port()
server = ThreadingHTTPServer(('127.0.0.1', up), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
(cfg / 'config.json').write_text(json.dumps({
    'current_provider': 'cielairouter', 'language': 'en', 'work_mode': True,
    'work_auto_continue': False, 'work_plan_approval_ask': False,
    'work_side_intake': {'enabled': False}, 'work_gate_check': {'enabled': False},
    'providers': {'cielairouter': {'base_url': f'http://127.0.0.1:{up}', 'api_key': 'fixture-not-real',
                                   'current_model': 'stub-model', 'context_window': 200000, 'max_output_tokens': 8192}},
}), encoding='utf-8')
(ccfg / '.claude.json').write_text(json.dumps({
    'hasCompletedOnboarding': True, 'numStartups': 3, 'bypassPermissionsModeAccepted': True,
    'projects': {str(ws): {'hasTrustDialogAccepted': True, 'allowedTools': []}},
}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(
    CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(rp), CIEL_RUNTIME_TEST_ISOLATED='1',
    CLAUDE_CONFIG_DIR=str(ccfg), TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_STARTUP_AUTO_ANSWER='1',
    DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1',
)
guard = [pathlib.Path.home() / '.claude/settings.json', pathlib.Path.home() / '.claude.json']


def hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in guard}


def rest(method, path, body=None):
    data = None if body is None else json.dumps(body).encode('utf-8')
    request = urllib.request.Request(f'http://127.0.0.1:{rp}{path}', data=data, method=method,
                                     headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def set_setting(sid, key, value):
    status, current = rest('GET', '/ca/work/api/v1/settings?session_id=' + urllib.parse.quote(sid))
    assert status == 200, current
    status, result = rest('POST', '/ca/work/api/v1/commands/settings-update', {
        'session_id': sid, 'key': key, 'value': value, 'operation_id': uuid.uuid4().hex,
        'expected_settings_fingerprint': current['settings_fingerprint']})
    stamp('setting', key=key, value=value, status=status, ok=result.get('ok'))
    assert status == 200 and result.get('ok') is not False, result
    return result


before = hashes()
script = root / 'launch.cmd'
script.write_text(
    '@echo off\ncd /d "' + str(ws) + '"\n"' + sys.executable + '" "' + str(SOURCE / 'ciel_runtime.py')
    + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check --dangerously-skip-permissions\n',
    encoding='utf-8')
session = None
result = {'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'upstream_port': up}


def snap(name):
    raw = session.output_tail()
    (OUT / (name + '.raw')).write_bytes(raw)
    (OUT / (name + '.txt')).write_text(screen_text(raw)[-12000:], encoding='utf-8')


def wait_for(label, predicate, seconds):
    end = time.time() + seconds
    while time.time() < end:
        value = predicate()
        if value:
            stamp('reached', label=label)
            return value
        time.sleep(0.5)
    stamp('timeout', label=label)
    raise RuntimeError('timed out waiting for ' + label)


DELAY = 20
try:
    session = WindowsConPtySession(['cmd.exe', '/c', str(script)], env, log=lambda *_: None,
                                   mirror_output=False, forward_stdin=False)
    end = time.time() + 150
    health = None
    while time.time() < end:
        found = list(cfg.rglob('work-mode-health/*.json'))
        if found:
            health = found[0]
            break
        text = session.output_tail().decode('utf-8', 'replace')
        if 'Yes, I trust this folder' in text or 'Yes, I accept' in text:
            session.write(b'\r')
        time.sleep(1)
    if not health:
        raise RuntimeError('no native mode observation')
    first = json.loads(health.read_text(encoding='utf-8'))
    sid = first['session_id']
    ws_state = health.parent.parent
    result.update(session_id=sid, workspace_state=str(ws_state))
    stamp('launched', session_id=sid)
    time.sleep(5)
    snap('screen-01-launched')

    set_setting(sid, 'work_parallel_start_delay_p3', str(DELAY))
    status, settings_view = rest('GET', '/ca/work/api/v1/settings?session_id=' + urllib.parse.quote(sid))
    result['delay_settings'] = {row['key']: row['value'] for row in settings_view.get('settings', [])
                                if row['key'].startswith('work_parallel_start_delay_')}

    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_parallel import WorkParallelStore
    from ciel_runtime_support.work_parallel_receipts import coordination_store
    store = session_work_plan_store(ws_state, sid)

    def seed(doc):
        doc.update(phase='executing', active_root='n1', nodes=[
            {'id': 'n1', 'parent_id': None, 'title': 'Unranked fixture goal', 'status': 'in_progress', 'priority': '',
             'phase': 'executing', 'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
            {'id': 'n2', 'parent_id': 'n1', 'title': 'Fixture phase', 'status': 'pending', 'note': '', 'progress': '',
             'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [], 'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
            {'id': 'n3', 'parent_id': 'n2', 'title': 'Fixture task', 'status': 'pending', 'note': '', 'progress': '',
             'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [], 'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
        ])
    store.transaction(seed)
    seeded_wall = time.time()
    stamp('seeded', goal='n1 unranked, executing', leaf='n3')

    def ledger_path():
        found = [p for p in cfg.rglob('work-parallel.db')] + [p for p in cfg.rglob('work-parallel.json')]
        return found[0].with_name('work-parallel.json') if found else cfg / 'work-parallel.json'

    def reservation():
        try:
            leases = WorkParallelStore(ledger_path()).read()['leases']
        except Exception:  # noqa: BLE001
            return None
        rows = [r for r in leases.values() if r['item_id'] == 'n3']
        return rows[0] if rows else None

    lease = wait_for('n3 reserved by the host pump', reservation, 150)
    reserved_seen = time.time()
    run = (coordination_store(WorkParallelStore(ledger_path())).read().get('runs') or {}).get(lease['id']) or {}
    reserved_at = run.get('reserved_at') or reserved_seen
    result['reservation'] = {'lease_id': lease['id'], 'priority': lease['priority'], 'state': lease['state'],
                             'slot': lease['slot'], 'host_id': lease['host_id'],
                             'reserved_at_s': round(reserved_at - T0, 1)}
    stamp('reserved', **result['reservation'])
    time.sleep(3)
    session.write(b'/work-mode parallel')
    time.sleep(1)
    session.write(b'\r')
    time.sleep(4)
    snap('screen-02-waiting')
    mid = reservation()
    result['while_waiting'] = {'state': mid and mid['state'], 'host_id': mid and mid['host_id'],
                               'fork_requests': len(FORK_REQUESTS), 'elapsed_since_reserve_s': round(time.time() - reserved_at, 1)}
    stamp('while_waiting', **result['while_waiting'])
    first_fork = wait_for('the fork\'s first model request', lambda: FORK_REQUESTS[0] if FORK_REQUESTS else None, 120)
    bound = wait_for('lease bound to the fork', lambda: (lambda r: r if r and r['host_id'] else None)(reservation()), 60)
    result['fork'] = {'first_request_s': first_fork['t'], 'lease_id': first_fork['lease_id'],
                      'delay_observed_s': round(first_fork['wall'] - reserved_at, 1), 'configured_delay_s': DELAY,
                      'bound_host': bound['host_id'], 'lease_state': bound['state']}
    stamp('fork', **result['fork'])

    def board_trace():
        status, board_view = rest('GET', '/ca/work/api/v1/board?session_id=' + urllib.parse.quote(sid))
        node = next((n for n in board_view.get('nodes', []) if n.get('id') == 'n3'), {})
        rows = node.get('fork_starts') or []
        return (status, board_view, rows) if rows and rows[-1].get('started_at') else None
    status, board_view, rows = wait_for('board fork_starts started_at', board_trace, 30)
    row = rows[-1]
    ctl = subprocess.run([sys.executable, str(SOURCE / 'ciel_runtime.py'), 'work', 'item', 'n3', '--session', sid, '--json'],
                         env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
    try:
        ctl_rows = json.loads(ctl.stdout)['node'].get('fork_starts')
    except Exception:  # noqa: BLE001
        ctl_rows = {'rc': ctl.returncode, 'stdout': ctl.stdout[-400:], 'stderr': ctl.stderr[-400:]}
    result['trace'] = {
        'rest_status': status, 'board_version': board_view.get('version'), 'row': row,
        'dispatched_minus_reserved_s': round(row['dispatched_at'] - reserved_at, 2),
        'scheduled_minus_dispatched_s': round(row['scheduled_at'] - row['dispatched_at'], 2),
        'started_minus_dispatched_s': round(row['started_at'] - row['dispatched_at'], 2),
        'first_fork_request_minus_started_s': round(first_fork['wall'] - row['started_at'], 2),
        'ctl_matches_rest': ctl_rows == rows,
    }
    stamp('trace', **{k: v for k, v in result['trace'].items() if k != 'row'})
    (OUT / 'board-node-n3.json').write_text(json.dumps(next(n for n in board_view['nodes'] if n['id'] == 'n3'),
                                                       indent=2, ensure_ascii=False), encoding='utf-8')
    (OUT / 'ctl-work-item-n3.json').write_text(ctl.stdout, encoding='utf-8')
    time.sleep(3)
    snap('screen-03-started')
    result['ok'] = (result['while_waiting']['fork_requests'] == 0 and result['while_waiting']['host_id'] is None
                    and result['fork']['delay_observed_s'] >= DELAY and result['fork']['lease_id'] == lease['id'])
    t = result['trace']
    result['ok'] = bool(result['ok'] and t['row']['lease_id'] == lease['id'] and t['row']['start_delay_seconds'] == DELAY
                        and t['row']['priority'] == 'P3' and abs(t['scheduled_minus_dispatched_s'] - DELAY) < 0.01
                        and t['started_minus_dispatched_s'] >= DELAY and t['ctl_matches_rest'])
    if HOLD:
        (OUT / 'hold.json').write_text(json.dumps({'router_port': rp, 'session_id': sid}), encoding='utf-8')
        stamp('holding', router_port=rp)
        print(json.dumps({'holding': True, 'router_port': rp, 'session_id': sid}), flush=True)
        while not (OUT / 'release').exists():
            time.sleep(1)
except Exception as error:  # noqa: BLE001
    result['error'] = repr(error)
    if session:
        snap('screen-error')
finally:
    STOP.set()
    result['events'] = EVENTS
    if session:
        session.write(b'\x03\x03/exit\r')
        time.sleep(1)
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
        session.close()
    server.shutdown()
    after = hashes()
    result['guard_unchanged'] = before == after
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'delay_settings', 'reservation', 'while_waiting', 'fork', 'trace',
                                                  'guard_unchanged')}, ensure_ascii=False), flush=True)
