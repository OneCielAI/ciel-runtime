"""Fork end while main is idle: console lines and the gate checker (real launcher, loopback stub only).

Scenario (Celly 2026-12-09): main's turn ends while a Work fork runs (the gate check
answers fork_active), the fork ends without a report, the host nudges it, salvages
the lease, and main stays idle. Measures:
  - the console rows the transcript keeps for that cycle ("Prompt dropped by a hook",
    "Work forks confirmed by native agent list", PROBE rows of a probe tree);
  - whether the gate checker's idle clock starts after the fork ended: main gets the
    gate instruction request, stores instructions, and round 1 runs.

usage: python fork-idle-gate-e2e.py <source tree> <evidence dir> [--wait=SECONDS]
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
# How long to wait for the gate after the lease was salvaged.
GATE_WAIT = float(next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--wait=')), '240'))
FORK_HOLD = 45.0
# A directory put first on PATH (an older claude build for the compatibility run).
PATH_FIRST = next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--path-first=')), '')
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='fork-idle-gate-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('fork idle gate fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'],
             ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
STOP = threading.Event()
EVENTS = []
STATE = {'fork_turns': 0, 'fork_first_seen': False}
INSTRUCTIONS_TEXT = 'Fixture: for each waiting item read fixture.txt; report met/unmet with the line.'


def stamp(kind, **fields):
    row = {'t': round(time.time() - T0, 1), 'kind': kind, **fields}
    with LOCK:
        EVENTS.append(row)
    print(json.dumps(row, ensure_ascii=False)[:500], flush=True)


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
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{', text or ''):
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
        if tool.get('name', '').endswith('__work_side_gate_check'):
            return tool['name']
    return None


def fork_reply(body):
    """A Work fork that never reports: its first turn is held so main's turn ends meanwhile."""
    with LOCK:
        STATE['fork_turns'] += 1
        turn = STATE['fork_turns']
    stamp('fork_turn', n=turn)
    if turn == 1:
        STATE['fork_first_seen'] = True
        time.sleep(FORK_HOLD)
    return [{'type': 'text', 'text': 'FIXTURE-FORK-NO-REPORT turn %d' % turn}], 'end_turn'


def actor_reply(body):
    blob = '\n'.join(strings(body.get('messages') or []))
    round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', blob) or [None, None])[1]
    name = gate_tool(body) or 'mcp__ciel-runtime-router__work_side_gate_check'
    results = {}
    for message in body.get('messages') or []:
        results.update(tool_results(message))
    if 'fx_page' not in results:
        stamp('actor_page', round_id=round_id)
        return [{'type': 'tool_use', 'id': 'fx_page', 'name': name,
                 'input': {'operation': 'page', 'round_id': round_id, 'offset': 0}}], 'tool_use'
    if 'fx_report' not in results:
        page = first_json(results['fx_page']) or {}
        items = [row.get('id') for row in page.get('items') or []]
        stamp('actor_report', round_id=round_id, items=items)
        entries = [{'item_id': ident, 'finding': 'unmet: fixture.txt has no CI result',
                    'evidence': 'fixture.txt:1 "fork idle gate fixture"'} for ident in items]
        return [{'type': 'tool_use', 'id': 'fx_report', 'name': name,
                 'input': {'operation': 'report', 'round_id': round_id, 'entries': entries}}], 'tool_use'
    if 'fx_finish' not in results:
        stamp('actor_finish', round_id=round_id)
        return [{'type': 'tool_use', 'id': 'fx_finish', 'name': name,
                 'input': {'operation': 'finish', 'round_id': round_id}}], 'tool_use'
    finish = first_json(results['fx_finish']) or {}
    stamp('actor_decision', round_id=round_id, reported=finish.get('reported'))
    text = json.dumps({'understanding': 'Gate round %s checked read-only.' % round_id,
                       'decision': {'action': 'answer', 'kind': 'info', 'ask_main': True,
                                    'summary': 'Gate round %s checked %s item(s)' % (round_id, finish.get('reported')),
                                    'reply': 'Gate checker round %s: waiting items still unmet (fixture).' % round_id}},
                      ensure_ascii=False)
    return [{'type': 'text', 'text': text}], 'end_turn'


