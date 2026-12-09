"""Installed-code smoke for 78d4fd7 (no console row per fork round; owned reports consumed at agent.report).

TEMP config only, no CLI or router launch. It checks that the installed tree is
the published version and that the installed ciel-work mod carries the change:
the native fork count goes to the debug log, owned reports are consumed through
the agent.* glob, and side-intake exports ownedSideAgent. The previous release's
markers (compact re-arm, restart revival) must still be present.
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
with tempfile.TemporaryDirectory(prefix='installed-1209c-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    hooks = source / 'ciel_runtime_support/claude_mods/ciel-work/hooks'
    mod = (hooks / 'register.js').read_text(encoding='utf-8')
    side = (hooks / 'side-intake.js').read_text(encoding='utf-8')
    checks = {
        'count_to_debug': "$.ui.log('Work forks confirmed by native agent list: ' + confirmed, { to: 'debug' })" in mod,
        'no_transcript_count_row': "if (!first || confirmed > 0) $.ui.log('Work forks confirmed" not in mod,
        'agent_glob_hook': "on('agent.*', async ($, e, next) => {" in mod and "next.event === 'agent.report'" in mod,
        'plain_agent_report_absent': "on('agent.report'" not in mod,
        'owned_work_consumed': "Owned Work report retained outside main conversation" in mod,
        'side_export': 'export function ownedSideAgent(agentId)' in side,
        'previous_release_kept': ('async function parallelReviveOrphans' in mod
                                  and "if (compact.lifecycle === starts && !working) void armGate($)" in mod),
    }
    print(json.dumps({'source': str(source), 'version': VERSION, 'checks': checks, 'ok': all(checks.values())}))
    assert all(checks.values()), checks
