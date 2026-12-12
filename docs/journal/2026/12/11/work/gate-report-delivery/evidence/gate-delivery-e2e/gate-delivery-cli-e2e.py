"""Gate report delivery + typed wait checks: real-launcher E2E (isolated config, loopback stub only).

User 2026-12-11, selected 1/2/3. On the real CLI + router + ciel-work mod, with SSE
side intake off (gate-only, as on Grant), two operator runs:
  round 1: the actor pages, reports every item with source/checked_at/observed,
           then ends with its decision JSON WITHOUT finish. Before: resolve refused
           the unfinished round (invalid_answer) and main heard nothing. Now: main
           gets the report labelled incomplete.
  round 2: page -> report -> finish -> decision: main gets it labelled finished.
The actor's page carries each item's router wait_check: an item_done check on a
done item is met with a release proposal; an external check keeps its exact
target, met null. Nothing is released automatically.

usage: python gate-delivery-cli-e2e.py <source tree> <evidence dir>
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
NO_TYPED = '--no-typed' in sys.argv  # a pre-2026-12-11 tree refuses release_hint.check
HOLD = '--hold' in sys.argv
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='gate-delivery-e2e-'))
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


ROUND_MODES = {}
PAGES = {}


def actor_reply(body):
    """The gate actor: page -> report (provenance) -> [finish] -> decision JSON."""
    blob = '\n'.join(strings(body.get('messages') or []))
    round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', blob) or [None, None])[1]
    with LOCK:
        mode = ROUND_MODES.setdefault(round_id, 'incomplete' if not ROUND_MODES else 'finished')
    name = gate_tool(body) or 'mcp__ciel-runtime-router__work_side_gate_check'
    results = {}
    for message in body.get('messages') or []:
        results.update(tool_results(message))
    if 'fx_page' not in results:
        ACTOR_CALLS.append({'operation': 'page', 'round_id': round_id})
        stamp('actor_page', round_id=round_id, mode=mode)
        return [{'type': 'tool_use', 'id': 'fx_page', 'name': name,
                 'input': {'operation': 'page', 'round_id': round_id, 'offset': 0}}], 'tool_use'
    if 'fx_report' not in results:
        page = first_json(results['fx_page']) or {}
        PAGES[round_id] = page
        items = [row.get('id') for row in page.get('items') or []]
        stamp('actor_report', round_id=round_id, items=items,
              wait_checks={row.get('id'): row.get('wait_check') for row in page.get('items') or []})
        ACTOR_CALLS.append({'operation': 'report', 'round_id': round_id, 'items': items})
        now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        entries = [{'item_id': ident, 'finding': 'unmet: fixture.txt has no CI result',
                    'evidence': 'fixture.txt:1 "gate checker fixture"', 'source': 'file fixture.txt',
                    'checked_at': now, 'observed': 'gate checker fixture'} for ident in items]
        return [{'type': 'tool_use', 'id': 'fx_report', 'name': name,
                 'input': {'operation': 'report', 'round_id': round_id, 'entries': entries}}], 'tool_use'
    if mode == 'finished' and 'fx_finish' not in results:
        stamp('actor_finish', round_id=round_id, report_result=(first_json(results['fx_report']) or {}))
        ACTOR_CALLS.append({'operation': 'finish', 'round_id': round_id})
        return [{'type': 'tool_use', 'id': 'fx_finish', 'name': name,
                 'input': {'operation': 'finish', 'round_id': round_id}}], 'tool_use'
    stamp('actor_decision', round_id=round_id, mode=mode, report_result=(first_json(results['fx_report']) or {}))
    text = json.dumps({'understanding': 'Gate round %s checked read-only.' % round_id,
                       'decision': {'action': 'answer', 'kind': 'info', 'ask_main': True,
                                    'summary': 'Gate round %s (%s)' % (round_id, mode),
                                    'reply': 'Gate checker round %s: every waiting item still unmet (fixture).' % round_id}},
                      ensure_ascii=False)
    return [{'type': 'text', 'text': text}], 'end_turn'


def main_reply(body):
    message = last_user(body)
    text = '\n'.join(strings(message.get('content')))
    if 'gate checker report' in text:
        round_id = (re.search(r'"round_id"\s*:\s*"([0-9a-f]{32})"', text) or [None, None])[1]
        # The gate packet (work_gate_report_delivery.PACKET) starts round_id, status.
        status = (re.search(r'"round_id"\s*:\s*"[0-9a-f]{32}"\s*,\s*"status"\s*:\s*"(\w+)"', text) or [None, None])[1]
        stamp('main_report_notice', round_id=round_id, status=status,
              partial_rule='부분 보고' in text, recheck_rule='한 번 더 확인' in text, excerpt=text[:300])
        return [{'type': 'text', 'text': 'Gate report read.'}], 'end_turn'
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
        compact = re.sub(r'\s+', '', ANSI.sub(b'', text.encode('utf-8')).decode('utf-8', 'replace'))
        if 'Yes,Itrustthisfolder' in compact or 'Yes, I accept' in text:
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

    def node(ident, parent, title, status='pending', waiting='', hint=None):
        row = {'id': ident, 'parent_id': parent, 'title': title, 'status': status, 'priority': 'P2' if parent is None else '',
               'note': '', 'progress': '', 'evidence': '', 'waiting_on': waiting, 'ref': '', 'refs': [],
               'urgent': False, 'created_at': 1.0, 'updated_at': 1.0}
        if hint:
            row['release_hint'] = {k: v for k, v in hint.items() if not (NO_TYPED and k == 'check')}
        return row

    def seed(doc):
        doc.update(phase='executing', active_root='n1', nodes=[
            node('n1', None, 'Ship fixture patch', 'in_progress'),
            node('n2', 'n1', 'Legacy wait', waiting='fixture CI run 7 green',
                 hint={'condition': 'CI run 7 succeeds', 'lookup': 'read fixture.txt'}),
            node('n5', 'n1', 'Prerequisite', 'done'),
            node('n4', 'n1', 'Internal wait', waiting='n5 done',
                 hint={'condition': 'n5 done', 'lookup': 'board n5',
                       'check': {'version': 1, 'kind': 'item_done', 'item_id': 'n5'}}),
            node('n6', 'n1', 'External wait', waiting='run 77 result',
                 hint={'condition': 'run 77 attempt 1 completed', 'lookup': 'read run 77',
                       'check': {'version': 1, 'kind': 'external', 'source': 'github',
                                 'target': 'org/repo actions run 77 attempt 1'}}),
        ])
    store.transaction(seed)
    board_before = store.read_snapshot()
    stamp('seeded', version=board_before['version'])

    def operator_run(label):
        status, queued = rest('POST', '/ca/work/api/v1/commands/gate-check-run', {
            'session_id': sid, 'prompt': 'Operator: check every waiting item now.', 'operation_id': uuid.uuid4().hex})
        stamp('operator_run', label=label, status=status, result=queued)
        return wait_for(label + ' round queued', lambda: (lambda s: s if s.get('manual') and s.get('report_round_id')
                                                          and s.get('report_round_id') not in result['rounds'] else None)(
            cycle.status()), 60)['report_round_id']

    result['rounds'] = []
    for label, expected in (('round1', 'incomplete'), ('round2', 'finished')):
        round_id = operator_run(label)
        result['rounds'].append(round_id)
        try:
            notice = wait_for(label + ' report to main', lambda: next((e for e in EVENTS if e['kind'] == 'main_report_notice'
                                                                       and e.get('round_id') == round_id), None), 240)
        except RuntimeError:
            notice = {}
            result.setdefault('missing_notices', []).append(round_id)
            try:
                receipt = next((r for r in (inbox._load(p.stem) for p in inbox.directory.glob('*.json'))
                                if r and (r.get('route') or {}).get('round_id') == round_id), None)
                result.setdefault('receipts', {})[round_id] = {k: (receipt or {}).get(k) for k in ('stage', 'side_failure')}
            except Exception as error:  # noqa: BLE001
                result.setdefault('receipts', {})[round_id] = repr(error)
        try:
            page = cycle.report_page(round_id=round_id)
        except Exception as error:  # noqa: BLE001
            page = {'error': repr(error)}
        result[label] = {'round_id': round_id, 'expected': expected, 'notice': notice,
                         'page': page, 'actor_page': PAGES.get(round_id)}
        snap('screen-' + label)
    board_after = store.read_snapshot()
    waits = {n['id']: n.get('waiting_on') for n in board_after['nodes']}
    page_items = {row['id']: row.get('wait_check') or {} for row in (result['round1'].get('actor_page') or {}).get('items') or []}
    r1, r2 = result['round1'], result['round2']
    result['checks'] = {
        'round1_reached_main_incomplete': r1['notice'].get('status') == 'incomplete' and r1['notice'].get('partial_rule') is True,
        'round1_page_keeps_findings': r1['page'].get('status') == 'incomplete' and r1['page'].get('reported') == r1['page'].get('total', 0) > 0
                                      and all(e.get('source') and e.get('checked_at') and e.get('observed') for e in r1['page'].get('entries', [])),
        'round2_reached_main_finished': r2['notice'].get('status') == 'finished' and r2['notice'].get('recheck_rule') is True,
        'item_done_check_met_with_proposal': page_items.get('n4', {}).get('met') is True
                                             and (page_items['n4'].get('release_proposal') or {}).get('id') == 'n4',
        'external_target_verbatim_unverified': page_items.get('n6', {}).get('met') is None
                                               and (page_items['n6'].get('evidence') or {}).get('target') == 'org/repo actions run 77 attempt 1',
        'legacy_unverified': page_items.get('n2', {}).get('met') is None and 'release_proposal' not in page_items.get('n2', {}),
        'no_wait_released': all(waits.get(i) for i in ('n2', 'n4', 'n6')),
    }
    if NO_TYPED:
        result['checks'] = {k: v for k, v in result['checks'].items() if not k.startswith(('item_done', 'external', 'legacy'))}
    result['ok'] = all(result['checks'].values())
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
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'guard_unchanged')}, ensure_ascii=False), flush=True)
