"""Isolated E2E: the model list's limits reach Claude Code, the status line and the wire.

Real launcher + real claude CLI in a ConPTY, loopback stub upstream, fake key.
Usage: python limits_e2e.py SOURCE OUT VARIANT
  gateway         CielAiRouter, stored window 1,000,000, list 872,000 / output 65,536
  gateway-refuse  the same; the stub refuses max_tokens above 65,536
  vllm            provider defaults (32,768 / 4,096), server list 872,000, no output limit
  typed           CielAiRouter, the person typed 600,000 and 40,000
Needs pyte and pillow (screen capture only).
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
VARIANT = sys.argv[3]
OUT.mkdir(parents=True, exist_ok=True)
root = pathlib.Path(tempfile.mkdtemp(prefix='limits-e2e-'))
tmp, cfg, ccfg, ws = [root / name for name in ('tmp', 'tmp/cfg', 'claude', 'workspace')]
for path in (tmp, cfg, ccfg, ws):
    path.mkdir(parents=True, exist_ok=True)
for key in [key for key in os.environ if key.upper().startswith('CIEL_RUNTIME_')]:
    del os.environ[key]
os.environ.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_TEST_ISOLATED='1', TEMP=str(tmp), TMP=str(tmp))
sys.path.insert(0, str(SOURCE))
from ciel_runtime_support.windows_conpty import WindowsConPtySession  # noqa: E402

subprocess.run(['git', '-C', str(ws), 'init', '-q'], check=True, capture_output=True)
MODEL = 'stub-combo'
PROVIDER = 'vllm' if VARIANT == 'vllm' else 'cielairouter'
REFUSE_ABOVE = 65536 if VARIANT == 'gateway-refuse' else 0
ROW = ({'id': MODEL, 'object': 'model', 'owned_by': 'vllm', 'max_model_len': 872000} if VARIANT == 'vllm' else
       {'id': MODEL, 'object': 'model', 'owned_by': 'combo', 'root': MODEL, 'context_length': 872000,
        'max_input_tokens': 872000, 'max_output_tokens': 65536,
        'capabilities': {'tool_calling': True, 'thinking': True, 'reasoning': True}})
LOCK = threading.Lock()
REQUESTS = []


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def sendj(self, value, status=200):
        data = json.dumps(value).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        return self.sendj({'object': 'list', 'data': [ROW]} if 'models' in self.path else {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 100})
        asked = body.get('max_tokens') or body.get('max_completion_tokens')
        refused = bool(REFUSE_ABOVE and asked and asked > REFUSE_ABOVE)
        with LOCK:
            REQUESTS.append({'path': self.path.split('?')[0], 'model': body.get('model'), 'max_tokens': asked,
                             'tools': len(body.get('tools') or []), 'status': 400 if refused else 200})
        if refused:
            return self.sendj({'type': 'error', 'error': {'type': 'invalid_request_error',
                              'message': f'max_tokens: {asked} > {REFUSE_ABOVE}, which is the maximum'}}, 400)
        if self.path.split('?')[0].endswith('chat/completions'):
            chunk = {'id': 'c1', 'object': 'chat.completion.chunk', 'model': body.get('model'),
                     'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'LIMITS-OK'}, 'finish_reason': None}]}
            done = {**chunk, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}],
                    'usage': {'prompt_tokens': 1200, 'completion_tokens': 5}}
            if not body.get('stream'):
                return self.sendj({**chunk, 'object': 'chat.completion', 'choices': [
                    {'index': 0, 'message': {'role': 'assistant', 'content': 'LIMITS-OK'}, 'finish_reason': 'stop'}]})
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.end_headers()
            for value in (chunk, done):
                self.wfile.write(('data: ' + json.dumps(value) + '\n\n').encode())
            self.wfile.write(b'data: [DONE]\n\n')
            self.close_connection = True
            return
        msg = {'id': 'msg_' + uuid.uuid4().hex, 'type': 'message', 'role': 'assistant', 'model': body.get('model'),
               'content': [{'type': 'text', 'text': 'LIMITS-OK'}], 'stop_reason': 'end_turn', 'stop_sequence': None,
               'usage': {'input_tokens': 1200, 'output_tokens': 5}}
        if not body.get('stream'):
            return self.sendj(msg)
        events = [
            ('message_start', {'type': 'message_start', 'message': {**msg, 'content': [], 'stop_reason': None}}),
            ('content_block_start', {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}),
            ('content_block_delta', {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': 'LIMITS-OK'}}),
            ('content_block_stop', {'type': 'content_block_stop', 'index': 0}),
            ('message_delta', {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None},
                               'usage': {'output_tokens': 5}}),
            ('message_stop', {'type': 'message_stop'}),
        ]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for name, value in events:
            self.wfile.write(('event: ' + name + '\ndata: ' + json.dumps(value) + '\n\n').encode('utf-8'))
            self.wfile.flush()
        self.close_connection = True


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


server = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
router_port = free_port()
entry = {'base_url': base, 'api_key': 'fixture-not-real', 'current_model': MODEL}
if VARIANT.startswith('gateway'):
    entry.update(context_window=1000000)
if VARIANT == 'typed':
    entry.update(context_window=600000, context_window_explicit=True, max_output_tokens=40000,
                 output_tokens_explicit=True)
(cfg / 'config.json').write_text(json.dumps({
    'current_provider': PROVIDER, 'language': 'en', 'providers': {PROVIDER: entry}}), encoding='utf-8')
(ccfg / '.claude.json').write_text(json.dumps({
    'hasCompletedOnboarding': True, 'numStartups': 3, 'bypassPermissionsModeAccepted': True,
    'projects': {key: {'hasTrustDialogAccepted': True, 'allowedTools': [], 'mcpServers': {},
                       'enabledMcpjsonServers': [], 'disabledMcpjsonServers': []}
                 for path in (str(ws), ws.as_posix()) for key in (path, path.lower(), path.replace('Temp', 'temp'))},
}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(router_port), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(ccfg), TEMP=str(tmp), TMP=str(tmp), CIEL_RUNTIME_STARTUP_AUTO_ANSWER='1',
           DISABLE_AUTOUPDATER='1', CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_TELEMETRY='1')
live = pathlib.Path.home() / '.claude/settings.json'
digest = lambda: hashlib.sha256(live.read_bytes()).hexdigest() if live.exists() else None
before = digest()
script = root / 'launch.cmd'
# A venv python is a redirecting stub; the launch lease needs the real process.
python = getattr(sys, '_base_executable', None) or sys.executable
script.write_text('@echo off\ncd /d "' + str(ws) + '"\n"' + python + '" "' + str(SOURCE / 'ciel_runtime.py')
                  + '" cli --ca-runtime claude --ca-no-update-check --ca-no-self-update-check '
                  + '--dangerously-skip-permissions -- --debug\n', encoding='utf-8')
# The launcher keeps test runs out of the live settings; give the isolated claude its own status line.
(ccfg / 'settings.json').write_text(json.dumps({'statusLine': {'type': 'command', 'padding': 0, 'refreshInterval': 1000,
    'command': f'"{pathlib.Path(python).as_posix()}" "{(cfg / "ciel-runtime-statusline.py").as_posix()}"'}}), encoding='utf-8')
session = None


def screen_lines():
    import pyte
    screen = pyte.Screen(200, 45)
    stream = pyte.ByteStream(screen)
    stream.feed(session.output_tail())
    return screen.display


def wait_for(predicate, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(1)
    return predicate()


def main_requests():
    with LOCK:
        return [r for r in REQUESTS if r['tools']]


result = {'variant': VARIANT, 'scratch': str(root), 'source': str(SOURCE)}
try:
    session = WindowsConPtySession(['cmd.exe', '/c', str(script)], env, log=lambda *_: None,
                                   mirror_output=False, forward_stdin=False)
    session._kernel32.ResizePseudoConsole(session._hpc, session._coord_type(200, 45))
    ready = wait_for(lambda: b'bypass permissions' in session.output_tail(), 150)
    result['tui_ready'] = ready
    time.sleep(8)
    session.write(b'say the probe word')
    time.sleep(1)
    session.write(b'\r')
    result['answered'] = wait_for(
        lambda: any(r['status'] == 200 for r in main_requests()) and b'LIMITS-OK' in session.output_tail(), 120)
    time.sleep(8)
    lines = [line.rstrip() for line in screen_lines()]
    (OUT / f'{VARIANT}-screen.txt').write_text('\n'.join(lines), encoding='utf-8')
    result['status_lines'] = [line.strip() for line in lines if re.search(r'ctx [0-9]|Context', line)]
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype('C:/Windows/Fonts/consola.ttf', 15)
    image = Image.new('RGB', (1660, 18 * len(lines) + 20), (24, 24, 28))
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        draw.text((10, 10 + 18 * number), line, font=font, fill=(222, 222, 228))
    image.save(OUT / f'{VARIANT}-screen.png')
finally:
    with LOCK:
        result['upstream_requests'] = list(REQUESTS)
    if session:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(session.pid)], capture_output=True)
        session.close()
    time.sleep(3)
    stored = json.loads((cfg / 'config.json').read_text(encoding='utf-8'))
    for path in cfg.glob('workspaces/*/config.json'):
        stored = json.loads(path.read_text(encoding='utf-8'))
    pcfg = (stored.get('providers') or {}).get(PROVIDER) or {}
    result['stored'] = {k: pcfg.get(k) for k in (
        'context_window', 'context_window_explicit', 'max_model_len', 'max_output_tokens', 'output_tokens_explicit',
        'catalog_max_output_tokens', 'catalog_output_fallback_tokens')}
    logs = [p for p in list(cfg.rglob('router*.log')) + list(cfg.rglob('*.log')) if p.is_file()]
    result['router_log'] = sorted({line.strip()[:220] for p in logs
                                   for line in p.read_text(encoding='utf-8', errors='replace').splitlines()
                                   if 'output_limit_fallback' in line or 'launch_catalog_profile' in line})
    result['claude_autocompact_log'] = sorted({
        line.strip()[-200:] for p in (ccfg / 'debug').glob('*') if p.is_file()
        for line in p.read_text(encoding='utf-8', errors='replace').splitlines()
        if 'autocompact:' in line})[-3:]
    result['live_settings_unchanged'] = digest() == before
    with socket.socket() as probe:
        result['router_port_closed'] = probe.connect_ex(('127.0.0.1', router_port)) != 0
    server.shutdown()
    (OUT / f'{VARIANT}.json').write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(result, indent=1, ensure_ascii=False))
