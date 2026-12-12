"""Explicit dispatch after the host already reserved the same item: real-launcher E2E.

Poseidon 2026-12-11: the host pump reserved n301 (P3, slot held during its start
delay) and main's explicit work_parallel_run for n301 was refused with
"active slot capacity reached for P3 (1/1)"; main then reported a stale slot and
asked for a model change. Isolated config under TEMP, loopback stub, fake key.

Flow: launch -> seed one executing P3 goal with one leaf (P3 start delay 120 s)
-> wait until the host reserves it (slot held, no fork yet) -> main calls
work_parallel_run for the same leaf -> record the tool result main receives.

usage: python dispatch-race-e2e.py <source tree> <evidence dir>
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

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding='utf-8', errors='replace')
SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='dispatch-race-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('dispatch race fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'],
             ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
PROMPT = 'FIXTURE-EXPLICIT-DISPATCH'
RUN_RESULTS = []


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


def main_reply(body):
    messages = body.get('messages') or []
    blob = '\n'.join(strings(messages))
    if 'Execute exactly this approved Work assignment' in blob or 'Execute only approved Work item' in blob:
        return [{'type': 'text', 'text': 'Fixture fork ending.'}], 'end_turn'
    last = messages[-1] if messages else {}
    results = [block for block in (last.get('content') or []) if isinstance(block, dict)
               and block.get('type') == 'tool_result' and block.get('tool_use_id') == 'tool_explicit_run']
    if results:
        text = '\n'.join(strings(results[0].get('content')))
        if not RUN_RESULTS:
            RUN_RESULTS.append({'is_error': results[0].get('is_error') is True, 'text': text})
            stamp('explicit_run_result', is_error=results[0].get('is_error') is True, text=text[:600])
        return [{'type': 'text', 'text': 'Fixture main read the dispatch result.'}], 'end_turn'
    trailing = []
    for message in reversed(messages):
        if message.get('role') != 'user':
            break
        trailing.append(message)
    if PROMPT in '\n'.join(strings(trailing)) and not RUN_RESULTS:
        tool = next((t['name'] for t in body.get('tools', []) if t.get('name', '').endswith('__work_parallel_run')), None)
        if tool:
            stamp('explicit_run_call', tool=tool)
            return [{'type': 'tool_use', 'id': 'tool_explicit_run', 'name': tool,
                     'input': {'item_id': 'n2', 'priority': 'P3', 'role': 'worker'}}], 'tool_use'
        stamp('explicit_run_tool_missing')
    return [{'type': 'text', 'text': 'Fixture main ready.'}], 'end_turn'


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
        except Exception as error:  # noqa: BLE001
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
    'work_parallel_start_delays': {'P0': 0, 'P1': 0, 'P2': 0, 'P3': 120, 'P4': 0, 'P5': 0},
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
            if '❯No,exit' in compact[-400:]:
                session.write(b'\x1b[B')
                time.sleep(0.5)
            session.write(b'\r')
        time.sleep(1)
    if not health:
        raise RuntimeError('no native mode observation')
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    ws_state = health.parent.parent
    result.update(session_id=sid, workspace_state=str(ws_state))
    stamp('launched', session_id=sid)
    time.sleep(5)
    snap('screen-01-launched')

    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_parallel import WorkParallelStore
    store = session_work_plan_store(ws_state, sid)

    def node(ident, parent, title, priority=None):
        row = {'id': ident, 'parent_id': parent, 'title': title, 'status': 'pending', 'note': '', 'progress': '',
               'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [], 'urgent': False,
               'created_at': float(int(ident[1:])), 'updated_at': 1.0}
        if parent is None:
            row.update(priority=priority, phase='executing', status='in_progress')
        return row

    store.transaction(lambda doc: doc.update(phase='executing', active_root='n1', nodes=[
        node('n1', None, 'P3 measurement goal', 'P3'), node('n2', 'n1', 'P3 measurement leaf')]))
    stamp('seeded')

    def ledger():
        found = [p for p in cfg.rglob('work-parallel.db')] + [p for p in cfg.rglob('work-parallel.json')]
        path = found[0].with_name('work-parallel.json') if found else cfg / 'work-parallel.json'
        try:
            return WorkParallelStore(path).read()['leases']
        except Exception:  # noqa: BLE001
            return {}

    def reserved():
        rows = [r for r in ledger().values() if r['scope'] == sid and r['item_id'] == 'n2' and r['slot']]
        return rows[0] if rows and rows[0]['state'] == 'reserved' and not rows[0]['host_id'] else None

    lease = wait_for('host reserved n2 with no fork yet', reserved, 150)
    result['auto_lease'] = {k: lease.get(k) for k in ('id', 'state', 'slot', 'host_id', 'priority', 'dispatch_name')}
    snap('screen-02-reserved')
    session.write(PROMPT.encode() + b'\r')
    stamp('prompt_typed')
    wait_for('main received the explicit dispatch result', lambda: bool(RUN_RESULTS), 120)
    time.sleep(3)
    snap('screen-03-result')
    after_rows = [r for r in ledger().values() if r['scope'] == sid and r['item_id'] == 'n2']
    result['leases_after'] = [{k: r.get(k) for k in ('id', 'state', 'slot', 'host_id')} for r in after_rows]
    body = RUN_RESULTS[0]
    parsed = None
    try:
        parsed = json.loads(body['text'])
    except ValueError:
        pass
    result['explicit_result'] = body
    result['checks'] = {
        'explicit_call_not_error': body['is_error'] is False,
        'answer_names_existing_lease': isinstance(parsed, dict) and parsed.get('dispatch') == 'already_assigned'
        and parsed.get('lease_id') == lease['id'],
        'no_second_slot_lease': sum(1 for r in after_rows if r['slot']) == 1,
    }
    result['ok'] = all(result['checks'].values())
except Exception as error:  # noqa: BLE001
    result['error'] = repr(error)
    if session:
        snap('screen-error')
finally:
    result['events'] = EVENTS
    if session:
        session.write(b'\x03\x03/exit\r')
        time.sleep(1)
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
        session.close()
    server.shutdown()
    result['guard_unchanged'] = before == hashes()
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'guard_unchanged')}, ensure_ascii=False),
          flush=True)
