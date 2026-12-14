"""Priority-blocked parked hold must not starve another priority under total_limit: real-launcher E2E.

Isolated config under TEMP, loopback stub, fake key, real-home guard.
Flow:
  1. Launch real ciel_runtime.py with work_parallel_total_limit=2, P3 delay=0, P5 delay=120.
  2. Seed executing P3 goal n1 with leaf n2; fork n2 reports a question and parks
     (waiting_input, slot=False, host_id set).
  3. Add second P3 leaf n2b under n1; stub holds n2b's model request open so n2b
     occupies P3's only slot (P3 1/1, total 1/2).
  4. Release n2's wait (board status=pending, waiting_on='', wait-boost sidecar row
     pinned to n2's parked_lease_id) AND add executing P5 goal n3 with leaf n4.
  5. Verify the real host auto-pump reserves n4 (P5) in the remaining global slot (2/2),
     while n2 remains parked (waiting_input, slot=False) and boosted.

usage: python parked-hold-native-e2e.py <source tree> <evidence dir>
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
from ciel_runtime_support.work_parallel import WorkParallelStore  # noqa: E402
from ciel_runtime_support.work_plan_store import session_work_plan_store  # noqa: E402
from ciel_runtime_support.work_wait_release import record_released, sidecar_for  # noqa: E402
from ciel_runtime_support.work_parallel_wait_boost import boost_key  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='parked-hold-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('parked hold fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'],
             ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
STOP = threading.Event()
EVENTS = []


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


def tool_results(message):
    out = {}
    if isinstance(message.get('content'), list):
        for block in message['content']:
            if isinstance(block, dict) and block.get('type') == 'tool_result':
                out[block.get('tool_use_id')] = '\n'.join(strings(block.get('content')))
    return out


def main_reply(body):
    blob = '\n'.join(strings(body.get('messages') or []))
    if 'Execute exactly this approved Work assignment' in blob:
        if 'Second P3 leaf occupying slot' in blob:
            stamp('n2b_fork_holding_slot')
            STOP.wait(300)
            return [{'type': 'text', 'text': 'Fixture n2b ending after hold.'}], 'end_turn'
        if 'First P3 leaf to park' in blob:
            lease = (re.search(r'"lease_id"\s*:\s*"([0-9a-f]{32})"', blob) or [None, None])[1]
            token = (re.search(r'"worker_token"\s*:\s*"([0-9a-f]+)"', blob) or [None, None])[1]
            tool = next((t['name'] for t in body.get('tools', []) if t.get('name', '').endswith('__work_parallel_report')), None)
            results = {}
            for message in body.get('messages', []):
                results.update(tool_results(message))
            if results:
                stamp('fork_question_result', result=str(list(results.values()))[:400])
                return [{'type': 'text', 'text': 'Fixture n2 parked on question; ending turn.'}], 'end_turn'
            if tool and token:
                stamp('fork_question', lease_id=lease)
                return [{'type': 'tool_use', 'id': 'tool_question', 'name': tool, 'input': {
                    'lease_id': lease, 'worker_token': token, 'event': 'question',
                    'detail': {
                        'question': 'Fixture question to park n2.',
                        'blocking_todos': ['n2'],
                        'decision_needed': 'Select fixture option',
                        'waiting_on': 'Fixture approval',
                        'release_hint': {'condition': 'Approved', 'lookup': 'Board'},
                    },
                }}], 'tool_use'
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
    'work_parallel_total_limit': 2,
    'work_parallel_start_delays': {'P0': 0, 'P1': 0, 'P2': 0, 'P3': 0, 'P4': 0, 'P5': 120},
    'providers': {'cielairouter': {'base_url': f'http://127.0.0.1:{up}', 'api_key': 'fixture-not-real',
                                   'current_model': 'stub-model', 'context_window': 200000, 'max_output_tokens': 8192}},
}), encoding='utf-8')
(ccfg / '.claude.json').write_text(json.dumps({
    'hasCompletedOnboarding': True, 'numStartups': 3, 'bypassPermissionsModeAccepted': True,
    'projects': {
        str(ws): {'hasTrustDialogAccepted': True, 'allowedTools': []},
        str(ws).replace('\\', '/'): {'hasTrustDialogAccepted': True, 'allowedTools': []},
    },
}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(
    CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(rp), CIEL_RUNTIME_TEST_ISOLATED='1',
    CLAUDE_CONFIG_DIR=str(ccfg), TEMP=str(tmp), TMP=str(tmp),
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
            if compact.rfind('❯No,exit') > compact.rfind('❯Yes,Itrustthisfolder'):
                session.write(b'\x1b[B')
                time.sleep(0.8)
            else:
                session.write(b'\r')
                time.sleep(2)
        time.sleep(1)
    if not health:
        raise RuntimeError('no native mode observation')
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    ws_state = health.parent.parent
    result.update(session_id=sid, workspace_state=str(ws_state))
    stamp('launched', session_id=sid)
    time.sleep(5)
    snap('screen-01-launched')

    store = session_work_plan_store(ws_state, sid)

    def node(ident, parent, title, priority=None, created_at=1.0):
        row = {'id': ident, 'parent_id': parent, 'title': title, 'status': 'pending', 'note': '', 'progress': '',
               'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [], 'urgent': False,
               'created_at': float(created_at), 'updated_at': 1.0}
        if parent is None:
            row.update(priority=priority, phase='executing', status='in_progress')
        return row

    store.transaction(lambda doc: doc.update(phase='executing', active_root='n1', nodes=[
        node('n1', None, 'P3 goal', 'P3', 1.0),
        node('n2', 'n1', 'First P3 leaf to park', created_at=2.0),
    ]))
    stamp('seeded_n2')

    def ledger_path():
        found = [p for p in cfg.rglob('work-parallel.db')] + [p for p in cfg.rglob('work-parallel.json')]
        return found[0].with_name('work-parallel.json') if found else cfg / 'work-parallel.json'

    def leases():
        try:
            return WorkParallelStore(ledger_path()).read()['leases']
        except Exception:  # noqa: BLE001
            return {}

    def parked_n2():
        rows = [r for r in leases().values()
                if r['scope'] == sid and r['item_id'] == 'n2' and r['state'] == 'waiting_input'
                and r['slot'] is False and r.get('host_id')]
        return rows[0] if rows else None

    n2_lease = wait_for('n2 parked waiting_input without slot', parked_n2, 180)
    result['n2_parked_lease'] = {k: n2_lease.get(k) for k in ('id', 'state', 'slot', 'host_id', 'priority')}
    snap('screen-02-n2-parked')

    # Add second P3 leaf n2b so P3's 1/1 slot is occupied.
    def add_n2b(doc):
        doc['nodes'].append(node('n2b', 'n1', 'Second P3 leaf occupying slot', created_at=3.0))
    store.transaction(add_n2b)
    stamp('seeded_n2b')

    def active_n2b():
        rows = [r for r in leases().values()
                if r['scope'] == sid and r['item_id'] == 'n2b' and r['slot'] is True
                and r['state'] in ('reserved', 'running')]
        return rows[0] if rows else None

    n2b_lease = wait_for('n2b holding P3 1/1 slot', active_n2b, 180)
    result['n2b_lease'] = {k: n2b_lease.get(k) for k in ('id', 'state', 'slot', 'host_id', 'priority')}

    # Release n2's wait and boost it pinned to its parked lease, while adding runnable P5 leaf n4.
    def release_n2_and_add_p5(doc):
        for row in doc['nodes']:
            if row['id'] == 'n2':
                row['status'] = 'pending'
                row['waiting_on'] = ''
        doc['nodes'].extend([
            node('n3', None, 'P5 goal', 'P5', 4.0),
            node('n4', 'n3', 'P5 leaf needing free global slot', created_at=5.0),
        ])
    board_after, _ = store.transaction(release_n2_and_add_p5)
    receipt_id = hashlib.sha256(b'fixture-parked-hold-release').hexdigest()
    wait_digest = hashlib.sha256(b'fixture-parked-hold-wait').hexdigest()
    recorded = record_released(ledger_path(), sid, receipt_id, {
        'wait_boost': [{
            'item_id': 'n2', 'root_id': 'n1', 'root_created_at': 1.0,
            'release_receipt': receipt_id, 'release_at': time.time(),
            'wait_digest': wait_digest, 'parked_lease_id': n2_lease['id'],
        }],
        'queue': {'version': board_after['version']},
    })
    stamp('released_n2_and_seeded_p5', recorded=recorded)

    def reserved_n4():
        rows = [r for r in leases().values()
                if r['scope'] == sid and r['item_id'] == 'n4' and r['slot'] is True]
        return rows[0] if rows else None

    n4_lease = wait_for('n4 (P5) reserved in remaining global slot', reserved_n4, 150)
    result['n4_lease'] = {k: n4_lease.get(k) for k in ('id', 'state', 'slot', 'host_id', 'priority')}
    snap('screen-03-n4-reserved')

    final_leases = leases()
    n2_final = final_leases.get(n2_lease['id'], {})
    n2b_final = final_leases.get(n2b_lease['id'], {})
    boost_row = sidecar_for(ledger_path()).read()['rows'].get(boost_key(sid, 'n2'))
    result['n2_final'] = {k: n2_final.get(k) for k in ('id', 'state', 'slot', 'host_id', 'priority')}
    result['boost_row'] = {k: boost_row.get(k) for k in ('state', 'item_id', 'parked_lease_id')} if boost_row else None
    result['checks'] = {
        'n2_parked_without_slot': n2_final.get('state') == 'waiting_input' and n2_final.get('slot') is False,
        'n2_boost_preserved': isinstance(boost_row, dict) and boost_row.get('state') == 'boosted',
        'n2b_occupies_p3_slot': n2b_final.get('slot') is True and n2b_final.get('priority') == 'P3',
        'p5_reserved_despite_blocked_p3_parked_hold': n4_lease.get('slot') is True and n4_lease.get('priority') == 'P5',
    }
    result['ok'] = all(result['checks'].values())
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
    result['guard_unchanged'] = before == hashes()
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'guard_unchanged')}, ensure_ascii=False),
          flush=True)
