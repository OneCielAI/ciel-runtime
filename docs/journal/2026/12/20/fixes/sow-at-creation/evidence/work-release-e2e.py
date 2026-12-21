"""Real serve/MCP socket checks using only temporary state and stub credentials.
usage: python -I -X utf8 work-release-e2e.py <runtime> <result.json>
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

runtime, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
root = Path(tempfile.mkdtemp(prefix='work-release-sockets-'))
workspace, config = root / 'workspace', root / 'config'
workspace.mkdir()
config.mkdir()
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
token = 'isolated-test-host-' + '0' * 64
(config / 'config.json').write_text(json.dumps({'work_mode': True,
    'work_parallel_host': {'token': token, 'capability_ready': True},
    'work_sow': {'dir': str(workspace / 'SOW')}}), encoding='utf-8')
env = {k:v for k,v in os.environ.items() if not k.startswith(('CIEL_RUNTIME_', 'ANTHROPIC_', 'CLAUDE'))}
env.update(CIEL_RUNTIME_CONFIG_DIR=str(config), CIEL_RUNTIME_TEST_ISOLATED='1',
           CIEL_RUNTIME_LAUNCH_CWD=str(workspace), CIEL_RUNTIME_ROUTER_WORKSPACE=str(workspace),
           CIEL_RUNTIME_ROUTER_PORT=str(port), PYTHONUTF8='1')
log = (root / 'router.txt').open('w', encoding='utf-8')
process = subprocess.Popen([sys.executable, '-X', 'utf8', str(runtime / 'ciel_runtime.py'), 'serve'],
    cwd=workspace, env=env, stdout=log, stderr=subprocess.STDOUT)
base = f'http://127.0.0.1:{port}'
results = {'temporary_state': str(root), 'checks': []}

def rpc(name, **args):
    args.setdefault('session_id', 'claude:work-release-e2e')
    req = urllib.request.Request(base + '/ca/mcp', method='POST',
        data=json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}}).encode(),
        headers={'Content-Type':'application/json','MCP-Protocol-Version':'2025-03-26'})
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.load(r)
    assert 'result' in payload, payload
    result = payload['result']
    text = '\n'.join(b.get('text','') for b in result.get('content',[]) if b.get('type')=='text')
    if not result.get('isError'):
        try:
            envelope = json.loads(text)
        except ValueError:
            envelope = {}
        page = envelope.get('paged') if isinstance(envelope, dict) else None
        if page:
            import hashlib
            chunks = []
            for part in range(page['parts']):
                error, raw = rpc('work_host_page', id=page['id'], part=part, _host={'token':token})
                assert not error, raw
                chunks.append(json.loads(raw)['text'])
            text = ''.join(chunks)
            assert hashlib.sha256(text.encode()).hexdigest()==page['id']
    return result.get('isError', False), text

def ok(name, **args):
    error, text = rpc(name, **args)
    assert not error, (name, text)
    return text

def state():
    return json.loads(ok('work_status', format='json', detail=True))

try:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + '/health', timeout=2) as r:
                results['health'] = json.load(r)
            break
        except OSError:
            if process.poll() is not None:
                raise AssertionError('router exited: ' + str(root))
            time.sleep(.3)
    else:
        raise AssertionError('router readiness timeout: ' + str(root))
    settings = json.loads(ok('work_live_settings', _host={'token':token}))
    results['settings_response'] = settings
    if 'settings' not in settings:
        print(json.dumps(settings), flush=True)
    row = next(r for r in settings['settings'] if r['key']=='work_sow_requirement')
    assert row['value']=='optional' and row['choices']==['optional','required'], row
    ok('work_plan_set', goal='optional goal', children=[{'title':'phase','children':[{'title':'a'},{'title':'b'}]}])
    results['checks'].append('default optional allows creation without SOW')
    ok('work_live_settings', key='work_sow_requirement', value='required', _host={'token':token})
    before = state()['version']
    error, text = rpc('work_plan_set', goal='must refuse')
    assert error and 'SOW required' in text, text
    assert state()['version']==before
    results['checks'].append('required rejects missing SOW atomically')
    ok('work_plan_set', goal='required goal', sow=str(workspace/'SOW'/'not-written.md'),
       children=[{'title':'required phase','sow':'phase.md','children':[{'title':'nested a','sow':'leaf.md'},{'title':'nested b'}]}])
    results['checks'].append('required creation accepts document reference without format/file gate')
    detail = json.loads(ok('work_status', format='json', root_id='n5', detail=True))
    # Find exact ids from full board via status targeted by named known sequential root.
    if not detail.get('nodes'):
        detail = state()
    nodes = {n['title']:n for n in detail.get('nodes',[])}
    assert nodes['required phase']['sow']['path']=='phase.md', detail
    assert nodes['nested a']['sow']['path']=='leaf.md', detail
    results['checks'].append('nested children SOW survives real MCP wire')
    ok('work_node_update', id=nodes['required goal']['id'], sow='updated.md')
    results['checks'].append('work_node_update still changes SOW after creation')
    ok('work_live_settings', key='work_sow_requirement', value='optional', _host={'token':token})
    # Existing first goal is still allowed to execute under either requirement.
    ok('work_execute', root_id='n1', user_confirmed=True)
    ok('work_node_update', id='n3', status='done', evidence='verified fixture a')
    ok('work_node_update', id='n4', status='done', evidence='verified fixture b')
    ok('work_node_update', id='n2', status='in_progress', progress='remaining phase QA not covered by children')
    ok('work_execute', root_id='n1', user_confirmed=True)
    ok('work_select', root_id='n1', user_requested=True)
    view = json.loads(ok('work_status', format='json', detail=True))
    assert view['continuation']['next']['id']=='n2', view
    assert view['continuation']['actionable']>0
    results['checks'].append('reopened non-leaf parent remains actionable and executable')
    results['ok'] = True
finally:
    process.terminate()
    try:
        process.wait(15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(5)
    log.close()
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print(json.dumps(results, ensure_ascii=False, indent=2))
