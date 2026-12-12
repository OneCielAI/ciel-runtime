"""Before-fix probe on HEAD (caa4823 lineage): Grant's 8d973c70 / fb3a922b sequence.

Old report() takes {item_id, finding, evidence}; no prompts beyond HEAD's.
Prints what the old code does at each step. Scratch only.
"""
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

base = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(base))
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox  # noqa: E402
from ciel_runtime_support.work_mcp_tools import dispatch_work_tool  # noqa: E402
from ciel_runtime_support.work_plan_store import session_work_plan_store  # noqa: E402
from ciel_runtime_support import work_plan_tree as tree  # noqa: E402

IDENTITY = 'claude:before-fix'
HOST = {'token': 'x' * 40, 'agent_id': None}
root = Path(tempfile.mkdtemp(prefix='gate-before-'))
config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}


def call(name, args, host=HOST):
    out = dispatch_work_tool(1, name, {'session_id': IDENTITY, '_host': host, **args}, load_config=lambda: config,
                             state_dir=root, respond=lambda _i, text, error=False: {'text': text, 'error': error})
    return out


def ok(name, args, host=HOST):
    out = call(name, args, host)
    assert not out['error'], out
    return json.loads(out['text'])


def gate(**args):
    return ok('work_side_gate_check', args)


def poll(**extra):
    return gate(**{'operation': 'poll', 'idle': True, 'activity_epoch': 'a', 'fork_epoch': 'f', 'forks': [], **extra})


session_work_plan_store(root, IDENTITY).transaction(lambda doc: tree.set_plan(doc, {'title': 'F', 'children': [
    {'title': 'A', 'waiting_on': 'ci A'}, {'title': 'B', 'waiting_on': 'ci B'}]}, None))
with patch('time.time', return_value=1000):
    poll()
with patch('time.time', return_value=1600):
    poll()
    status = gate(operation='status')
    gate(operation='instructions', epoch=status['instruction_epoch'], text='read', expected_version=status['version'])
    ready = poll()
claimed = ok('work_side_claim', {'owner': 'actor'})['claim']
ids = [row['id'] for row in gate(operation='page', round_id=ready['round_id'])['items']]
import ciel_runtime_support.work_gate_cycle as cycle_module  # noqa: E402
extra = ({'source': 'fixture CI', 'checked_at': '2099-01-01T00:00:00Z', 'observed': 'failure'}
         if hasattr(cycle_module, 'PROVENANCE') else {})
gate(operation='report', round_id=ready['round_id'],
     entries=[{'item_id': i, 'finding': 'f', 'evidence': 'e', **extra} for i in ids])
print('finish:', gate(operation='finish', round_id=ready['round_id']))
with patch('time.time', return_value=2200):
    print('next round:', poll()['state'])
actor = {**HOST, 'receipt_id': claimed['receipt_id'], 'generation': claimed['generation']}
decision = {'action': 'answer', 'kind': 'info', 'ask_main': True, 'summary': 'checked 2 of 2', 'reply': 'still waiting'}
under = call('work_side_understanding', {'state': 'prepare', 'decision': decision,
                                          'understanding': 'Gate round report for main.'}, actor)
print('understanding error:', under['error'], under['text'][:160])
res = call('work_side_resolve', {'decision': decision}, actor)
print('resolve error:', res['error'], res['text'][:160])
print('report-page old round:', call('work_side_gate_check', {'operation': 'report-page',
                                                              'round_id': ready['round_id']})['text'][:120])
print('receipt stage:', SideIntakeInbox(root, IDENTITY)._load(ready['receipt_id'])['stage'])
print('main_notices offered:', ok('work_side_claim', {'owner': 'actor2'})['main_notices'])
