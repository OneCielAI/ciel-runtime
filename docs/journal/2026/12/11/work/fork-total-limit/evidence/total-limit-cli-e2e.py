"""P1–P5 total fork limit: real-launcher E2E (isolated config, loopback stub only).

User 2026-12-11: P0 always gets a new fork; P1–P5 together run at most
work_parallel_total_limit forks per session (default 2); where fewer slots are
free than items wait, the higher priority runs first.

A real ciel-runtime launch (router, Claude Code, the ciel-work mod) gets four
executing goals queued in this order: P5 (active), P3, P1, P0, one leaf each,
every start delay 0. Each fork's model request is held open (the fork keeps
running), so slots stay in use.
  1. With the default total 2, the host reserves P1 and P3 (higher first; the
     P5 queued first waits) and the P0 fork starts as well.
  2. The diagnosis says "P1-P5 total 2/2"; the setting row shows 2.
  3. work_parallel_total_limit is set to 3 with ciel-runtimectl; the P5 item is
     reserved at a later pump.
With --hold the session stays up for the web console screenshots.

usage: python total-limit-cli-e2e.py <source tree> <evidence dir> [--hold]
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
root = pathlib.Path(tempfile.mkdtemp(prefix='total-limit-e2e-'))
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
FORK_HOLD_S = 900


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
        # Keep the fork running: its request stays open until the driver ends.
        STOP.wait(FORK_HOLD_S)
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
    'work_parallel_start_delays': {'P0': 0, 'P1': 0, 'P2': 0, 'P3': 0, 'P4': 0, 'P5': 0},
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
        compact = re.sub(r'\s+', '', ANSI.sub(b'', text.encode('utf-8')).decode('utf-8', 'replace'))
        if 'Yes,Itrustthisfolder' in compact or 'Yes, I accept' in text:
            # This Claude Code build highlights "No, exit" first: move to Yes.
            if '❯No,exit' in compact[-400:]:
                session.write(b'\x1b[B')
                time.sleep(0.5)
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

    def settings_row():
        status, view = rest('GET', '/ca/work/api/v1/settings?session_id=' + urllib.parse.quote(sid))
        return next((row for row in view.get('settings', []) if row['key'] == 'work_parallel_total_limit'), None)
    result['setting_before'] = settings_row()

    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_parallel import WorkParallelStore
    store = session_work_plan_store(ws_state, sid)

    def node(ident, parent, title, priority=None):
        row = {'id': ident, 'parent_id': parent, 'title': title, 'status': 'pending', 'note': '', 'progress': '',
               'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [], 'urgent': False,
               'created_at': float(int(ident[1:]) if ident[1:].isdigit() else 1), 'updated_at': 1.0}
        if parent is None:
            row.update(priority=priority, phase='executing', status='in_progress')
        return row

    # Queue order: P5 (active), P3, P1, P0. Leaves: n2 (P5), n4 (P3), n6 (P1), n8 (P0).
    def seed(doc):
        doc.update(phase='executing', active_root='n1', nodes=[
            node('n1', None, 'P5 goal queued first', 'P5'), node('n2', 'n1', 'P5 task'),
            node('n3', None, 'P3 goal', 'P3'), node('n4', 'n3', 'P3 task'),
            node('n5', None, 'P1 goal', 'P1'), node('n6', 'n5', 'P1 task'),
            node('n7', None, 'P0 goal', 'P1'), {**node('n8', 'n7', 'P0 task'), 'waiting_on': 'fixture: released later'},
        ])
    store.transaction(seed)
    stamp('seeded', queue='n1 P5, n3 P3, n5 P1, n7 (P0 after ctl priority; its leaf waits)')

    def ctl(*argv):
        done = subprocess.run([sys.executable, str(SOURCE / 'ciel_runtime.py'), 'work', *argv, '--session', sid, '--json'],
                              env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
        return {'rc': done.returncode, 'stdout': done.stdout[-800:], 'stderr': done.stderr[-400:]}
    result['ctl_priority_p0'] = ctl('priority', 'n7', 'P0', '--expected-version', str(store.read()['version']))
    stamp('ctl_priority_p0', rc=result['ctl_priority_p0']['rc'], out=result['ctl_priority_p0']['stdout'][:200])

    def ledger_path():
        found = [p for p in cfg.rglob('work-parallel.db')] + [p for p in cfg.rglob('work-parallel.json')]
        return found[0].with_name('work-parallel.json') if found else cfg / 'work-parallel.json'

    def active():
        try:
            leases = WorkParallelStore(ledger_path()).read()['leases']
        except Exception:  # noqa: BLE001
            return {}
        return {r['item_id']: {'id': r['id'], 'priority': r['priority'], 'state': r['state'], 'slot': r['slot'],
                               'host_id': r['host_id']}
                for r in leases.values() if r['scope'] == sid and r['slot']}

    two = wait_for('P1 and P3 items reserved', lambda: (lambda a: a if {'n4', 'n6'} <= set(a) else None)(active()), 240)
    stamp('reserved_first', items=sorted(two))
    # The total 2 is full now; release the P0 goal's leaf: P0 must start anyway.
    def release(doc):
        for row in doc['nodes']:
            if row['id'] == 'n8':
                row['waiting_on'] = ''
    store.transaction(release)
    stamp('p0_released')
    p0 = wait_for('P0 item reserved beside a full total', lambda: (lambda a: a if 'n8' in a else None)(active()), 180)
    stamp('p0_reserved', items=sorted(p0))
    result['p0_reserved_beside'] = sorted(p0)
    # Several more pumps: the P5 item must stay unreserved under the total 2.
    time.sleep(75)
    held = active()
    result['under_total_2'] = held
    stamp('under_total_2', items=sorted(held))
    status, parallel = rest('GET', '/ca/work/api/v1/parallel?session_id=' + urllib.parse.quote(sid))
    diag = (parallel.get('priority_diagnosis') or {}) if isinstance(parallel, dict) else {}
    result['diagnosis'] = {'status': status, 'summary': diag.get('summary'), 'total': diag.get('total'),
                           'device': (parallel.get('device') or {}) if isinstance(parallel, dict) else None,
                           'total_limit': parallel.get('total_limit') if isinstance(parallel, dict) else None}
    stamp('diagnosis', summary=diag.get('summary'), total=diag.get('total'))
    (OUT / 'parallel-total-2.json').write_text(json.dumps(parallel, indent=2, ensure_ascii=False)[:200000], encoding='utf-8')
    session.write(b'/work-mode parallel')
    time.sleep(1)
    session.write(b'\r')
    time.sleep(4)
    snap('screen-02-parallel-total-2')

    result['ctl_set'] = ctl('set', 'work_parallel_total_limit', '3')
    stamp('ctl_set', rc=result['ctl_set']['rc'])
    result['setting_after'] = settings_row()
    third = wait_for('the P5 item reserved after the total became 3',
                     lambda: (lambda a: a if 'n2' in a else None)(active()), 240)
    result['under_total_3'] = third
    stamp('under_total_3', items=sorted(third))
    time.sleep(3)
    snap('screen-03-total-3')
    p15 = lambda rows: sorted(item for item, row in rows.items() if item != 'n8')
    result['checks'] = {
        'setting_default_2': (result['setting_before'] or {}).get('value') == 2,
        'higher_first_p1_p3_not_p5': p15(held) == ['n4', 'n6'],
        # Run 2 (e2e-run2): the P0 fork's turn had ended by the later snapshot;
        # the proof is the P0 reservation while P1 and P3 held the total.
        'p0_runs_beside_the_total': {'n4', 'n6', 'n8'} <= set(result['p0_reserved_beside']),
        'diagnosis_names_total_2_of_2': (result['diagnosis']['total'] or {}).get('limit') == 2
                                         and (result['diagnosis']['total'] or {}).get('active') == 2
                                         and str(result['diagnosis']['summary'] or '').startswith('P1-P5 total 2/2'),
        'ctl_priority_p0_ok': result['ctl_priority_p0']['rc'] == 0,
        'ctl_set_ok': result['ctl_set']['rc'] == 0,
        'setting_now_3': (result['setting_after'] or {}).get('value') == 3,
        'p5_started_after_raise': p15(third) == ['n2', 'n4', 'n6'],
    }
    result['ok'] = all(result['checks'].values())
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
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'under_total_2', 'under_total_3', 'diagnosis',
                                                  'guard_unchanged')}, ensure_ascii=False), flush=True)