def main_reply(body):
    message = last_user(body)
    results = tool_results(message)
    text = '\n'.join(strings(message.get('content')))
    name = gate_tool(body)
    if any(k and k.startswith('fx_status') for k in results):
        status = first_json(next(v for k, v in results.items() if k and k.startswith('fx_status'))) or {}
        return [{'type': 'tool_use', 'id': 'fx_instr_' + uuid.uuid4().hex[:8], 'name': name,
                 'input': {'operation': 'instructions', 'epoch': status.get('instruction_epoch'),
                           'text': INSTRUCTIONS_TEXT, 'expected_version': status.get('version')}}], 'tool_use'
    if any(k and k.startswith('fx_instr') for k in results):
        raw = next(v for k, v in results.items() if k and k.startswith('fx_instr'))
        stored = first_json(raw) or {}
        if stored.get('stored') is not True:
            # A stale version is refused; the refusal says to reread status and retry, as a model does.
            stamp('main_instructions_refused', excerpt=raw[:160])
            return [{'type': 'tool_use', 'id': 'fx_status_' + uuid.uuid4().hex[:8], 'name': name,
                     'input': {'operation': 'status'}}], 'tool_use'
        stamp('main_instructions_stored')
        return [{'type': 'text', 'text': 'Gate checker instructions stored.'}], 'end_turn'
    if '차단 조사 지침을 요청' in text:
        stamp('main_instruction_request', has_gate_tool=bool(name))
        if not name:
            return [{'type': 'text', 'text': 'No gate tool listed.'}], 'end_turn'
        return [{'type': 'tool_use', 'id': 'fx_status_' + uuid.uuid4().hex[:8], 'name': name,
                 'input': {'operation': 'status'}}], 'tool_use'
    if 'gate checker report' in text:
        round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', text) or [None, None])[1]
        stamp('main_report_notice', round_id=round_id)
        return [{'type': 'text', 'text': 'Gate report read; nothing to execute.'}], 'end_turn'
    if 'fork idle fixture go' in text:
        stamp('main_person_turn')
    else:
        stamp('main_other_turn', excerpt=text[:160])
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
        blob = '\n'.join(strings(body.get('messages') or []))
        actor = '"source_kind":"gate_check"' in blob or '"source_kind": "gate_check"' in blob
        fork = not actor and 'Assignment JSON:' in blob
        try:
            blocks, stop = actor_reply(body) if actor else fork_reply(body) if fork else main_reply(body)
        except Exception as error:  # noqa: BLE001 - the stub reports, never crashes the run
            stamp('stub_error', role='actor' if actor else 'fork' if fork else 'main', error=repr(error))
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
    'current_provider': 'cielairouter', 'language': 'en', 'work_mode': True, 'work_auto_continue': False,
    'work_side_intake': {'enabled': False},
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
    CIEL_RUNTIME_LOG_LEVEL='INFO',
    DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1',
)
if PATH_FIRST:
    env['PATH'] = PATH_FIRST + os.pathsep + env.get('PATH', '')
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


def transcript_rows():
    """Console rows main's transcript kept (system rows and plugin log lines)."""
    rows = []
    for path in ccfg.glob('projects/*/*.jsonl'):
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get('version'):
                VERSIONS.add(row['version'])
            if row.get('type') == 'system' and isinstance(row.get('content'), str):
                rows.append({'ts': row.get('timestamp'), 'text': row['content'][:300]})
    return rows


VERSIONS = set()


before = hashes()
script = root / 'launch.cmd'
script.write_text(
    '@echo off\ncd /d "' + str(ws) + '"\n"' + sys.executable + '" "' + str(SOURCE / 'ciel_runtime.py')
    + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check --dangerously-skip-permissions\n',
    encoding='utf-8')
