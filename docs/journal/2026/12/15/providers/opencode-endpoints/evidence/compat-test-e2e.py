"""Real CLI -> serve -> HTTP E2E, official catalog fixture, loopback-only wire.
Reuse of opencode-catalog-cli-e2e.py; no product/route patch, no real keys.
Run in the existing isolated Linux container, never against host HOME.
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request

SOURCE = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
assert sys.platform == 'linux', 'Linux isolation only'
root = Path(tempfile.mkdtemp(prefix='opencode-1215-e2e-'))
fixture_path = SOURCE / 'tests/fixtures/opencode-catalog-20261215.json'
fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
seen = []
results = {'success': False, 'scratch': str(root), 'fixture_sha256': hashlib.sha256(fixture_path.read_bytes()).hexdigest(), 'commands': [], 'routes': [], 'cards': []}
home = Path.home()
def home_hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None for p in (home/'.claude.json', home/'.claude/settings.json')}
before = home_hashes()

class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def send(self, payload, stream=False, events=()):
        body = (''.join('event: '+kind+'\ndata: '+json.dumps(value)+'\n\n' for kind, value in events) if stream else json.dumps(payload)).encode()
        self.send_response(200)
        self.send_header('content-type', 'text/event-stream' if stream else 'application/json')
        self.send_header('content-length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        seen.append({'method':'GET','path':self.path})
        self.send({'object':'list', 'data':fixture['go' if '/go/' in self.path else 'console']})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)))
        seen.append({'method':'POST','path':self.path,'body':body})
        model, stream = body.get('model'), body.get('stream', False)
        text = json.dumps(body.get('messages', []))
        tool = 'E2E_TOOL_CALL' in text and 'tool_result' not in text
        if self.path.endswith('/messages'):
            content = ([{'type':'tool_use','id':'toolu_fixture','name':'echo_fixture','input':{'value':'E2E_TOOL_CALL'}}] if tool else [{'type':'text','text':'STUB_OK'}])
            message = {'id':'msg_fixture','type':'message','role':'assistant','model':model,'content':content,'stop_reason':'tool_use' if tool else 'end_turn','stop_sequence':None,'usage':{'input_tokens':4,'output_tokens':2}}
            block = {'type':'tool_use','id':'toolu_fixture','name':'echo_fixture','input':{}} if tool else {'type':'text','text':''}
            events = [('message_start', {'type':'message_start','message':{**message,'content':[],'stop_reason':None,'usage':{'input_tokens':4,'output_tokens':0}}}), ('content_block_start', {'type':'content_block_start','index':0,'content_block':block}), ('content_block_delta', {'type':'content_block_delta','index':0,'delta':{'type':'input_json_delta','partial_json':'{"value":"E2E_TOOL_CALL"}'} if tool else {'type':'text_delta','text':'STUB_OK'}}), ('content_block_stop', {'type':'content_block_stop','index':0}), ('message_delta', {'type':'message_delta','delta':{'stop_reason':message['stop_reason'],'stop_sequence':None},'usage':{'output_tokens':2}}), ('message_stop', {'type':'message_stop'})]
            self.send(message, stream, events)
        elif self.path.endswith('/responses'):
            item = {'id':'msg_fixture','type':'message','status':'completed','role':'assistant','content':[{'type':'output_text','text':'STUB_OK','annotations':[]}]}
            payload = {'id':'resp_fixture','object':'response','status':'completed','model':model,'output':[item],'usage':{'input_tokens':4,'output_tokens':2,'total_tokens':6}}
            events = [('response.created', {'type':'response.created','response':{**payload,'status':'in_progress','output':[]}}), ('response.output_item.added', {'type':'response.output_item.added','output_index':0,'item':{**item,'status':'in_progress','content':[]}}), ('response.content_part.added', {'type':'response.content_part.added','item_id':'msg_fixture','output_index':0,'content_index':0,'part':{'type':'output_text','text':'','annotations':[]}}), ('response.output_text.delta', {'type':'response.output_text.delta','item_id':'msg_fixture','output_index':0,'content_index':0,'delta':'STUB_OK'}), ('response.output_text.done', {'type':'response.output_text.done','item_id':'msg_fixture','output_index':0,'content_index':0,'text':'STUB_OK'}), ('response.output_item.done', {'type':'response.output_item.done','output_index':0,'item':item}), ('response.completed', {'type':'response.completed','response':payload})]
            self.send(payload, stream, events)
        else:
            payload = {'id':'chat_fixture','object':'chat.completion','model':model,'choices':[{'index':0,'message':{'role':'assistant','content':'STUB_OK'},'finish_reason':'stop'}],'usage':{'prompt_tokens':4,'completion_tokens':2,'total_tokens':6}}
            if stream:
                chunks = [{'id':'chat_fixture','object':'chat.completion.chunk','model':model,'choices':[{'index':0,'delta':{'role':'assistant','content':'STUB_OK'},'finish_reason':None}]}, {'id':'chat_fixture','object':'chat.completion.chunk','model':model,'choices':[{'index':0,'delta':{},'finish_reason':'stop'}],'usage':payload['usage']}]
                raw = (''.join('data: '+json.dumps(chunk)+'\n\n' for chunk in chunks)+'data: [DONE]\n\n').encode()
                self.send_response(200); self.send_header('content-type','text/event-stream'); self.send_header('content-length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            else:
                self.send(payload)

server = ThreadingHTTPServer(('127.0.0.1',0), Stub)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{server.server_port}'
hook = root/'hook'; hook.mkdir()
# Hook only the HTTP transport seam. Product provider routing sees the genuine
# configured official origin. No DNS/hosts changes and all nonloopback socket
# connects are rejected, including a transport path not covered by the mapping.
(hook/'sitecustomize.py').write_text('''import os, socket, urllib.request, urllib.parse
_original_open = urllib.request.OpenerDirector.open
def _isolated_open(self, fullurl, data=None, timeout=socket._GLOBAL_DEFAULT_TIMEOUT):
    url = fullurl.full_url if isinstance(fullurl, urllib.request.Request) else fullurl
    origin = urllib.parse.urlsplit(url)
    if origin.hostname == 'opencode.ai' and origin.scheme == 'https':
        target = os.environ['E2E_LOOPBACK'] + origin.path + ('?' + origin.query if origin.query else '')
        with open(os.environ['E2E_TRANSPORT_LOG'], 'a') as evidence:
            evidence.write(url + ' -> ' + target + '\\n')
        fullurl = urllib.request.Request(target, data=fullurl.data, headers=dict(fullurl.header_items()), method=fullurl.get_method()) if isinstance(fullurl, urllib.request.Request) else target
    elif origin.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise RuntimeError('E2E blocked external HTTP destination ' + str(origin.hostname))
    return _original_open(self, fullurl, data, timeout)
urllib.request.OpenerDirector.open = _isolated_open
_connect = socket.socket.connect
def _loopback_connect(self, address):
    if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost'):
        raise RuntimeError('E2E blocked external socket destination ' + str(address))
    return _connect(self, address)
socket.socket.connect = _loopback_connect
''', encoding='utf-8')
env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_', 'GEMINI_', 'GOOGLE_', 'OPENCODE_', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'))}
isolated_home=root/'home'; isolated_home.mkdir()
env.update(CIEL_RUNTIME_TEST_ISOLATED='1', PYTHONIOENCODING='utf-8', HOME=str(isolated_home), USERPROFILE=str(isolated_home), PYTHONPATH=str(hook), E2E_LOOPBACK=base, E2E_TRANSPORT_LOG=str(OUT/'transport-map.log'), NO_PROXY='*')

def cli(cfg, *args):
    done = subprocess.run([sys.executable,str(SOURCE/'ciel_runtime.py'),'cli',*args], env=dict(env,CIEL_RUNTIME_CONFIG_DIR=str(cfg)),cwd=root,capture_output=True,text=True,encoding='utf-8',timeout=90)
    results['commands'].append({'args':args,'exit':done.returncode,'stdout':done.stdout,'stderr':done.stderr})
    assert done.returncode == 0, results['commands'][-1]
    return done.stdout

def request(port, payload):
    req=urllib.request.Request(f'http://127.0.0.1:{port}/v1/messages',data=json.dumps(payload).encode(),headers={'content-type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=45) as reply:
            return reply.read().decode()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'HTTP {error.code}: {error.read().decode()}') from error

def wire_checks(model, sent, row, configured_effort):
    cap=row['limit']['output']
    actual=next((sent[k] for k in ('max_tokens','max_completion_tokens','max_output_tokens') if k in sent),None)
    assert isinstance(actual,int) and actual <= cap, sent
    for key in ('temperature','top_p','top_k'):
        if row['capabilities'].get(key) is False:
            assert key not in sent, (model,key,sent)
    if model=='step-5':
        # 2026-12-15 card: low/medium/high/xhigh/max; the configured medium is sent as-is.
        assert sent.get('reasoning_effort')=='medium', sent
    return actual

try:
    # Real `ciel_runtime.py test 30 quick` compatibility command: Console native
    # Messages model and router-translated chat model, plus a Go chat model.
    for provider, model, expect in [('opencode','claude-haiku-5-5','/inference/anthropic/v1/messages'),
                                    ('opencode','kimi-k3','/inference/openai/v1/chat/completions'),
                                    ('opencode-go','kimi-k3','/inference/go/openai/v1/chat/completions')]:
        cfg=root/(provider+'-'+model+'-test'); cfg.mkdir()
        base='https://opencode.ai/inference'+('/go' if provider=='opencode-go' else '')
        (cfg/'config.json').write_text(json.dumps({'language':'en','current_provider':provider,'work_mode':False,'providers':{provider:{'base_url':base,'api_key':'fixture-no-real-key','current_model':model,'custom_models':[model],'ip_family':'ipv4','preflight_prompt_compaction':False}}}),encoding='utf-8')
        with socket.socket() as sock: sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
        start=len(seen)
        done=subprocess.run([sys.executable,str(SOURCE/'ciel_runtime.py'),'test','30','quick'],env=dict(env,CIEL_RUNTIME_CONFIG_DIR=str(cfg),CIEL_RUNTIME_ROUTER_PORT=str(port)),cwd=root,capture_output=True,text=True,encoding='utf-8',timeout=180)
        posts=[r['path'] for r in seen[start:] if r['method']=='POST']
        results['commands'].append({'args':['test','30','quick'],'provider':provider,'model':model,'exit':done.returncode,'stdout':done.stdout,'stderr':done.stderr[-3000:],'upstream_posts':posts})
        assert done.returncode==0 and 'Compatibility: OK' in done.stdout, results['commands'][-1]
        assert posts and all(p in ('/inference/anthropic/v1/messages','/inference/openai/v1/chat/completions','/inference/go/anthropic/v1/messages','/inference/go/openai/v1/chat/completions') for p in posts), posts
        assert expect in posts, (expect, posts)
        assert not any(p in ('/inference/v1/messages','/inference/v1/chat/completions','/inference/go/v1/messages','/inference/go/v1/chat/completions') for p in posts), posts
        subprocess.run([sys.executable,str(SOURCE/'ciel_runtime.py'),'stop'],env=dict(env,CIEL_RUNTIME_CONFIG_DIR=str(cfg),CIEL_RUNTIME_ROUTER_PORT=str(port)),cwd=root,capture_output=True,timeout=60)
    results['home_unchanged']=before==home_hashes()
    assert results['home_unchanged']
    results['success']=True
except BaseException:
    results['failure']=traceback.format_exc()
    raise
finally:
    server.shutdown();server.server_close()
    results['stub_requests']=[{k:v for k,v in r.items() if k!='body'} for r in seen]
    (OUT/'compat-test-e2e.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'success':results['success'],'home_unchanged':results.get('home_unchanged'),'runs':[(c['provider'],c['model'],c['exit'],sorted(set(c['upstream_posts']))) for c in results['commands']]},indent=2))
