"""Installed-code smoke for the gate restart fix (Ganti 2026-12-09).

TEMP config only, no CLI or router launch. It checks that the installed tree is
the published version, that its router advertises gate_resume and that its gate
cycle continues a stored-instruction cycle across a host restart (host_start)
without asking main again, while a session-start check (resume) never asks main.
The installed ciel-work mod must send host_start once per conversation and arm
the resume check at session start. The previous release's markers must remain.
"""
import json
import os
from pathlib import Path
import sys
import tempfile

source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-1209d-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support.work_gate_cycle import GateCycle
    from ciel_runtime_support.work_parallel_projection import PARALLEL_CAPABILITIES
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    board = {'nodes': [{'id': 'n1', 'status': 'blocked'}]}
    cycle = GateCycle(Path(root) / 'state', 'claude:installed-smoke')

    def poll(now, **kw):
        args = dict(now=now, activity_epoch='5', fork_epoch='3', main_idle=True, forks=[])
        args.update(kw)
        return cycle.poll(board, **args)
    poll(0)
    asked = poll(600)
    cycle.instructions(epoch=0, text='smoke', expected_version=asked['version'])
    first = poll(601)
    cycle.report(round_id=first['round_id'], entries=[{'item_id': 'n1', 'finding': 'f', 'evidence': 'e'}])
    cycle.finish(round_id=first['round_id'])
    restarted = poll(700, activity_epoch='1', fork_epoch='0', host_start=True, resume=True)
    again = poll(1301, activity_epoch='1', fork_epoch='0', resume=True)
    fresh = GateCycle(Path(root) / 'state', 'claude:installed-smoke-2')
    fresh.poll(board, now=0, activity_epoch='1', fork_epoch='0', main_idle=True, forks=[], host_start=True, resume=True)
    resumed = fresh.poll(board, now=600, activity_epoch='1', fork_epoch='0', main_idle=True, forks=[], resume=True)
    hooks = source / 'ciel_runtime_support/claude_mods/ciel-work/hooks'
    mod = (hooks / 'register.js').read_text(encoding='utf-8')
    checks = {
        'capability': 'gate_resume' in PARALLEL_CAPABILITIES,
        'restart_keeps_instructions': (first['state'], restarted['state'], again['state'], again['instruction_epoch'])
                                      == ('ready', 'not_idle_long_enough', 'ready', 0),
        'resume_never_asks': resumed['state'] == 'resume_without_instructions'
                             and fresh.status()['instructions_requested'] is None,
        'mod_host_start_once': 'const gateHostStarted = new Set()' in mod and '{ host_start:true }' in mod,
        'mod_resume_arm': mod.count('void armGate($, { resume:true }).catch(() => {})') == 2,
        'mod_resume_status_first': 'if (row.resume && !row.established) {' in mod
                                   and 'if (!row.resume) void parallelObserveNative($, native)' in mod,
        'previous_release_kept': ("$.ui.log('Work forks confirmed by native agent list: ' + confirmed, { to: 'debug' })" in mod
                                  and "on('agent.*', async ($, e, next) => {" in mod
                                  and "if (compact.lifecycle === starts && !working) void armGate($)" in mod),
    }
    print(json.dumps({'source': str(source), 'version': VERSION, 'checks': checks, 'ok': all(checks.values())}))
    assert all(checks.values()), checks
