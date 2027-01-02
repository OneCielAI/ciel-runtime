import json, os, sys, tempfile, threading, time, pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path[:0] = ['scripts', '.']
import run_test_group as g
state = g.isolate_runtime_state()
LIMIT = {'value': 1000000}; HITS = []
class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        HITS.append(self.path)
        raw = json.dumps({'object': 'list', 'data': [{'id': '_Walkie_Main_OneCiel', 'object': 'model', 'max_input_tokens': LIMIT['value'], 'context_length': LIMIT['value'], 'max_output_tokens': 65536, 'capabilities': {'tool_calling': True, 'thinking': True}}]}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(raw))); self.end_headers(); self.wfile.write(raw)
server = ThreadingHTTPServer(('127.0.0.1', 0), Stub); threading.Thread(target=server.serve_forever, daemon=True).start()
import ciel_runtime as c
cfg = c.load_config(); cfg['current_provider'] = 'cielairouter'
cfg['providers']['cielairouter'].update(base_url=f'http://127.0.0.1:{server.server_port}', api_key='fixture-not-real', current_model='_Walkie_Main_OneCiel', context_window=872000)
c.save_config(cfg)
def show(tag):
    p = c.load_config()['providers']['cielairouter']
    info = c.read_model_info_cache('cielairouter', p)
    print('  DEBUG', tag, 'info:', json.dumps(info.get('_Walkie_Main_OneCiel'))[:200], '| policy reapply:', c.provider_model_catalog_policy('cielairouter', p).reapply_catalog_profile_at_launch)
def launch(label):
    conf = c.load_config(); p = conf['providers']['cielairouter']; before = len(HITS)
    c.ensure_model_cache_for_launch('cielairouter', p)
    saved = c.load_config()['providers']['cielairouter'].get('context_window')
    print(f'{label}: gateway says {LIMIT["value"]:,} | fetched from gateway: {len(HITS) > before} | context_window used {p.get("context_window"):,} saved {saved:,}')
def age(seconds):
    for f in (c.MODEL_LIST_CACHE_PATH, c.MODEL_REGISTRY_PATH):
        d = json.loads(pathlib.Path(f).read_text(encoding='utf-8'))
        def back(v):
            if isinstance(v, dict):
                if isinstance(v.get('time'), (int, float)): v['time'] -= seconds
                for x in v.values(): back(x)
        back(d); pathlib.Path(f).write_text(json.dumps(d), encoding='utf-8')
launch('1st launch (no cache), setting was 872,000'); show('after 1st')
LIMIT['value'] = 872000
launch('restart within 5 min')
age(3600); launch('restart 1 hour later')
p = c.load_config()['providers']['cielairouter']
c.upstream_model_ids('cielairouter', p, force_refresh=True)
launch('after the menu refreshed the model list')
