"""Installed-code smoke for 5e23924 (report bind wait, gate compact re-arm, restart revival).

TEMP config only, no CLI or router launch. It runs the installed store code on a
temporary ledger: a swept running fork is revivable, fences its item, revives on
the same lease with a new capability, and a report on an unbound reservation
waits for a bind that a second thread lands.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-1209b-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support import work_parallel_mcp as m
    from ciel_runtime_support import work_parallel_orphan_sweep as sweep_module
    from ciel_runtime_support.work_parallel import (SWEEP_RESUMABLE_PROOF, WorkParallelError, WorkParallelStore,
                                                    hash_worker_token, restart_revivable, worker_token_matches)
    from ciel_runtime_support.work_parallel_projection import PARALLEL_CAPABILITIES
    from ciel_runtime_support.work_workflow_prompts import DEFAULTS
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    assert 'restart_revival' in PARALLEL_CAPABILITIES
    assert {'worker_report_bind_pending', 'mod_restart_revival'} <= set(DEFAULTS)
    mod = (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
    assert 'async function parallelReviveOrphans' in mod
    assert "if (compact.lifecycle === starts && !working) void armGate($)" in mod
    generated = (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js').read_text(encoding='utf-8')
    assert '"mod_restart_revival"' in generated

    store = WorkParallelStore(Path(root) / 'work-parallel.json')
    store.configure({'paused': False}, capability_ready=True, expected_version=0)
    def row(item):
        return dict(item_id=item, priority='P2', created_at=10, approved=True, focused=True,
                    dependencies_done=True, plan_version=7, usage=.05, role='worker', mode='fork')
    _, swept = store.reserve([row('n1')], scope='claude:s', now=100, dispatch_name='work-auto-n1',
                             owner={'session_pid': 11, 'identity': 'birth-11'}, report_hash='a' * 64,
                             expected_version=store.read()['version'])
    store.bind(swept, 'agent-1', agent_name='work-auto-n1', expected_version=store.read()['version'])
    m_identity = m.process_identity
    m.process_identity = lambda pid: ''
    try:
        released = sweep_module.sweep(store, set(), m._orphan_preview)['released']
    finally:
        m.process_identity = m_identity
    d = store.read()
    assert [r['lease_id'] for r in released] == [swept], released
    assert d['leases'][swept]['terminal']['proof'] == SWEEP_RESUMABLE_PROOF
    assert restart_revivable(d, d['leases'][swept])
    try:
        store.reserve([row('n1')], scope='claude:s', now=200, dispatch_name='work-auto-n1-b',
                      expected_version=store.read()['version'])
        raise AssertionError('a revivable fork must fence its item')
    except WorkParallelError:
        pass
    store.revive_orphaned(swept, owner=None, report_hash=hash_worker_token('new-token'),
                          expected_version=store.read()['version'])
    lease = store.read()['leases'][swept]
    assert (lease['state'], lease['slot'], lease['host_id']) == ('running', True, 'agent-1'), lease
    assert worker_token_matches(lease, 'new-token')

    _, unbound = store.reserve([row('n2')], scope='claude:s', now=300, dispatch_name='work-auto-n2',
                               report_hash=hash_worker_token('t2'), expected_version=store.read()['version'])
    def bind_later():
        time.sleep(0.4)
        store.bind(unbound, 'agent-2', agent_name='work-auto-n2', expected_version=store.read()['version'])
    waited = []
    class Board:
        def read(self):
            return {'version': 7, 'nodes': [{'id': 'n2', 'parent_id': None, 'title': 'n2', 'status': 'pending'}]}
    binder = threading.Thread(target=bind_later)
    m_ledger = m.ledger
    m.ledger = lambda: store
    try:
        binder.start()
        try:
            m.report({'lease_id': unbound, 'worker_token': 't2', 'event': 'result', 'plan_version': 7,
                      'artifact': 'b' * 64, 'evidence': 'smoke'}, Board(), {},
                     on_bind_wait=lambda *r: waited.append(r))
        except WorkParallelError as error:
            # The smoke board has no plan to complete; the wait itself is what is checked.
            if 'not bound yet' in str(error) or 'invalid or revoked' in str(error):
                raise
        finally:
            binder.join()
    finally:
        m.ledger = m_ledger
    assert waited and waited[0][2] is True and waited[0][1] >= 0.3, waited
    print(json.dumps({'target': str(source), 'version': VERSION, 'restart_revival': True,
                      'swept_fork_fenced_and_revived': True, 'report_waited_for_bind_ms': int(waited[0][1] * 1000),
                      'gate_compact_rearm_in_mod': True, 'managed_texts': True, 'fixture_only': True,
                      'native_cli_started': False}, ensure_ascii=False))
