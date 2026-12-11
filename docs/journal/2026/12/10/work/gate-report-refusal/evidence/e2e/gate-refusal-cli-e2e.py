"""Gate checker refusal reasons, real-launcher E2E (isolated config, loopback stub upstream only).

Adapted from docs/journal/2026/12/09/work/gate-checker-cleanup/evidence/e2e/gate-checker-cli-e2e.py.
The gate actor first makes the wrong calls Betty's and Prody's actors made on
2026-12-10/11, then the right ones:
  bad_finish   finish before any item is reported
  bad_noop     work_side_gate_check without an operation
  bad_manifest report with an item that is not in the round's manifest
  bad_string   report with entries sent as a JSON string (outcome recorded)
  report       every manifest item; finish; finish again; decision
Each wrong call's tool_result (what the actor reads) is recorded. With the fix
it names the reason; on the old build it reads "was refused or failed".

usage: python gate-refusal-cli-e2e.py <source tree> <evidence dir>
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
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='gate-checker-e2e-'))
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
SEEN = {}            # what the actor read back for each wrong call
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
    page = first_json(results['fx_page']) or {}
    items = [row.get('id') for row in page.get('items') or []]
    good = [{'item_id': ident, 'finding': 'unmet: fixture.txt has no CI result',
             'evidence': 'fixture.txt:1 "gate checker fixture"'} for ident in items]
    # Run 1 (fix-run1): this engine turned the JSON-string entries into an array
    # before any hook, so that call stored the report. The string case is last
    # and its outcome is recorded, not asserted.
    wrong = [('fx_bad_finish', {'operation': 'finish', 'round_id': round_id}),
             ('fx_bad_noop', {'round_id': round_id, 'entries': good}),
             ('fx_bad_manifest', {'operation': 'report', 'round_id': round_id,
                                  'entries': good[:1] + [{'item_id': 'n9999', 'finding': 'x', 'evidence': 'y'}]}),
             ('fx_bad_string', {'operation': 'report', 'round_id': round_id, 'entries': json.dumps(good)})]
    for index, (call_id, arguments) in enumerate(wrong):
        if index and wrong[index - 1][0] in results and wrong[index - 1][0] not in SEEN:
            SEEN[wrong[index - 1][0]] = results[wrong[index - 1][0]]
            stamp('actor_saw', call=wrong[index - 1][0], text=results[wrong[index - 1][0]][:600])
        if call_id not in results:
            ACTOR_CALLS.append({'operation': arguments.get('operation'), 'call': call_id, 'round_id': round_id})
            return [{'type': 'tool_use', 'id': call_id, 'name': name, 'input': arguments}], 'tool_use'
    if 'fx_bad_string' not in SEEN:
        SEEN['fx_bad_string'] = results['fx_bad_string']
        stamp('actor_saw', call='fx_bad_string', text=results['fx_bad_string'][:600])
    if 'fx_report' not in results:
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
    # Prody 2026-12-10: the actor finished, then called finish again.
    if 'fx_finish_again' not in results:
        ACTOR_CALLS.append({'operation': 'finish', 'call': 'fx_finish_again', 'round_id': round_id})
        return [{'type': 'tool_use', 'id': 'fx_finish_again', 'name': name,
                 'input': {'operation': 'finish', 'round_id': round_id}}], 'tool_use'
    if 'fx_finish_again' not in SEEN:
        SEEN['fx_finish_again'] = results['fx_finish_again']
        stamp('actor_saw', call='fx_finish_again', text=results['fx_finish_again'][:600])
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

    # One person turn; its end arms the check.
    session.write(b'hello gate checker')
    time.sleep(1)
    session.write(b'\r')
    wait_for('main person turn answered', lambda: any(e['kind'] == 'main_person_turn' for e in EVENTS), 60)
    wait_for('instruction request', lambda: cycle.status().get('instructions_requested') is not None, 150)
    result['instruction_request_status'] = cycle.status()
    wait_for('instructions stored', lambda: any(e['kind'] == 'main_instructions_stored' for e in EVENTS), 90)
    snap('screen-02-instructions')

    # A3: round 1 after the next idle interval.
    round1 = wait_for('round 1 queued', lambda: cycle.status().get('report_round_id'), 150)
    stamp('round', n=1, round_id=round1, status=cycle.status())
    wait_for('round 1 report to main', lambda: any(e['kind'] == 'main_report_notice' and e.get('round_id') == round1
                                                   for e in EVENTS), 150)
    result['round1_report'] = cycle.report_page(round_id=round1)
    snap('screen-03-round1-report')

    # What the actor read back for each wrong call.
    result['actor_saw'] = dict(SEEN)
    expect = {
        'fx_bad_finish': ['coverage incomplete: 2 of 2 items not reported (n2, n3)'],
        'fx_bad_noop': ['operation (missing)', 'status, page, report, finish'],
        'fx_bad_manifest': ["n9999: not in this round's manifest", 'nothing stored'],
        'fx_finish_again': ['"already_finished":true', '"coverage_complete":true'],
    }
    checks = {call: {part: part in SEEN.get(call, '') for part in parts} for call, parts in expect.items()}
    checks['no_bare_refusal'] = {call: 'was refused or failed' not in SEEN.get(call, '')
                                 for call in [*expect, 'fx_bad_string']}
    # Either the engine turned the string into an array (stored) or the router
    # named the shape; never the bare refusal.
    string_seen = SEEN.get('fx_bad_string', '')
    result['string_entries_outcome'] = ('stored' if '"reported"' in string_seen
                                        else 'named' if 'got a string; nothing stored' in string_seen else 'other')
    checks['string_entries_stored_or_named'] = result['string_entries_outcome'] in ('stored', 'named')
    checks['round_finished'] = result['round1_report'].get('finished') is True
    checks['every_item_reported'] = sorted(e.get('item_id') for e in result['round1_report'].get('entries') or []
                                           if not e.get('pending')) == ['n2', 'n3']
    checks['manifest_refusal_stored_nothing'] = all(e.get('item_id') != 'n9999'
                                                    for e in result['round1_report'].get('entries') or [])
    result['checks'] = checks
    result['ok'] = all(v if isinstance(v, bool) else all(v.values()) for v in checks.values())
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
    # Live sessions rewrite ~/.claude.json on their own, so a changed hash does
    # not show that this run wrote it; the isolated run would have added its
    # scratch workspace under "projects".
    result['live_files_mention_scratch'] = {
        str(p): p.exists() and (str(ws) in p.read_text(encoding='utf-8', errors='replace')
                                or json.dumps(str(ws))[1:-1] in p.read_text(encoding='utf-8', errors='replace'))
        for p in guard}
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'string_entries_outcome', 'guard',
                                                  'live_files_mention_scratch')}, ensure_ascii=False), flush=True)
