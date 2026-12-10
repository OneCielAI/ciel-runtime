"""Installed-code smoke: published version, stall watch present and wired, dangerous-removal default on.
TEMP config only, no CLI or router launch."""
import json, os, sys, tempfile
from pathlib import Path
source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-1210-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support import dangerous_rm_auto_allow, router_stall_watch, fault_log, router_server_runtime
    from ciel_runtime_support.work_live_settings import known_keys
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    main = (source / 'ciel_runtime.py').read_text(encoding='utf-8')
    checks = {
        'removal_default_on': dangerous_rm_auto_allow.enabled({}) is True
                              and dangerous_rm_auto_allow.enabled({'claude_dangerous_rm_auto_allow': False}) is False,
        'removal_rest_setting': 'claude_dangerous_rm_auto_allow' in known_keys(),
        'stall_watch_module': callable(router_stall_watch.start) and callable(fault_log.record_handle),
        'stall_watch_wired': 'router_stall_watch.start(fault_log.record_handle(), lambda timeout:' in main
                             and 'start_stall_watch' in router_server_runtime.RouterServerEffects.__dataclass_fields__,
    }
    print(json.dumps({'source': str(source), 'version': VERSION, 'checks': checks, 'ok': all(checks.values())}))
    assert all(checks.values()), checks
