"""Bind race E2E (variant of work-schema-cli-e2e.py, 2026-12-09).

--hold-bind=S: once the host reserves the fork's lease, the driver holds one SQLite
write transaction on the isolated work-parallel.db for S seconds, so the host's
bind (a ledger write after $.agent.spawn returns) lands late, as in run schema-e2e
where the fork reported before the bind. WAL readers are not blocked, so the
fork's report reads the reserved lease. Proof: the fork's first report is
accepted (no refusal) and the router logs work_parallel_report_bind_wait.

(Original description follows.)

Proves with the per-tool schemas:
  1. the model request carries each work_parallel_* tool with only its own arguments;
  2. main plans and executes, the ciel-work host reserves, spawns and binds a fork
     (host calls with arguments outside the schema: item_title, rows, ...);
  3. the fork reports completion through work_parallel_report (with plan_version,
     an argument the schema no longer lists, as forks copy it from the assignment);
  4. main reads work_parallel_status and decides with work_parallel_item_review;
  5. main calls work_parallel_event fork_diagnose;
  6. the router dropped no Work tool call.

usage: python work-schema-cli-e2e.py <source tree> <evidence dir> [--hold]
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
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding='utf-8', errors='replace')
SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
HOLD = '--hold' in sys.argv
# Seconds the stub fork waits before its first report, like a real model's latency.
BAD_FIRST = '--bad-artifact-first' in sys.argv
HOLD_BIND = float(next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--hold-bind=')), '0'))
FORK_DELAY = float(next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--fork-delay=')), '0'))
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402
try:
    from ciel_runtime_support.work_parallel_schemas import TOOL_FIELDS  # noqa: E402
except ImportError:  # a base tree before the per-tool schemas
    TOOL_FIELDS = {}

T0 = time.time()
root = pathlib.Path(tempfile.mkdtemp(prefix='bind-race-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
(ws / 'fixture.txt').write_text('work schema fixture\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'],
             ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
CALLS = []
STATE = {'sid': None, 'reviewed': None, 'diagnosed': None, 'schemas_seen': None, 'fork_requests': 0}
ARTIFACT = hashlib.sha256(b'work schema fixture completion').hexdigest()


def stamp(kind, **fields):
    row = {'t': round(time.time() - T0, 1), 'kind': kind, **fields}
    with LOCK:
        EVENTS.append(row)
    print(json.dumps(row, ensure_ascii=False)[:600], flush=True)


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


SEEN_RESULTS = set()


def all_results(body):
    out = {}
    for message in body.get('messages') or []:
        if isinstance(message.get('content'), list):
            for block in message['content']:
                if isinstance(block, dict) and block.get('type') == 'tool_result':
                    SEEN_RESULTS.add(block.get('tool_use_id'))
                    out[block.get('tool_use_id')] = {'text': '\n'.join(strings(block.get('content'))),
                                                     'error': block.get('is_error') is True}
    return out


def last_user_text(body):
    trailing = []
    for message in reversed(body.get('messages') or []):
        if message.get('role') != 'user':
            break
        trailing.insert(0, message)
    return '\n'.join(strings([m.get('content') for m in trailing]))


def tool_name(body, suffix):
    for tool in body.get('tools') or []:
        name = tool.get('name', '')
        if name == suffix or name.endswith('__' + suffix):
            return name
    return None


def call(body, ident, suffix, args):
    name = tool_name(body, suffix)
    if not name:
        stamp('missing_tool', suffix=suffix)
        return [{'type': 'text', 'text': 'FIXTURE-MISSING-TOOL ' + suffix}], 'end_turn'
    stamp('call', id=ident, tool=suffix, args=sorted(args))
    CALLS.append(ident)
    return [{'type': 'tool_use', 'id': ident, 'name': name, 'input': args}], 'tool_use'


def record_schemas(body):
    if STATE['schemas_seen'] is not None:
        return
    seen = {}
    for tool in body.get('tools') or []:
        name = tool.get('name', '')
        short = name.split('__')[-1]
        if short.startswith('work_parallel_') or short == 'work_discovery_pickup':
            schema = tool.get('input_schema') or tool.get('inputSchema') or {}
            seen[short] = {'bytes': len(json.dumps(tool, ensure_ascii=False).encode('utf-8')),
                           'properties': sorted((schema.get('properties') or {}).keys()),
                           'required': schema.get('required') or []}
    if seen:
        STATE['schemas_seen'] = seen
        stamp('schemas_seen', tools={k: v['bytes'] for k, v in seen.items()})


def fork_reply(body, blob):
    STATE['fork_requests'] += 1
    if STATE['fork_requests'] == 1:
        try:
            import sqlite3
            with sqlite3.connect('file:' + str(cfg / 'work-parallel.db') + '?mode=ro', uri=True, timeout=1) as db:
                rows = [json.loads(b) for (b,) in db.execute('select body from leases')]
            stamp('fork_first_request', leases=[(r['id'][:8], r['state'], r.get('host_id')) for r in rows])
        except Exception as error:  # noqa: BLE001
            stamp('fork_first_request', error=repr(error))
    try:
        assignment = json.JSONDecoder().raw_decode(blob.split('Assignment JSON:', 1)[1].strip())[0]
    except (ValueError, IndexError):
        stamp('fork_no_assignment')
        return [{'type': 'text', 'text': 'FIXTURE-NO-ASSIGNMENT'}], 'end_turn'
    results = all_results(body)
    if BAD_FIRST and 'fx_bad' not in results:
        # What kimbob's forks sent: a file path as the artifact and event "complete".
        if FORK_DELAY:
            time.sleep(FORK_DELAY)
        return call(body, 'fx_bad', 'work_parallel_report', {
            'lease_id': assignment['lease_id'], 'worker_token': assignment['worker_token'],
            'event': 'completion', 'artifact': 'mockups/fixture.html', 'evidence': 'fixture done'})
    if BAD_FIRST and 'fx_bad' in results and not any(e['kind'] == 'fork_bad_result' for e in EVENTS):
        stamp('fork_bad_result', error=results['fx_bad']['error'], text=results['fx_bad']['text'][:500])
    if 'fx_completion' not in results:
        if FORK_DELAY:
            time.sleep(FORK_DELAY)
        return call(body, 'fx_completion', 'work_parallel_report', {
            'lease_id': assignment['lease_id'], 'worker_token': assignment['worker_token'],
            'event': 'completion', 'plan_version': assignment.get('plan_version'),
            'artifact': ARTIFACT, 'evidence': 'fixture.txt read; schema fixture complete',
            'detail': {'summary': 'Read fixture.txt in the assigned worktree',
                       'coverage': [{'item_id': assignment['item_id'], 'verified': True}],
                       'verification': 'fixture.txt line 1 is "work schema fixture"', 'workspace': None}})
    stamp('fork_report_result', error=results['fx_completion']['error'], text=results['fx_completion']['text'][:400])
    return [{'type': 'text', 'text': 'FIXTURE-FORK-COMPLETED'}], 'end_turn'


def review_row(status):
    review = status.get('review') if isinstance(status.get('review'), dict) else {}
    rows = review.get('pending') if isinstance(review.get('pending'), list) else status.get('parallel_reviews') or []
    rows = [r for r in rows if isinstance(r, dict) and not r.get('decision')]
    return (rows[0] if rows else None), review.get('version')


def main_reply(body):
    results = all_results(body)
    text = last_user_text(body)
    sid = STATE['sid']
    if 'schema fixture go' in text and 'fx_plan' not in results:
        return call(body, 'fx_plan', 'work_plan_set', {
            'session_id': sid, 'goal': 'Schema fixture goal',
            'children': [{'title': 'Fixture phase', 'children': [{'title': 'Read fixture.txt and report'}]}]})
    if 'fx_plan' in results and 'fx_exec' not in results:
        return call(body, 'fx_exec', 'work_execute', {'session_id': sid, 'user_confirmed': True})
    status_key = next((k for k in results if k and k.startswith('fx_pstatus')), None)
    review_key = next((k for k in results if k and k.startswith('fx_review')), None)
    if review_key and not STATE['reviewed']:
        STATE['reviewed'] = results[review_key]
        stamp('main_review_result', error=results[review_key]['error'], text=results[review_key]['text'][:500])
        lease = (first_json(results[review_key]['text']) or {}).get('lease_id') or STATE.get('lease_id')
        return call(body, 'fx_diag', 'work_parallel_event', {'event': 'fork_diagnose', 'lease_id': lease})
    if 'fx_diag' in results and not STATE['diagnosed']:
        STATE['diagnosed'] = results['fx_diag']
        stamp('main_diagnose_result', error=results['fx_diag']['error'], text=results['fx_diag']['text'][:400])
        return [{'type': 'text', 'text': 'FIXTURE-MAIN-DONE'}], 'end_turn'
    if status_key and not review_key:
        status = first_json(results[status_key]['text']) or {}
        row, version = review_row(status)
        if not row:
            stamp('main_status_no_review', keys=sorted(status)[:30])
            return [{'type': 'text', 'text': 'FIXTURE-NO-REVIEW-YET'}], 'end_turn'
        STATE['lease_id'] = row.get('lease_id')
        args = {'lease_id': row['lease_id'], 'decision': 'approve',
                'evidence': 'main opened fixture.txt and the artifact digest; approve',
                'expected_finalization_version': version if isinstance(version, int) else row.get('finalization_version')}
        if isinstance(row.get('review_pin'), str):
            args['expected_review_pin'] = row['review_pin']
        return call(body, 'fx_review_' + uuid.uuid4().hex[:6], 'work_parallel_item_review', args)
    if ('awaiting' in text and 'review' in text) and not STATE['reviewed'] and not status_key:
        stamp('main_review_prompt', excerpt=text[:200])
        return call(body, 'fx_pstatus_' + uuid.uuid4().hex[:6], 'work_parallel_status', {})
    return [{'type': 'text', 'text': 'FIXTURE-MAIN-IDLE'}], 'end_turn'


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
        record_schemas(body)
        blob = '\n'.join(strings(body.get('messages') or []))
        fork = 'Assignment JSON:' in blob
        try:
            blocks, stop = fork_reply(body, blob) if fork else main_reply(body)
        except Exception as error:  # noqa: BLE001 - the stub reports, never crashes the run
            stamp('stub_error', role='fork' if fork else 'main', error=repr(error))
            blocks, stop = [{'type': 'text', 'text': 'FIXTURE-ERROR'}], 'end_turn'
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
guard = [pathlib.Path.home() / '.claude/settings.json', pathlib.Path.home() / '.claude.json']


def hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in guard}


def router_tools_list():
    request = urllib.request.Request(f'http://127.0.0.1:{rp}/ca/mcp', method='POST',
                                     data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}}).encode(),
                                     headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'})
    with urllib.request.urlopen(request, timeout=15) as response:
        tools = json.load(response)['result']['tools']
    work = {t['name']: t for t in tools if t['name'].startswith('work_parallel_') or t['name'] == 'work_discovery_pickup'}
    return {'count': len(tools), 'total_bytes': sum(len(json.dumps(t, ensure_ascii=False).encode()) for t in tools),
            'work_parallel_bytes': sum(len(json.dumps(t, ensure_ascii=False).encode()) for t in work.values()),
            'work_parallel': {n: sorted(t['inputSchema'].get('properties') or {}) for n, t in work.items()}}


before = hashes()
script = root / 'launch.cmd'
script.write_text(
    '@echo off\ncd /d "' + str(ws) + '"\n"' + sys.executable + '" "' + str(SOURCE / 'ciel_runtime.py')
    + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check --dangerously-skip-permissions\n',
    encoding='utf-8')
session = None
result = {'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'upstream_port': up, 'fork_delay': FORK_DELAY}


def snap(name):
    raw = session.output_tail()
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
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    STATE['sid'] = sid
    ws_state = health.parent.parent
    result.update(session_id=sid, workspace_state=str(ws_state))
    stamp('launched', session_id=sid)
    time.sleep(5)
    result['router_tools_list'] = router_tools_list()
    stamp('router_tools_list', work_parallel_bytes=result['router_tools_list']['work_parallel_bytes'],
          total=result['router_tools_list']['total_bytes'])
    snap('screen-01-launched')

    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_TEST_ISOLATED='1', CLAUDE_CONFIG_DIR=str(ccfg))
    from ciel_runtime_support.work_parallel import WorkParallelStore
    from ciel_runtime_support import work_parallel_mcp as wpm
    from ciel_runtime_support.work_plan_store import session_work_plan_store
    ledger = WorkParallelStore(cfg / 'work-parallel.json')
    board = session_work_plan_store(ws_state, sid)

    def hold_bind():
        import sqlite3
        end = time.time() + 300
        while time.time() < end:
            try:
                with sqlite3.connect('file:' + str(cfg / 'work-parallel.db') + '?mode=ro', uri=True, timeout=1) as db:
                    rows = [json.loads(b) for (b,) in db.execute('select body from leases')]
            except Exception:  # noqa: BLE001
                rows = []
            target = next((r for r in rows if r.get('state') == 'reserved' and r.get('host_id') is None), None)
            if target:
                db = sqlite3.connect(str(cfg / 'work-parallel.db'), timeout=5, isolation_level=None)
                db.execute('BEGIN IMMEDIATE')
                stamp('bind_hold_start', lease=target['id'][:8])
                time.sleep(HOLD_BIND)
                db.execute('ROLLBACK')
                db.close()
                stamp('bind_hold_end', lease=target['id'][:8])
                return
            time.sleep(0.02)
    if HOLD_BIND:
        threading.Thread(target=hold_bind, daemon=True).start()
    session.write(b'schema fixture go')
    time.sleep(1)
    session.write(b'\r')
    # The whole flow can finish within seconds (the lease is done and its
    # host binding retired), so read the lease from the fork's own report.
    reported = wait_for('fork report accepted', lambda: next((e for e in EVENTS if e['kind'] == 'fork_report_result'
                                                            and not e['error']), None), 420)
    result['refused_reports_before_accept'] = sum(1 for e in EVENTS if e['kind'] == 'fork_report_result' and e['error'])
    lease_id = (first_json(reported['text']) or {}).get('lease_id')
    snap('screen-02-fork-reported')
    wait_for('main review decided', lambda: STATE['reviewed'], 300)
    wait_for('main diagnose answered', lambda: STATE['diagnosed'], 120)
    time.sleep(3)
    snap('screen-03-reviewed')

    final_lease = ledger.read()['leases'].get(lease_id, {})
    review = wpm.finalization(ledger).read()['reviews'].get(lease_id, {})
    evidence_state = wpm.native_evidence(ledger).read()
    item_id = (first_json(reported['text']) or {}).get('item_id')
    leaf = next((n for n in board.read()['nodes'] if n['id'] == item_id), {})
    run = wpm.coordination(ledger).read().get('runs', {}).get(lease_id) or {}
    result['final'] = {'lease_id': lease_id, 'item_id': item_id, 'lease_state': final_lease.get('state'),
                       'lease_host_id': final_lease.get('host_id'), 'run_agent_id': run.get('agent_id'),
                       'run_exit': run.get('exit'), 'review_decision': review.get('decision'),
                       'review_state': review.get('state'), 'leaf_status': leaf.get('status'),
                       'native_evidence_version': evidence_state.get('version')}
    logs = list(cfg.rglob('router.log'))
    lines = []
    for log in logs:
        lines += log.read_text(encoding='utf-8', errors='replace').splitlines()
    drops = [line[:300] for line in lines if 'tool_guard' in line and 'work_' in line]
    dropped_calls = [line[:300] for line in lines if re.search(r'dropp?ed .*tool|missing required', line, re.I)]
    result['bind_wait_lines'] = [line[:300] for line in lines if 'work_parallel_report_bind_wait' in line]
    result['router_log'] = {'files': [str(p) for p in logs], 'tool_guard_work_lines': drops[:20],
                            'dropped_or_missing_required': dropped_calls[:20],
                            'native_observation_calls': sum('native_observation' in line for line in lines)}
    seen = STATE['schemas_seen'] or {}
    result['schemas_seen'] = seen
    # The router adds session_id to every Work tool it serves.
    result['schema_match'] = {name: set(seen.get(name, {}).get('properties', [])) - {'session_id'} == set(fields)
                              for name, fields in TOOL_FIELDS.items()}
    result['checks'] = {
        'schemas_match_tool_fields': (bool(seen) and all(result['schema_match'].values())) if TOOL_FIELDS else None,
        'fork_report_accepted': any(e['kind'] == 'fork_report_result' and not e['error'] for e in EVENTS),
        'first_report_accepted': next((not e['error'] for e in EVENTS if e['kind'] == 'fork_report_result'), False),
        'report_waited_for_bind': (any('bound=true' in line for line in result['bind_wait_lines']) if HOLD_BIND else None),
        'review_call_ok': bool(STATE['reviewed']) and not STATE['reviewed']['error'],
        'review_approved': review.get('decision') == 'approve',
        'diagnose_ok': bool(STATE['diagnosed']) and not STATE['diagnosed']['error'],
        # A call the router dropped never reaches the MCP server, so no result comes back for it.
        'every_call_answered': all(c in SEEN_RESULTS for c in CALLS),
        'no_missing_tool': not any(e['kind'] == 'missing_tool' for e in EVENTS),
        'no_stub_error': not any(e['kind'] == 'stub_error' for e in EVENTS),
        'bad_artifact_refused_with_format': (any(e['kind'] == 'fork_bad_result' and e['error']
                                                 and 'SHA-256' in e['text'] for e in EVENTS) if BAD_FIRST else None),
    }
    result['calls'] = CALLS
    result['ok'] = all(v is not False for v in result['checks'].values())
    if HOLD:
        (OUT / 'ready.json').write_text(json.dumps({'port': rp, 'session_id': sid}), encoding='utf-8')
        stamp('hold', note='create OUT/release when done')
        wait_for('release', lambda: (OUT / 'release').exists(), 900)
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
    after = hashes()
    # ~/.claude.json is rewritten by every live Claude Code session on this
    # machine; settings.json holds the hooks/statusline a stray launch rewrites.
    result['guard'] = {path: before[path] == after[path] for path in before}
    result['guard_unchanged'] = before == after
    (OUT / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: result.get(k) for k in ('ok', 'error', 'checks', 'final', 'bind_wait_lines', 'guard')},
                     ensure_ascii=False), flush=True)