session = None
result = {'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'upstream_port': up, 'gate_wait': GATE_WAIT}


def snap(name):
    raw = session.output_tail()
    (OUT / (name + '.txt')).write_text(screen_text(raw)[-12000:], encoding='utf-8')


def wait_for(label, predicate, seconds, fatal=True):
    end = time.time() + seconds
    while time.time() < end:
        value = predicate()
        if value:
            stamp('reached', label=label)
            return value
        time.sleep(1)
    stamp('timeout', label=label)
    if fatal:
        raise RuntimeError('timed out waiting for ' + label)
    return None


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
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    ws_state = health.parent.parent
    result.update(session_id=sid, workspace_state=str(ws_state))
    stamp('launched', session_id=sid)
    time.sleep(5)
    snap('screen-01-launched')

    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_TEST_ISOLATED='1', CLAUDE_CONFIG_DIR=str(ccfg))
    from ciel_runtime_support.work_gate_cycle import GateCycle
    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_parallel import WorkParallelStore
    store = session_work_plan_store(ws_state, sid)
    cycle = GateCycle(ws_state, sid)
    ledger = WorkParallelStore(cfg / 'work-parallel.json')
    timeline = []

    def watch():
        last = None
        while not STOP.is_set():
            try:
                status = cycle.status()
                leases = sorted((l['id'][:8], l['state'], (l.get('terminal') or {}).get('reason'))
                                for l in ledger.read()['leases'].values())
            except Exception as error:  # noqa: BLE001
                status, leases = {'error': repr(error)}, []
            key = json.dumps({'gate': {k: status.get(k) for k in ('version', 'idle_since', 'round_id', 'report_round_id',
                                                                  'instruction_epoch', 'instructions_requested',
                                                                  'last_trigger_at')},
                              'leases': leases}, sort_keys=True)
            if key != last:
                last = key
                timeline.append({'t': round(time.time() - T0, 1), **json.loads(key)})
            time.sleep(0.5)
    threading.Thread(target=watch, daemon=True).start()
    result['timeline'] = timeline

    def seed(doc):
        doc.update(phase='executing', active_root='n1', nodes=[
            {'id': 'n1', 'parent_id': None, 'title': 'Fork idle fixture', 'status': 'in_progress', 'priority': 'P2',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
            {'id': 'n2', 'parent_id': 'n1', 'title': 'Read fixture.txt in a fork', 'status': 'pending', 'priority': '',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
            {'id': 'n3', 'parent_id': 'n1', 'title': 'Wait for CI', 'status': 'pending', 'priority': '',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': 'fixture CI run 7 green', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
        ])
    store.transaction(seed)
    stamp('seeded')
    set_setting(sid, 'work_gate_check_minutes', '1')
    set_setting(sid, 'work_gate_check_enabled', 'on')

    # 1. The pump starts the fork for n2; its first turn is held.
    wait_for('fork first request', lambda: STATE['fork_first_seen'], 150)

    # 2. n2 waits from now on, so the salvaged lease is not dispatched again.
    def hold_n2(doc):
        for node in doc['nodes']:
            if node['id'] == 'n2':
                node['waiting_on'] = 'fixture review of the fork result'
    store.transaction(hold_n2)
    stamp('n2_waiting')

    # 3. Main's turn ends while the fork runs.
    session.write(b'fork idle fixture go')
    time.sleep(1)
    session.write(b'\r')
    wait_for('main person turn answered', lambda: any(e['kind'] == 'main_person_turn' for e in EVENTS), 60)
    time.sleep(3)
    result['gate_while_fork_runs'] = cycle.status()
    snap('screen-02-main-turn-ended')

    # 4. The fork ends unreported, is nudged, ends again and its lease is salvaged.
    def salvaged():
        return any(l['state'] == 'unreported' for l in ledger.read()['leases'].values())
    wait_for('lease salvaged (unreported)', salvaged, 240)
    t_salvaged = time.time()
    stamp('salvaged', fork_turns=STATE['fork_turns'])
    time.sleep(5)
    snap('screen-03-salvaged')

    # 5. Main stays idle: does the gate's idle clock start?
    asked = wait_for('gate instruction request after the fork ended',
                     lambda: any(e['kind'] == 'main_instruction_request' for e in EVENTS), GATE_WAIT, fatal=False)
    result['instruction_request_after_s'] = (round(next(e['t'] for e in EVENTS if e['kind'] == 'main_instruction_request')
                                                   - (t_salvaged - T0), 1) if asked else None)
    if asked:
        wait_for('instructions stored', lambda: any(e['kind'] == 'main_instructions_stored' for e in EVENTS), 90)
        round1 = wait_for('round 1 queued', lambda: cycle.status().get('report_round_id'), 180, fatal=False)
        if round1:
            wait_for('round 1 report to main', lambda: any(e['kind'] == 'main_report_notice' for e in EVENTS), 150,
                     fatal=False)
    snap('screen-04-final')
    result['gate_final'] = cycle.status()
    rows = transcript_rows()
    result['transcript_system_rows'] = rows
    result['counts'] = {
        'prompt_dropped_rows': sum('Prompt dropped by a hook' in r['text'] for r in rows),
        'forks_confirmed_rows': sum('Work forks confirmed by native agent list' in r['text'] for r in rows),
        'probe_rows': [r['text'] for r in rows if 'PROBE' in r['text']],
        'fork_turns': STATE['fork_turns'],
    }
    result['claude_versions'] = sorted(VERSIONS)
    result['checks'] = {
        'gate_fork_active_while_fork_ran': result['gate_while_fork_runs'].get('idle_since') is None,
        'lease_salvaged': salvaged(),
        'gate_instruction_request_after_fork_end': bool(asked),
        'round1_report': any(e['kind'] == 'main_report_notice' for e in EVENTS),
        'no_stub_error': not any(e['kind'] == 'stub_error' for e in EVENTS),
    }
    result['ok'] = True
except Exception as error:  # noqa: BLE001
    result['error'] = repr(error)
    if session:
        snap('screen-error')
    try:
        result['transcript_system_rows'] = transcript_rows()
        result['claude_versions'] = sorted(VERSIONS)
    except Exception:  # noqa: BLE001
        pass
finally:
    STOP.set()
    result['events'] = EVENTS
    logs = list(cfg.rglob('router.log'))
    lines = []
    for log in logs:
        lines += log.read_text(encoding='utf-8', errors='replace').splitlines()
    result['router_gate_calls'] = [line[:240] for line in lines if 'work_side_gate_check' in line][:60]
    if session:
        session.write(b'\x03\x03/exit\r')
        time.sleep(1)
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
        session.close()
    server.shutdown()
    after = hashes()
    result['guard'] = {path: before[path] == after[path] for path in before}
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'counts', 'claude_versions', 'instruction_request_after_s')},
                     ensure_ascii=False), flush=True)
