"""Installed-code smoke for the per-tool Work parallel schemas: TEMP config only, no CLI or router launch."""
import json
import os
from pathlib import Path
import sys
import tempfile

source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-schema-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support.work_mcp_tools import work_tool_schemas
    from ciel_runtime_support.work_parallel_schemas import TOOL_FIELDS
    assert VERSION == expected, (VERSION, expected)
    assert str(Path(c.__file__).resolve()).startswith(str(source)), c.__file__
    # The router's served list (work_mcp_tools adds session_id to every Work tool).
    served = {row['name']: row for row in work_tool_schemas()}
    for name, fields in TOOL_FIELDS.items():
        props = set(served[name]['inputSchema']['properties']) - {'session_id'}
        assert props == set(fields), (name, sorted(props))
    report = served['work_parallel_report']['inputSchema']['properties']
    assert report['event']['enum'] == ['question', 'completion', 'handoff'], report['event']
    assert report['artifact']['pattern'] == '^[0-9a-f]{64}$', report['artifact']
    work_bytes = sum(len(json.dumps(served[n], ensure_ascii=False).encode()) for n in TOOL_FIELDS)
    assert work_bytes < 11000, work_bytes
    review = served['work_parallel_item_review']['inputSchema']
    assert {'qa_verdicts', 'evidence_checked', 'rework'} <= set(review['properties'])
    assert 'decision_id' not in review['required']
    # The installed router message for a path artifact (no lease needed: refused before any write).
    text = (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8')
    assert 'completion artifact must be only the 64-character lowercase SHA-256 hex' in text
    print(json.dumps({'target': str(source), 'version': VERSION, 'per_tool_fields': True,
                      'work_parallel_bytes': work_bytes, 'report_contract': True, 'review_workflow_fields': True,
                      'artifact_message': True, 'fixture_only': True, 'native_cli_started': False}, ensure_ascii=False))
