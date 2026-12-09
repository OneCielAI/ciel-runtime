"""Installed-code smoke for the 12-09 gate checker: TEMP config only, no CLI or router launch."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-1209-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support import work_plan_tree as tree
    from ciel_runtime_support.work_mcp_tools import dispatch_work_tool, work_tool_schemas as work_schemas
    from ciel_runtime_support.work_plan_store import session_work_plan_store
    from ciel_runtime_support.work_live_settings import known_keys
    from ciel_runtime_support.work_workflow_prompts import mod_overrides
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    # The installer copies over and never deletes, so an older install keeps the
    # retired module files; no installed source of this version references them.
    retired = ('work_turn_investigation', 'work_silent_forks')
    leftovers = sorted(name for name in retired if importlib.util.find_spec('ciel_runtime_support.' + name))
    support = source / 'ciel_runtime_support'
    for path in [*support.glob('*.py'), *support.glob('claude_mods/*/hooks/*.js'), source / 'ciel_runtime.py']:
        if path.stem in retired:
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        assert not any(name in text for name in retired), path
    names = {row['name'] for row in work_schemas()}
    assert 'work_side_gate_check' in names and 'work_side_investigation' not in names, names
    keys = set(known_keys())
    assert {'work_gate_check_minutes', 'work_gate_check_enabled', 'work_gate_check_run'} <= keys
    assert not {'work_workflow_delegate_pending', 'work_workflow_delegate_minutes',
                'work_turn_investigation_scopes'} & keys
    state = Path(root) / 'state'
    assert 'gate_idle_instructions' in mod_overrides(state)['texts']
    # The router's gate checker on a TEMP store: observe, ask, store, round, report.
    identity = 'claude:installed-smoke'
    config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}

    def call(**args):
        out = dispatch_work_tool(1, 'work_side_gate_check',
                                 {'session_id': identity, '_host': {'token': 'x' * 40, 'agent_id': None}, **args},
                                 load_config=lambda: config, state_dir=state,
                                 respond=lambda _id, text, error=False: {'text': text, 'error': error})
        assert not out['error'], out
        return json.loads(out['text'])

    session_work_plan_store(state, identity).transaction(lambda doc: tree.set_plan(doc, {
        'title': 'Smoke', 'children': [{'title': 'Ready'}, {'title': 'Waiting', 'waiting_on': 'CI'}]}, None))
    poll = dict(operation='poll', idle=True, activity_epoch='a', fork_epoch='f', forks=[])
    with patch('time.time', return_value=1000):
        assert call(**poll)['state'] == 'not_idle_long_enough'
    with patch('time.time', return_value=1600):
        assert call(**poll)['state'] == 'instructions_required'
        status = call(operation='status')
        assert status['instruction_epoch'] == 0, status
        assert call(operation='instructions', epoch=status['instruction_epoch'], text='check CI',
                    expected_version=status['version'])['stored'] is True
        ready = call(**poll)
        assert (ready['state'], ready['queued'], ready['trigger']) == ('ready', True, 'idle'), ready
        item = call(operation='page', round_id=ready['round_id'])['items'][0]
        call(operation='report', round_id=ready['round_id'],
             entries=[{'item_id': item['id'], 'finding': 'unmet', 'evidence': 'smoke'}])
        assert call(operation='finish', round_id=ready['round_id'])['coverage_complete'] is True
    with patch('time.time', return_value=2200):
        assert call(**poll)['state'] == 'ready'
    # The installed mod: turn-end trigger and the gate plugin's actor bridge; no 60 s gate tick.
    register = (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
    assert 'async function armGate(' in register and 'GATE_ACTOR_OPERATIONS.has(e.operation)) return next(e)' in register
    for retired in ('scheduleGateCheck', 'gateHostRound', 'workflowDelegate', 'turn_investigation'):
        assert retired not in register, retired
    print(json.dumps({'target': str(source), 'version': VERSION, 'retired_modules_unreferenced': True,
                      'retired_files_left_by_copy_install': leftovers,
                      'gate_round_flow': True, 'status_epoch': True, 'actor_bridge': True,
                      'fixture_only': True, 'native_cli_started': False}, ensure_ascii=False))
