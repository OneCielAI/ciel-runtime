"""Isolated E2E: a Work fork reviews its own result before it submits it.

Real launcher + claude CLI + ciel-work mods, loopback stub upstream, fake key.
Usage: self_review_e2e.py SOURCE OUT [VARIANT] [HOLD_SECONDS]

VARIANT
  full (default)  setting absent (default 2).
                  fork 1: completion with no reviews            -> returned
                          two reviews under the same conditions -> returned
                          two reviews under different conditions -> submitted
                  main:   rework with instructions and findings
                  fork 2 (rework): completion with review_skip_reason -> submitted
                  main:   approve
  auto            setting absent. fork 1 reports four times with no reviews:
                  three returns, the fourth is taken as it is.
  off             work_fork_review_min = 0: the prompt has no review section
                  and a completion with no reviews is submitted.

After the flow the driver reads and changes the setting through ciel-runtimectl,
then keeps the session open for HOLD_SECONDS (web Settings screenshot).
Nothing is asserted in the stub; the driver records and the checks are listed.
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

SOURCE = pathlib.Path(sys.argv[1]).resolve()
OUT = pathlib.Path(sys.argv[2]).resolve()
VARIANT = sys.argv[3] if len(sys.argv) > 3 else 'full'
HOLD_SECONDS = int(sys.argv[4]) if len(sys.argv) > 4 else 0
OUT.mkdir(parents=True, exist_ok=True)

root = pathlib.Path(tempfile.mkdtemp(prefix='self-review-e2e-'))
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
from ciel_runtime_support.work_parallel_receipts import coordination_store  # noqa: E402

(ws / 'fixture.txt').write_text('self review fixture\n', encoding='utf-8')
(ws / 'SOW' / 'long').mkdir(parents=True)
(ws / 'SOW' / 'long' / 'sow.md').write_text('# long SOW\n' + 'detail line for the step\n' * 4800 + '## last section\nMARKER-END-OF-SOW\n', encoding='utf-8')
for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture']):
    subprocess.run(['git', '-C', str(ws), *args], check=True, capture_output=True)

LOCK = threading.Lock()
EVENTS = []
PROMPTS = {}      # role -> the fork's assignment prompt
RESULTS = {}      # step id -> the tool result the stub was sent back
STATES = {}       # step id -> the lease state when the stub issued that step
MAIN = {}         # what main read and decided
LEAF = 'Write the self-review marker'
REWORK_EVIDENCE = "QA-1 failed on main's rerun.\nmarker.txt holds 'wrong' (expected 'aux-ok')."
REWORK_INSTRUCTIONS = ("Fix: write 'aux-ok' into marker.txt.\nDo not touch: fixture.txt.\n"
                       "QA-1 success condition: `type marker.txt` prints exactly aux-ok, exit 0.")
REWORK_FINDINGS = ["marker.txt is 'wrong' when the item id is the input (expected 'aux-ok')",
                   'no log of the QA-1 run was kept']
SKIP_REASON = 'fixture rework: the marker file is the whole change and QA-1 was rerun once'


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


def lease_state(lease_id):
    return (leases().get(lease_id) or {}).get('state')


def review(number, conditions):
    return {'checked': f'round {number}: read marker.txt and compared it with QA-1',
            'conditions': conditions, 'evidence': f'evidence/review{number}/marker.txt',
            'findings': 'none'}


def report_args(assignment, detail_extra):
    return {'lease_id': assignment.get('lease_id'), 'worker_token': assignment.get('worker_token'),
            'event': 'completion', 'plan_version': assignment.get('plan_version'),
            'artifact': hashlib.sha256(b'self review marker').hexdigest(),
            'evidence': 'marker.txt written; QA-1 rerun',
            'detail': {'summary': 'wrote the marker', 'verification': 'QA-1: type marker.txt -> aux-ok, exit 0',
                       'coverage': [{'item_id': assignment.get('item_id'), 'verified': True}],
                       'workspace': None, **detail_extra}}


# What each fork sends, in order: (step id, extra completion detail).
WORKER_STEPS = {
    'full': [('w1', {}),
             ('w2', {'reviews': [review(1, 'admin account, 12 rows'), review(2, 'Admin  ACCOUNT, 12 rows')]}),
             ('w3', {'reviews': [review(1, 'admin account, 12 rows'), review(2, 'viewer account, 0 rows')]})],
    'auto': [('w1', {}), ('w2', {}), ('w3', {}), ('w4', {})],
    'off': [('w1', {})],
}[VARIANT]
REWORK_STEPS = [('x1', {'review_skip_reason': SKIP_REASON, 'reviews': [review(1, 'input: the item id')]})]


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
            EVENTS.append({'at': round(time.time(), 2), 'model': body.get('model'), 'agent_id': agent_id,
                           'request_class': cls, 'fork': fork, 'msgs': len(messages), 'tools_count': len(tool_names)})
        if cls and cls not in ('main', 'subagent'):
            return ('text', 'Fixture summary.')

        def search(step, *names):
            """Load deferred tools once; None when they are all present."""
            if all(want(name) for name in names) or 'ToolSearch' not in tool_names or have(step):
                return None
            return ('tool', 'fixture_' + step, 'ToolSearch',
                    {'query': 'select:' + ','.join('mcp__ciel-runtime-router__' + name for name in names)})

        if not fork:
            if agent_id:
                return ('text', 'OTHER-AGENT')
            session_id = re.search(r'"session_id"\s*:\s*"([^"]+)"', blob + '\n' + system_blob)
            session_id = session_id.group(1) if session_id else ''
            loaded = search('search', 'work_plan_set', 'work_execute', 'work_parallel_status', 'work_parallel_item_review')
            if loaded:
                return loaded
            if not have('plan') and want('work_plan_set'):
                return ('tool', 'fixture_plan', want('work_plan_set'),
                        {'session_id': session_id, 'goal': 'Self-review probe goal', 'sow': 'SOW/long/sow.md',
                         'children': [{'title': 'Phase 1', 'children': [{'title': LEAF}]}]})
            if not have('exec') and want('work_execute'):
                return ('tool', 'fixture_exec', want('work_execute'), {'session_id': session_id, 'user_confirmed': True})
            # Results the host says await main's review, in the order main was told.
            waiting = []
            for text in user_texts(messages):
                if 'awaiting main review' in text or 'awaiting explicit main review' in text:
                    for lease_id in re.findall(r'"lease_id"\s*:\s*"([^"]+)"', text):
                        if lease_id not in waiting:
                            waiting.append(lease_id)
            for number, lease_id in enumerate(waiting[:2], 1):
                if have(f'review{number}'):
                    with LOCK:
                        MAIN.setdefault(f'review{number}_result', tool_result(messages, f'fixture_review{number}'))
                    continue
                if not have(f'rstatus{number}'):
                    if not want('work_parallel_status'):
                        return ('text', 'MAIN-NO-STATUS-TOOL')
                    return ('tool', f'fixture_rstatus{number}', want('work_parallel_status'), {'session_id': session_id})
                status = tool_result(messages, f'fixture_rstatus{number}')
                try:
                    view = json.loads(status['text'])['review']
                    row = next(r for r in view['pending'] if r.get('lease_id') == lease_id)
                except (ValueError, KeyError, StopIteration, TypeError) as error:
                    with LOCK:
                        MAIN[f'status{number}_error'] = f'{type(error).__name__}: {error}'[:200]
                        MAIN[f'status{number}_text'] = (status or {}).get('text', '')[:1500]
                    return ('text', 'MAIN-STATUS-UNREADABLE')
                with LOCK:
                    MAIN[f'pending{number}'] = {key: row.get(key) for key in (
                        'lease_id', 'item_id', 'state', 'verification', 'summary', 'evidence')}
                    MAIN[f'pending{number}_row'] = row
                args = {'session_id': session_id, 'lease_id': lease_id,
                        'expected_finalization_version': view['version']}
                if isinstance(row.get('review_pin'), str):
                    args['expected_review_pin'] = row['review_pin']
                if number == 1 and VARIANT == 'full':
                    args.update(decision='rework', evidence=REWORK_EVIDENCE, rework_instructions=REWORK_INSTRUCTIONS,
                                findings=REWORK_FINDINGS)
                else:
                    args.update(decision='approve', evidence='main reran QA-1: type marker.txt printed aux-ok, exit 0')
                return ('tool', f'fixture_review{number}', want('work_parallel_item_review'), args)
            return ('text', 'Fixture ready.')

        try:
            assignment = json.JSONDecoder().raw_decode(blob.rsplit('Assignment JSON:', 1)[1].strip())[0]
        except (ValueError, IndexError):
            assignment = {}
        if LEAF not in blob:
            return ('text', 'OTHER-FORK')
        role = 'rework' if assignment.get('role') == 'resume' else 'worker'
        with LOCK:
            if role not in PROMPTS:
                PROMPTS[role] = next((t for t in reversed(list(user_texts(messages))) if 'Assignment JSON:' in t), '')
        steps = REWORK_STEPS if role == 'rework' else WORKER_STEPS
        prefix = 'x' if role == 'rework' else 'w'
        loaded = search(prefix + 'search', 'work_parallel_report')
        if loaded:
            return loaded
        tool = want('work_parallel_report')
        if not tool:
            return ('text', 'FORK-NO-REPORT-TOOL')
        for step, extra in steps:
            got = tool_result(messages, 'fixture_' + step)
            if got is not None:
                with LOCK:
                    RESULTS.setdefault(step, got)
                continue
            with LOCK:
                STATES[step] = lease_state(assignment.get('lease_id'))
            return ('tool', 'fixture_' + step, tool, report_args(assignment, extra))
        return ('text', 'FORK-REPORT-DONE')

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
    **({'work_fork_review_min': 0} if VARIANT == 'off' else {}),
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
    return {'args': list(args), 'exit': done.returncode, 'stdout': done.stdout.strip()[-1500:],
            'stderr': done.stderr.strip()[-600:]}


def receipt(lease_id):
    try:
        coord = coordination_store(WorkParallelStore(ledger_path())).read()
        return coord['details'][coord['runs'][lease_id]['exit']['digest']]['body']
    except Exception as error:
        return {'error': f'{type(error).__name__}: {error}'[:200]}


before = hashes()
result = {'variant': VARIANT, 'scratch': str(root), 'source': str(SOURCE), 'router_port': rp, 'checks': {}}
checks = result['checks']
session = None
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
    sid = json.loads(health.read_text(encoding='utf-8'))['session_id']
    result['session_id'] = sid
    session.write(b'plan and run the self-review probe now\r')

    def scoped():
        return [lease for lease in leases().values() if lease.get('scope') == sid]

    def done():
        data = session.output_tail()
        (OUT / 'terminal.raw').write_bytes(data)
        text = data.decode('utf-8', 'replace')
        if 'Yes, I trust this folder' in text or 'Yes, I accept' in text:
            session.write(b'\r')
        if VARIANT == 'full':
            return 'review2_result' in MAIN
        return 'review1_result' in MAIN
    finished = wait_for(done, 420)
    time.sleep(6)
    (OUT / 'terminal.raw').write_bytes(session.output_tail())
    rows = scoped()
    result['leases'] = [{key: lease.get(key) for key in ('id', 'item_id', 'role', 'state', 'slot', 'priority')} for lease in rows]
    first = next((lease for lease in rows if lease.get('role') != 'resume'), None)
    second = next((lease for lease in rows if lease.get('role') == 'resume'), None)
    worker_prompt = PROMPTS.get('worker', '')
    rework_prompt = PROMPTS.get('rework', '')
    (OUT / 'fork-prompt-worker.txt').write_text(worker_prompt, encoding='utf-8')
    if rework_prompt:
        (OUT / 'fork-prompt-rework.txt').write_text(rework_prompt, encoding='utf-8')
    # The transcripts are what the forks and main really received; the stub's view is kept beside it.
    received = transcript_results()
    result['results'] = received
    result['results_seen_by_stub'] = RESULTS
    result['lease_state_when_step_was_sent'] = STATES
    result['main'] = MAIN
    # A decided review's receipt is archived, so the verification text is read from
    # the review row main was given (its own work_parallel_status).
    result['receipt_first'] = receipt(first['id']) if first else None
    result['receipt_rework'] = receipt(second['id']) if second else None
    text = lambda step: (received.get(step) or {}).get('text', '')
    failed = lambda step: (received.get(step) or {}).get('is_error', True)
    verification = (MAIN.get('pending1_row') or {}).get('verification') or ''
    verification2 = (MAIN.get('pending2_row') or {}).get('verification') or ''
    result['verification_main_was_given'] = {'first': verification, 'rework': verification2}
    checks['flow_finished'] = bool(finished)
    checks['fork_gets_the_whole_sow'] = ('MARKER-END-OF-SOW' in worker_prompt and worker_prompt.count('detail line for the step') == 4800
                                         and '앞부분만' not in worker_prompt)
    result['worker_prompt_chars'] = len(worker_prompt)
    if VARIANT == 'off':
        checks['prompt_has_no_review_section'] = bool(worker_prompt) and '제출 전 자체 리뷰' not in worker_prompt
        checks['w1_submitted_without_reviews'] = '"state": "submitted"' in text('w1') and not failed('w1')
        checks['main_review_row_has_no_review_text'] = bool(verification) and 'Self-reviews before submission' not in verification
    else:
        checks['prompt_tells_two_reviews'] = '자기 결과를 최소 2회' in worker_prompt and '{min}' not in worker_prompt
        checks['prompt_tells_to_vary_conditions'] = '회차마다 조건을 바꾸십시오' in worker_prompt
        checks['prompt_names_the_way_out'] = 'detail.review_skip_reason' in worker_prompt
        checks['w1_returned_0_of_2'] = 'completion reviews required: 0 of 2 recorded in detail.reviews' in text('w1')
        checks['w1_return_explains_both_ways'] = ('detail.review_skip_reason' in text('w1')
                                                  and '보고 실패나 연결 오류가 아니며' in text('w1'))
        checks['lease_still_running_after_w1'] = STATES.get('w2') == 'running'
    if VARIANT == 'full':
        checks['w2_same_conditions_not_counted'] = ('1 of 2 recorded' in text('w2')
                                                    and 'review 2 has the same conditions as review 1' in text('w2'))
        checks['lease_still_running_after_w2'] = STATES.get('w3') == 'running'
        checks['w3_submitted'] = '"state": "submitted"' in text('w3') and not failed('w3')
        checks['main_review_row_lists_two_reviews_with_conditions'] = (
            'Self-reviews before submission: 2\n' in verification and 'conditions: admin account, 12 rows' in verification
            and 'conditions: viewer account, 0 rows' in verification)
        review1 = text('review1')
        result['review1_result'] = received.get('review1')
        checks['rework_accepted_without_advice'] = 'rework_ready' in review1 and 'rework_advice' not in review1
        block = re.search(r'<rework>\n([\s\S]*?)\n</rework>', rework_prompt)
        block = block.group(1) if block else ''
        result['rework_block'] = block
        checks['rework_fork_started'] = bool(second) and 'as required rework' in rework_prompt
        checks['rework_prompt_has_evidence_with_line_breaks'] = REWORK_EVIDENCE in block
        checks['rework_prompt_has_instructions_with_line_breaks'] = REWORK_INSTRUCTIONS in block
        checks['rework_prompt_has_findings'] = all('- ' + finding in block for finding in REWORK_FINDINGS)
        checks['rework_prompt_tells_to_reproduce_first'] = '메인의 리워크 지시입니다' in rework_prompt
        checks['rework_prompt_tells_two_reviews_again'] = ('자기 결과를 최소 2회' in rework_prompt
                                                           and '리워크도 이전 기록을 다시 쓰지 말고' in rework_prompt)
        checks['x1_skip_reason_submitted'] = '"state": "submitted"' in text('x1') and not failed('x1')
        checks['main_review_row_carries_the_skip_reason'] = (
            'Self-reviews before submission: 1 of 2 required; the fork submitted without the rest: ' + SKIP_REASON
            in verification2)
        result['review2_result'] = received.get('review2')
        checks['main_approved_the_rework_result'] = bool(text('review2')) and not failed('review2')
    if VARIANT == 'auto':
        for step in ('w2', 'w3'):
            checks[step + '_returned'] = 'completion reviews required: 0 of 2' in text(step)
        checks['lease_still_running_after_w3'] = STATES.get('w4') == 'running'
        checks['w4_taken_as_it_is'] = '"state": "submitted"' in text('w4') and not failed('w4')
        checks['main_review_row_says_taken_after_3_returns'] = (
            'Self-reviews before submission: 0 of 2 required; taken as it is after 3 returns' in verification)
    # The setting through ciel-runtimectl on the same isolated config.
    result['ctl'] = [ctl('get', 'work_fork_review_min'), ctl('set', 'work_fork_review_min', '5'),
                     ctl('get', 'work_fork_review_min'), ctl('set', 'work_fork_review_min', '11')]
    expected_first = '0' if VARIANT == 'off' else '2'
    checks['ctl_get_shows_the_value'] = ('work_fork_review_min = ' + expected_first) in result['ctl'][0]['stdout']
    checks['ctl_set_5_is_read_back'] = result['ctl'][1]['exit'] == 0 and 'work_fork_review_min = 5' in result['ctl'][2]['stdout']
    checks['ctl_refuses_11'] = result['ctl'][3]['exit'] != 0 and 'whole number from 0 to 10' in result['ctl'][3]['stderr']
    (OUT / 'ready.json').write_text(json.dumps({'router_port': rp, 'session_id': sid, 'scratch': str(root)}), encoding='utf-8')
    if HOLD_SECONDS:
        release = OUT / 'release'
        wait_for(release.exists, HOLD_SECONDS)
    result['ctl_after'] = [ctl('get', 'work_fork_review_min')]
    result['errors'] = [e for e in EVENTS if 'error' in e]
finally:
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
    print(json.dumps({'variant': VARIANT, 'checks': checks, 'failed': [k for k, v in checks.items() if not v],
                      'leases': result.get('leases'), 'errors': result.get('errors')}, ensure_ascii=False, indent=1))
