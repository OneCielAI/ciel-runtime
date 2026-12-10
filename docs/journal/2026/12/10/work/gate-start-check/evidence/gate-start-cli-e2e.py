"""Gate checker at CLI start: real-launcher E2E (isolated config, loopback stub only).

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

usage: python gate-start-cli-e2e.py <source tree> <evidence dir>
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
root = pathlib.Path(tempfile.mkdtemp(prefix='gate-start-e2e-'))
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


def actor_reply(body):
    """The gate actor: page -> report every item -> finish -> decision JSON."""
    blob = '\n'.join(strings(body.get('messages') or []))
    round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', blob) or [None, None])[1]
    name = gate_tool(body) or 'mcp__ciel-runtime-router__work_side_gate_check'
    results = {}
    for message in body.get('messages') or []:
        results.update(tool_results(message))
    if 'fx_page' not in results:
        ACTOR_CALLS.append({'operation': 'page', 'round_id': round_id})
        stamp('actor_page', round_id=round_id, tool=name)
        return [{'type': 'tool_use', 'id': 'fx_page', 'name': name,
                 'input': {'operation': 'page', 'round_id': round_id, 'offset': 0}}], 'tool_use'
    if 'fx_report' not in results:
        page = first_json(results['fx_page']) or {}
        items = [row.get('id') for row in page.get('items') or []]
        stamp('actor_report', round_id=round_id, items=items, page_total=page.get('total'),
              goal_refs={row.get('id'): (row.get('goal') or {}).get('refs') for row in page.get('items') or []})
        ACTOR_CALLS.append({'operation': 'report', 'round_id': round_id, 'items': items})
        entries = [{'item_id': ident, 'finding': 'unmet: fixture.txt has no CI result',
                    'evidence': 'fixture.txt:1 "gate checker fixture"'} for ident in items]
        return [{'type': 'tool_use', 'id': 'fx_report', 'name': name,
                 'input': {'operation': 'report', 'round_id': round_id, 'entries': entries}}], 'tool_use'
    if 'fx_finish' not in results:
        stamp('actor_finish', round_id=round_id, report_result=(first_json(results['fx_report']) or {}))
        ACTOR_CALLS.append({'operation': 'finish', 'round_id': round_id})
        return [{'type': 'tool_use', 'id': 'fx_finish', 'name': name,
                 'input': {'operation': 'finish', 'round_id': round_id}}], 'tool_use'
    finish = first_json(results['fx_finish']) or {}
    stamp('actor_decision', round_id=round_id, finish_result=finish)
    text = json.dumps({'understanding': 'Gate round %s: every waiting item checked read-only.' % round_id,
                       'decision': {'action': 'answer', 'kind': 'info', 'ask_main': True,
                                    'summary': 'Gate round %s checked %s item(s)' % (round_id, finish.get('reported')),
                                    'reply': 'Gate checker round %s: all waiting items still unmet (fixture).' % round_id}},
                      ensure_ascii=False)
    return [{'type': 'text', 'text': text}], 'end_turn'


def main_reply(body):
    message = last_user(body)
    results = tool_results(message)
    text = '\n'.join(strings(message.get('content')))
    name = gate_tool(body)
    with LOCK, (OUT / 'main-requests.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps({'t': round(time.time() - T0, 1), 'messages': len(body.get('messages') or []),
                              'results': sorted(k for k in results if k), 'last_user': text[:300] + ' … ' + text[-300:]},
                             ensure_ascii=False) + '\n')
    if 'fx_status' in ''.join(results):
        key = next(k for k in results if k and k.startswith('fx_status'))
        status = first_json(results[key]) or {}
        stamp('main_status_read', status={k: status.get(k) for k in ('version', 'instruction_epoch', 'instructions_requested')})
        MAIN_GATE_CALLS.append('instructions')
        return [{'type': 'tool_use', 'id': 'fx_instr_' + uuid.uuid4().hex[:8], 'name': name,
                 'input': {'operation': 'instructions', 'epoch': status.get('instruction_epoch'),
                           'text': INSTRUCTIONS_TEXT, 'expected_version': status.get('version')}}], 'tool_use'
    if any(k and k.startswith('fx_instr') for k in results):
        raw = next(v for k, v in results.items() if k and k.startswith('fx_instr'))
        stored = first_json(raw) or {}
        if stored.get('stored') is not True:
            stamp('main_instructions_refused', raw=raw[:400])
            return [{'type': 'text', 'text': 'Gate checker instructions were refused.'}], 'end_turn'
        stamp('main_instructions_stored', result=stored)
        return [{'type': 'text', 'text': 'Gate checker instructions stored.'}], 'end_turn'
    if '차단 조사 지침을 요청' in text:
        stamp('main_instruction_request', has_gate_tool=bool(name), excerpt=text[:160])
        if not name:
            return [{'type': 'text', 'text': 'No gate tool listed.'}], 'end_turn'
        MAIN_GATE_CALLS.append('status')
        return [{'type': 'tool_use', 'id': 'fx_status_' + uuid.uuid4().hex[:8], 'name': name,
                 'input': {'operation': 'status'}}], 'tool_use'
    if 'gate checker report' in text:
        round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', text) or [None, None])[1]
        stamp('main_report_notice', round_id=round_id, excerpt=text[:240])
        return [{'type': 'text', 'text': 'Gate report read; nothing to execute.'}], 'end_turn'
    if re.search(r'summar', text, re.I) and re.search(r'conversation', text, re.I) and not name:
        stamp('main_compact_request', excerpt=text[:160])
        return [{'type': 'text', 'text': '<summary>Fixture conversation: gate round 1 reported; nothing to run.</summary>'}], 'end_turn'
    if 'hello gate checker' in text:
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
        blob = '\n'.join(strings(body.get('messages') or []))
        actor = '"source_kind":"gate_check"' in blob or '"source_kind": "gate_check"' in blob
        try:
            blocks, stop = actor_reply(body) if actor else main_reply(body)
        except Exception as error:  # noqa: BLE001 - the stub reports, never crashes the run
            stamp('stub_error', role='actor' if actor else 'main', error=repr(error))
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
    'work_auto_continue': False,
    # SSE side intake stays off: the gate checker is independent of it.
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
        time.sleep(1)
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

    from ciel_runtime_support.work_gate_cycle import GateCycle
    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
    store = session_work_plan_store(ws_state, sid)
    cycle = GateCycle(ws_state, sid)
    inbox = SideIntakeInbox(ws_state, sid)
    timeline = []

    def watch_gate():
        # Every change of the gate record, read-only (version, idle clock, rounds).
        last = None
        while not STOP.is_set():
            try:
                now_status = cycle.status()
            except Exception as error:  # noqa: BLE001
                now_status = {'error': repr(error)}
            key = json.dumps({k: now_status.get(k) for k in ('version', 'idle_since', 'round_id', 'report_round_id',
                                                             'instruction_epoch', 'instructions_requested',
                                                             'last_trigger_at', 'manual')}, sort_keys=True)
            if key != last:
                last = key
                timeline.append({'t': round(time.time() - T0, 1), **json.loads(key)})
            time.sleep(0.25)
    threading.Thread(target=watch_gate, daemon=True).start()
    result['gate_timeline'] = timeline

    def seed(doc):
        doc.update(phase='executing', active_root='n1', nodes=[
            {'id': 'n1', 'parent_id': None, 'title': 'Ship fixture patch', 'status': 'in_progress', 'priority': 'P2',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': 'thread-77', 'refs': ['thread-77'],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0},
            {'id': 'n2', 'parent_id': 'n1', 'title': 'Wait for CI', 'status': 'pending', 'priority': '',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': 'fixture CI run 7 green', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0,
             'release_hint': {'condition': 'CI run 7 succeeds', 'lookup': 'read fixture.txt'}},
            {'id': 'n3', 'parent_id': 'n1', 'title': 'Blocked on review', 'status': 'blocked', 'priority': '',
             'note': '', 'progress': '', 'evidence': '', 'waiting_on': '', 'ref': '', 'refs': [],
             'urgent': False, 'created_at': 1.0, 'updated_at': 1.0,
             'release_hint': {'condition': 'review approved', 'lookup': 'read fixture.txt'}},
        ])
    store.transaction(seed)
    stamp('seeded', items=['n2 pending + waiting_on', 'n3 blocked'])
    set_setting(sid, 'work_gate_check_minutes', '1')
    set_setting(sid, 'work_gate_check_enabled', 'on')

    def requests():
        return sum(1 for e in EVENTS if e['kind'] == 'main_instruction_request')

    def persons():
        return sum(1 for e in EVENTS if e['kind'] == 'main_person_turn')

    def person_turn(label):
        session.write(b'hello gate checker')
        time.sleep(1)
        session.write(b'\r')
        wait_for(label, lambda: persons() >= person_turn.count + 1, 90)
        person_turn.count += 1
    person_turn.count = 0

    # A: nobody types after the first launch.
    try:
        wait_for('first-start instruction request, no person turn', lambda: requests() >= 1, 180)
        result['first_start'] = {'instruction_request_t': next(e['t'] for e in EVENTS if e['kind'] == 'main_instruction_request'),
                                 'person_turns': persons()}
    except RuntimeError:
        result['first_start'] = {'instruction_request_t': None, 'status': cycle.status()}
        snap('screen-02a-no-first-start-check')
        person_turn('person turn after the first start')
        wait_for('instruction request after a person turn', lambda: requests() >= 1, 150)
    wait_for('instructions stored', lambda: any(e['kind'] == 'main_instructions_stored' for e in EVENTS), 90)
    snap('screen-02-instructions')

    # A3: round 1 after the next idle interval.
    round1 = wait_for('round 1 queued', lambda: cycle.status().get('report_round_id'), 150)
    stamp('round', n=1, round_id=round1, status=cycle.status())
    wait_for('round 1 report to main', lambda: any(e['kind'] == 'main_report_notice' and e.get('round_id') == round1
                                                   for e in EVENTS), 150)
    result['round1_report'] = cycle.report_page(round_id=round1)
    snap('screen-03-round1-report')
    epoch1 = cycle.status().get('instruction_epoch')

    # B: /exit, wait for the CLI and its router to end, relaunch with --continue.
    time.sleep(8)
    snap('screen-04a-before-exit')
    stamp('exit_typed')
    session.write(b'/exit')
    time.sleep(1)
    session.write(b'\r')
    end = time.time() + 60
    while time.time() < end and session.poll() is None:
        time.sleep(1)
    exited = session.poll() is not None
    if not exited:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
    session.close()
    session = None
    stamp('cli_exited', clean=exited)
    from ciel_runtime_support.work_parallel_mcp import process_identity

    def router_gone():
        try:
            pid = int((cfg / 'router.pid').read_text(encoding='utf-8').strip())
        except (OSError, ValueError):
            return True
        return process_identity(pid) == ''
    end = time.time() + 60
    while time.time() < end and not router_gone():
        time.sleep(1)
    result['router_exited_while_away'] = router_gone()
    stamp('router_gone', gone=result['router_exited_while_away'], status=cycle.status())
    result['status_while_away'] = cycle.status()
    # The stored instructions go stale while away: the instruction epoch moves
    # one ahead (Celly 2026-12-10 had instructions for epoch 1303 and a later epoch).
    from ciel_runtime_support.channel_message_repository import exclusive_file_lock
    with exclusive_file_lock(cycle.record.lock_path):
        unified = cycle.record.read()['unified']
        stale_before = {k: unified.get(k) for k in ('instruction_epoch', 'instructions_requested')}
        unified['instruction_epoch'] = int(unified.get('instruction_epoch', 0)) + 1
        unified.pop('instructions_requested', None)
        unified['version'] = int(unified.get('version', 0)) + 1
        cycle.record.write({'unified': unified})
    result['stale_instructions'] = {'before': stale_before, 'instruction_epoch_now': unified['instruction_epoch'],
                                    'stored_for_epoch': (unified.get('instructions') or {}).get('epoch')}
    stamp('instructions_made_stale', **result['stale_instructions'])
    requests_before = requests()
    relaunch = root / 'launch2.cmd'
    relaunch.write_text(script.read_text(encoding='utf-8').replace(
        '--dangerously-skip-permissions', '--dangerously-skip-permissions -- --continue'), encoding='utf-8')
    relaunch_at = time.time() - T0
    stamp('relaunch')
    session = WindowsConPtySession(['cmd.exe', '/c', str(relaunch)], env, log=lambda *_: None,
                                   mirror_output=False, forward_stdin=False)
    scope_path = cfg / 'compaction-scope.json'
    wait_for('resumed the same conversation', lambda: scope_path.exists() and json.loads(
        scope_path.read_text(encoding='utf-8')).get('session_id') == sid.removeprefix('claude:'), 150)
    time.sleep(5)
    snap('screen-05-relaunched')
    try:
        wait_for('instruction request after the relaunch, no person turn', lambda: requests() > requests_before, 240)
        result['restart'] = {'relaunch_t': round(relaunch_at, 1),
                             'instruction_request_after_relaunch_s': round(
                                 [e['t'] for e in EVENTS if e['kind'] == 'main_instruction_request'][-1] - relaunch_at, 1),
                             'person_turns_after_relaunch': persons() - person_turn.count}
        stored = sum(1 for e in EVENTS if e['kind'] == 'main_instructions_stored')
        wait_for('instructions stored again', lambda: sum(1 for e in EVENTS if e['kind'] == 'main_instructions_stored') > stored - 1
                 and cycle.status().get('instructions', {}).get('epoch') == cycle.status().get('instruction_epoch'), 90)
        round2 = wait_for('round 2 queued after the relaunch', lambda: (
            lambda s: s if s and s != round1 else None)(cycle.status().get('report_round_id')), 180)
        stamp('round', n=2, round_id=round2, status=cycle.status())
        wait_for('round 2 report to main', lambda: any(e['kind'] == 'main_report_notice' and e.get('round_id') == round2
                                                       for e in EVENTS), 150)
        result['round2_report'] = cycle.report_page(round_id=round2)
        result['restart']['round2_after_relaunch_s'] = round(next(
            e['t'] for e in EVENTS if e['kind'] == 'round' and e.get('n') == 2) - relaunch_at, 1)
        snap('screen-06-round2-report')
        result['ok'] = result['first_start'].get('instruction_request_t') is not None
    except RuntimeError as error:
        result['restart'] = {'relaunch_t': round(relaunch_at, 1), 'stopped_at': str(error),
                             'status': cycle.status(), 'person_turns_after_relaunch': persons() - person_turn.count}
        snap('screen-06-no-check-after-relaunch')
        person_turn('person turn after the relaunch')
        time.sleep(90)
        result['after_person_turn'] = {'status': cycle.status(), 'instruction_requests': requests()}
        snap('screen-07-after-person-turn')
        result['ok'] = False
    result['instruction_requests'] = sum(1 for e in EVENTS if e['kind'] == 'main_instruction_request')
    result['person_turns'] = sum(1 for e in EVENTS if e['kind'] == 'main_person_turn')
    result['side_receipts'] = [{k: r.get(k) for k in ('receipt_id', 'stage', 'route')}
                               for r in (inbox._load(p.stem) for p in inbox.directory.glob('*.json')
                                         if re.fullmatch(r'[0-9a-f]{64}', p.stem)) if r]
except Exception as error:  # noqa: BLE001
    result['error'] = repr(error)
    try:
        result['gate_status_at_error'] = GateCycle(pathlib.Path(result['workspace_state']), result['session_id']).status()
    except Exception:  # noqa: BLE001
        pass
    if session:
        snap('screen-error')
finally:
    STOP.set()
    result['events'] = EVENTS
    result['actor_calls'] = ACTOR_CALLS
    result['main_gate_calls'] = MAIN_GATE_CALLS
    if session:
        session.write(b'\x03\x03/exit\r')
        time.sleep(1)
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
        session.close()
    server.shutdown()
    after = hashes()
    result['guard'] = {path: before[path] == after[path] for path in before}
    result['guard_unchanged'] = before == after
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'first_start', 'restart', 'stale_instructions', 'after_person_turn',
                                                  'instruction_requests', 'person_turns', 'guard_unchanged')},
                     ensure_ascii=False), flush=True)
