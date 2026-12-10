"""Real router (ciel_runtime.py serve) in a sandboxed profile against a stub CielAiRouter
gateway. The fork model `_Walkie_P4-5` answers only with the gateway's quota notice; the
configured model `_Walkie_P1-SAMA` answers normally. Requests are sent the way Claude Code
sends a fork's turn (streamed, model `ciel-runtime-cielairouter-_walkie_p4-5`).
usage: python quota-fallback-router-e2e.py <tree> <out.json>"""
import json, os, socket, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
out_path = Path(sys.argv[2])
root = Path(tempfile.mkdtemp(prefix='quota-fallback-e2e-'))
home, cfg, folder = root / 'home', root / 'cfg', root / 'walkie'
for d in (home, cfg, folder, home / 'AppData' / 'Roaming', home / 'AppData' / 'Local'):
    d.mkdir(parents=True, exist_ok=True)
NOTICE = ("\n⚠ Individual quota reached. Please upgrade your subscription to increase your limits. "
          "Resets in 76h11m15s.\n")
seen = []


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def sendj(self, value):
        raw = json.dumps(value).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.sendj({'object': 'list', 'data': [
            {'id': m, 'object': 'model', 'context_window': 200000, 'max_tokens': 8192,
             'capabilities': {'tool_calling': True, 'thinking': True}}
            for m in ('_Walkie_P1-SAMA', '_Walkie_P4-5')]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or b'{}')
        if 'count_tokens' in self.path:
            return self.sendj({'input_tokens': 10})
        model = body.get('model')
        seen.append({'path': self.path, 'model': model, 'stream': body.get('stream')})
        if model == '_Walkie_P4-5':
            text, usage = NOTICE, {'input_tokens': 0, 'output_tokens': 0}
        else:
            text, usage = 'Fallback answer from the configured model.', {'input_tokens': 12, 'output_tokens': 8}
        events = [
            {'type': 'message_start', 'message': {'id': 'msg_stub', 'type': 'message', 'role': 'assistant',
                                                  'model': model, 'content': [], 'stop_reason': None,
                                                  'usage': {'input_tokens': usage['input_tokens'], 'output_tokens': 0}}},
            {'type': 'ping'},
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': text}},
            {'type': 'content_block_stop', 'index': 0},
            {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None},
             'usage': {'output_tokens': usage['output_tokens']}},
            {'type': 'message_stop'},
        ]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode('utf-8'))
            self.wfile.flush()
        self.close_connection = True


up, rp = free_port(), free_port()
server = ThreadingHTTPServer(('127.0.0.1', up), Gateway)
threading.Thread(target=server.serve_forever, daemon=True).start()
(cfg / 'config.json').write_text(json.dumps({'current_provider': 'cielairouter', 'providers': {'cielairouter': {
    'base_url': f'http://127.0.0.1:{up}', 'api_key': 'fixture-not-real', 'current_model': '_Walkie_P1-SAMA',
    'context_window': 200000, 'max_output_tokens': 8192}}}), encoding='utf-8')
env = {k: v for k, v in os.environ.items()
       if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(cfg), CIEL_RUNTIME_ROUTER_PORT=str(rp), CIEL_RUNTIME_TEST_ISOLATED='1',
           CLAUDE_CONFIG_DIR=str(home / '.claude'), HOME=str(home), USERPROFILE=str(home),
           APPDATA=str(home / 'AppData' / 'Roaming'), LOCALAPPDATA=str(home / 'AppData' / 'Local'),
           TEMP=str(root), TMP=str(root), CIEL_RUNTIME_LOG_LEVEL='DEBUG')


def turn(model, label):
    before = len(seen)
    body = {'model': model, 'stream': True, 'max_tokens': 1024,
            'messages': [{'role': 'user', 'content': f'E2E fork turn {label}'}]}
    request = urllib.request.Request(f'http://127.0.0.1:{rp}/v1/messages', data=json.dumps(body).encode('utf-8'),
                                     method='POST', headers={'Content-Type': 'application/json',
                                                             'anthropic-version': '2023-06-01'})
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode('utf-8', 'replace')
            status = response.status
    except urllib.error.HTTPError as error:
        raw, status = error.read().decode('utf-8', 'replace'), error.code
    text = ''
    for line in raw.splitlines():
        if line.startswith('data:'):
            try:
                event = json.loads(line[5:])
            except ValueError:
                continue
            if event.get('type') == 'content_block_delta':
                text += (event.get('delta') or {}).get('text') or ''
    return {'label': label, 'request_model': model, 'status': status, 'client_text': text,
            'gateway_saw': [s['model'] for s in seen[before:]], 'seconds': round(time.time() - started, 2)}


result = {'tree': str(tree), 'router_port': rp, 'gateway_port': up}
proc = subprocess.Popen([sys.executable, str(tree / 'ciel_runtime.py'), 'serve'], env=env, cwd=str(folder),
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
try:
    end = time.time() + 90
    while time.time() < end:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{rp}/health', timeout=3) as r:
                result['health_status'] = r.status
                break
        except Exception:
            time.sleep(0.5)
    result['turns'] = [
        turn('ciel-runtime-cielairouter-_walkie_p4-5', '1 fork model, first notice'),
        turn('ciel-runtime-cielairouter-_walkie_p4-5', '2 fork model, recorded'),
        turn('ciel-runtime-cielairouter-_walkie_p1-sama', '3 configured model'),
    ]
    time.sleep(1)
    text = ''.join(p.read_text(encoding='utf-8', errors='replace') for p in sorted(cfg.rglob('router.log')))
    result['router_log'] = [line for line in text.splitlines()
                            if 'fork_model_quota' in line or ('POST /v1/messages' in line)][:12]
finally:
    proc.terminate()
    try:
        proc.wait(10)
    except Exception:
        proc.kill()
    server.shutdown()
out_path.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
print(json.dumps(result, indent=1, ensure_ascii=False))
