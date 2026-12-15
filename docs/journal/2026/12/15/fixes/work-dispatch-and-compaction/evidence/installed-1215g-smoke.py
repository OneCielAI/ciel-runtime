"""Installed-code smoke: published version, per-session slot limits, per-workspace fork ledger split,
stall watch present and wired, dangerous-removal default on, P3 default and start delay,
fork model quota fallback wired, fork start trace recorded at dispatch/bind/release.
Adds the 2026-12-14 router IO release: queued router.log writer, request
errors logged without source reads, supervisor surviving a failed check, and
a live ThreadingHTTPServer that answers while the installed writer is held.
Adds the CLI-version status bar release: the installed statusline prints the
Claude Code version, the Codex adapter appends codex-version, the AGY adapter
adds a session-only status line whose installed command prints the version.
Adds the Ciel Runtime version in the Claude/AGY/Codex status bars, the gate checker fix\n(a checker awaiting its correction is not read as ended)\nand the gone-owner restart recovery retry.
TEMP config only, no CLI or router launch."""
import json, os, sys, tempfile
from pathlib import Path
source, expected = Path(sys.argv[1]).resolve(), sys.argv[2]
for key in list(os.environ):
    if key.upper().startswith(('CIEL_RUNTIME_', 'CLAUDE', 'ANTHROPIC_', 'OPENAI_', 'CODEX_')):
        os.environ.pop(key)
with tempfile.TemporaryDirectory(prefix='installed-1214c-smoke-') as root:
    os.environ.update(CIEL_RUNTIME_CONFIG_DIR=root, CIEL_RUNTIME_TEST_ISOLATED='1')
    sys.path.insert(0, str(source))
    import ciel_runtime as c
    from ciel_runtime_support.runtime_constants import VERSION
    from ciel_runtime_support import dangerous_rm_auto_allow, router_stall_watch, fault_log, router_server_runtime
    from ciel_runtime_support.work_live_settings import known_keys
    import inspect
    from ciel_runtime_support import work_ledger_location, work_parallel, work_ledger_runtime
    from ciel_runtime_support.work_parallel_mcp import ledger as mcp_ledger
    from ciel_runtime_support import work_plan_tree, work_fork_start_delay
    from ciel_runtime_support.work_parallel_mcp import _with_start_delay
    from ciel_runtime_support import fork_model_quota, work_fork_start_trace, work_plan_store, work_session_lineage, claude_router
    import ciel_runtime_support.work_parallel_mcp as wpm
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
        'slot_scope_param': 'scope' in inspect.signature(work_parallel.active_by_priority).parameters,
        'ledger_split_module': callable(work_ledger_location.split_from_device) and callable(work_ledger_location.ledger_path),
        'ledger_split_wired': 'split_from_device(config_dir, log=router_log)' in inspect.getsource(work_ledger_runtime.migrate_on_start)
                              and 'ledger_path()' in inspect.getsource(mcp_ledger),
        'unranked_runs_p3': work_plan_tree.effective_priority('') == 'P3',
        'start_delay_defaults': work_fork_start_delay.delays({}) == {'P0': 0, 'P1': 60, 'P2': 180, 'P3': 300, 'P4': 420, 'P5': 540},
        'start_delay_settings': set(work_fork_start_delay.KEYS) <= set(known_keys()),
        'start_delay_in_reservation': _with_start_delay({}, {'priority': 'P3'})['start_delay_seconds'] == 300,
        'quota_notice_parsed': fork_model_quota.notice_reset_seconds('\u26a0 Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 76h11m15s.') == 76*3600+11*60+15,
        'quota_screen_wired': 'fork_model_quota.screened_open(' in inspect.getsource(claude_router) and 'fallback_scope=lambda: request_scope(final_config, provider)' in inspect.getsource(claude_router),
        'trace_host_fact_store': 'host_fact' in inspect.signature(work_plan_store.WorkPlanStore.transaction).parameters
                                 and 'host_fact' in inspect.signature(work_session_lineage.WorkSessionStore.transaction).parameters,
        'trace_wired': all(x in inspect.getsource(wpm) for x in ('record_dispatch(board_store', 'record_start(board_store', 'record_release(board_store')),
        'trace_web_panel': 'function forkStartsBox(node)' in (source / 'ciel_runtime_support/work_web_ui.py').read_text(encoding='utf-8'),
        'split_key_private_copy': callable(getattr(work_ledger_location, '_copy_p0_key', None))
                                  and '_repair_split_p0_key_acl(config, workspace, log=log)' in inspect.getsource(work_ledger_location.split_from_device),
        'gate_recheck_prompt': 'gate_idle_recheck' in __import__('ciel_runtime_support.work_workflow_prompts', fromlist=['DEFAULTS']).DEFAULTS
                               and "effective(root, 'gate_idle_recheck')" in (source / 'ciel_runtime_support/work_gate_report_delivery.py').read_text(encoding='utf-8'),
        'gate_refusal_reasons': "_inactive" in (source / 'ciel_runtime_support/work_gate_cycle.py').read_text(encoding='utf-8')
                                and 'function refusal(' in (source / 'ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js').read_text(encoding='utf-8'),
        'review_decided_cache': 'acceptCommittedReview' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
                                and 'DECIDED_REVIEW_STATES' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'total_limit_setting': (source / 'ciel_runtime_support/work_parallel_total.py').is_file()
                               and 'work_parallel_total' in (source / 'ciel_runtime_support/work_live_settings.py').read_text(encoding='utf-8')
                               and 'total_limit=' in (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8'),
        'mod_holds_start_delay': 'scheduleDelayedLaunch' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'main_edit_refusal_removed': 'mod_main_delegates' not in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
                                     and 'mod_main_delegates' not in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js').read_text(encoding='utf-8')
                                     and 'work_workflow_main_delegates' not in known_keys(),
        'delayed_slot_preemption': 'preemptible' in inspect.signature(work_parallel.WorkParallelStore.reserve).parameters
                                   and callable(getattr(work_parallel, '_preemption_victim', None))
                                   and 'withDelayedLaunchLock' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'parked_fork_end_notice': 'parallelNoticeEndedParked' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
                                  and 'mod_parked_fork_ended' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js').read_text(encoding='utf-8')
                                  and 'parked_wait' in (source / 'ciel_runtime_support/work_parallel_projection.py').read_text(encoding='utf-8'),
        'main_role_and_review_checks': 'mod_review_checks' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js').read_text(encoding='utf-8')
                                       and '대기(hold)·차단(blocked) 아이템의 차단을 해결' in (source / 'ciel_runtime_support/work_texts.py').read_text(encoding='utf-8'),
        'gate_checker_main_tools': 'fork.checker && !work' in (source / 'ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js').read_text(encoding='utf-8'),
        # 2026-12-11 (selected 1/2/3, Prody adoption, Poseidon dispatch race).
        'gate_report_delivery': (source / 'ciel_runtime_support/work_gate_report_delivery.py').is_file()
                                and {'gate_idle_report_lead', 'gate_idle_partial'} <= set(__import__('ciel_runtime_support.work_workflow_prompts', fromlist=['DEFAULTS']).DEFAULTS),
        'gate_provenance': "PROVENANCE = ('source', 'checked_at', 'observed')" in (source / 'ciel_runtime_support/work_gate_cycle.py').read_text(encoding='utf-8'),
        'typed_wait_checks': callable(getattr(__import__('ciel_runtime_support.work_wait_checks', fromlist=['evaluate_waits']), 'evaluate_waits', None))
                             and 'wait_check' in __import__('ciel_runtime_support.work_parallel_projection', fromlist=['PARALLEL_CAPABILITIES']).PARALLEL_CAPABILITIES,
        'side_hint_keeps_check': "'condition','lookup','prompt','check'" in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/side-intake.js').read_text(encoding='utf-8'),
        'prody_failed_fork_salvage': 'nonretryableFailure' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'dispatch_already_assigned': "dispatch:'already_assigned'" in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        # 2026-12-14 Work delivery release.
        'question_evidence_fallback': 'evidence = detail.get("question")' in (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8'),
        'removed_item_question_kept': 'wait_warning' in (source / 'ciel_runtime_support/work_parallel_question.py').read_text(encoding='utf-8'),
        'unapproved_question_reaches_main': 'resume_approved:lease.resume_approved' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8')
                                            and 'lease.resume_approved === false ||' not in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'resume_permission_text': 'If resume_approved is false' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/texts.generated.js').read_text(encoding='utf-8'),
        'usable_holds_only': __import__('ciel_runtime_support.work_wait_schedule', fromlist=['held_out']).held_out(
                                 [{'item_id': 'n9', 'priority': 'P3'}], {'P1': 1, 'P2': 1},
                                 dict(P1=1, P2=0, P3=0, P4=0, P5=0), dict(P1=1, P2=0, P3=1, P4=1, P5=1), 2)
                             == ([{'item_id': 'n9', 'priority': 'P3'}], []),
        'question_native_rerun': 'kind == "question" or run["native_status"]' in (source / 'ciel_runtime_support/work_parallel_receipts.py').read_text(encoding='utf-8'),
        'parked_recovery_reconcile': 'activity_verified:false' in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        'gate_texts_bridge': "'work_side_texts'].map" in (source / 'ciel_runtime_support/claude_mods/ciel-work-gate/hooks/register.js').read_text(encoding='utf-8')
                             and "FORK_GATE_PLUGIN && e.tool === PREFIX+'work_side_texts'" in (source / 'ciel_runtime_support/claude_mods/ciel-work/hooks/register.js').read_text(encoding='utf-8'),
        # 2026-12-14 theta publish unblock (57e736f) and the stranded/gate release it carries.
        'orphan_check_sidecar_first': 'stranded sidecar decides first' in (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8')
                                      and '_retire_orphaned_stranded_lease' in (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8'),
        'gate_auto_checked_waits': 'auto_wait_checks' in (source / 'ciel_runtime_support/work_gate_cycle.py').read_text(encoding='utf-8')
                                   and 'AUTO_CHECK_KINDS' in (source / 'ciel_runtime_support/work_gate_cycle.py').read_text(encoding='utf-8'),
        'projection_staging': '.preparing-' in (source / 'ciel_runtime_support/workspace_mcp.py').read_text(encoding='utf-8')
                              and 'abandoned_prepare' in (source / 'ciel_runtime_support/workspace_mcp.py').read_text(encoding='utf-8'),
        # 2026-12-14 router IO release.
        'router_log_queue_wired': '_ROUTER_LOG_DISPATCHER.start()' in main and '_ROUTER_LOG_DISPATCHER.flush()' in main
                                  and '_ROUTER_LOG_DISPATCHER.write(RouterFileLogger(' in main,
        'request_errors_to_router_log': 'logging_request_errors(ThreadingHTTPServer, router_log)' in main
                                        and callable(getattr(router_server_runtime, 'request_error_line', None)),
        'supervisor_survives_check_failure': 'router_lifetime_supervisor_check_failed'
                                             in (source / 'ciel_runtime_support/router_client_lifecycle.py').read_text(encoding='utf-8'),
    }
    import threading, urllib.request
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from ciel_runtime_support.runtime_logging import RouterLogDispatcher
    held, release, written = threading.Event(), threading.Event(), []

    class HeldSink:
        levels = type('Levels', (), {'cached_allows': staticmethod(lambda _t: True)})()

        def write(self, level, message, *, timestamp=None):
            held.set()
            release.wait(10)
            written.append(message)

    dispatcher, sink = RouterLogDispatcher(), HeldSink()
    dispatcher.start()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            dispatcher.write(sink, 'INFO', fmt % args)

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'ok')

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        dispatcher.write(sink, 'INFO', 'first')
        held.wait(2)
        answers = []
        for _ in range(5):
            with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/', timeout=3) as r:
                answers.append(r.read())
        checks['http_answers_while_log_writer_held'] = answers == [b'ok'] * 5 and written == []
        release.set()
        checks['held_lines_written_after_release'] = dispatcher.flush(5) and len(written) == 6
    finally:
        release.set()
        server.shutdown()
        server.server_close()
    import subprocess
    from ciel_runtime_support import cli_version_status, codex_runtime_statusline, codex_runtime_statusline_launch
    from ciel_runtime_support.architecture import LaunchSpec, ProviderConfig, RuntimeConfig
    from ciel_runtime_support.runtime_adapters import AgyRuntimeAdapter
    from ciel_runtime_support.statusline_script import STATUSLINE_SCRIPT
    probe = Path(root) / 'statusline.py'
    probe.write_text(STATUSLINE_SCRIPT, encoding='utf-8')
    env_no_ciel = {**os.environ, 'CIEL_RUNTIME_STATUSLINE_ANSI': '0'}
    line = subprocess.run([sys.executable, str(probe)], input=json.dumps({'model': {'display_name': 'm'}, 'version': '2.1.347'}),
                          text=True, capture_output=True, timeout=30, env=env_no_ciel)
    checks['claude_statusline_runtime_version'] = line.stdout.strip() == 'ciel-runtime ' + VERSION
    provider = ProviderConfig(name='t', base_url='http://127.0.0.1:9', model='m')
    codex_args = codex_runtime_statusline_launch.codex_runtime_statusline_args([], '0.177.4', {'CODEX_HOME': str(Path(root) / 'codex-home')})
    tree = json.loads(codex_runtime_statusline.respond('resources/read', {'uri': codex_runtime_statusline.RESOURCE_URI,
        '_meta': {codex_runtime_statusline.STATE_META_KEY: {'thread': {'model': {'display_name': 'm'}}}}})['contents'][0]['text'])
    checks['codex_runtime_statusline'] = ('tui.status_line_provider={ server = "ciel-runtime-statusline", tool = "statusline" }' in codex_args
                                          and codex_runtime_statusline_launch.codex_runtime_statusline_args([], '0.158.0') == []
                                          and ('ciel-runtime ' + VERSION) in json.dumps(tree, ensure_ascii=False)
                                          and str(Path(codex_runtime_statusline.__file__).resolve()).startswith(str(source)))
    agy_settings = Path(root) / 'agy-settings.json'
    agy_args = cli_version_status.agy_version_status_args([], agy_settings)
    agy_line = json.loads(agy_args[1])['statusLine'] if agy_args[:1] == ['--settings'] else {}
    agy_argv = AgyRuntimeAdapter(name='agy', executable='agy').build_command(
        LaunchSpec(runtime=RuntimeConfig(name='agy', executable='agy'), provider=provider, mode='native',
                   protocol='anthropic_messages', passthrough=('--continue',))).argv
    command_script = Path(cli_version_status.__file__).with_name('cli_version_status_command.py')
    printed = subprocess.run([sys.executable, str(command_script), 'agy'], input=b'{"version": "1.5.30"}',
                             capture_output=True, timeout=30).stdout.decode().strip()
    checks['agy_runtime_version_status_line'] = (agy_line.get('stack_with_default') is True and '--settings' in agy_argv
                                                 and str(command_script.resolve()).startswith(str(source))
                                                 and printed == 'ciel-runtime ' + VERSION)
    side_js = (source / 'ciel_runtime_support' / 'claude_mods' / 'ciel-work' / 'hooks' / 'side-intake.js').read_text(encoding='utf-8')
    checks['gate_checker_correction_not_an_end'] = ('async function gateActorEnded' in side_js
                                                   and 'await gateActorEnded($, actor) === true' in side_js
                                                   and side_js.count('actor.correctingSince = Date.now()') == 2)
    register_js = (source / 'ciel_runtime_support' / 'claude_mods' / 'ciel-work' / 'hooks' / 'register.js').read_text(encoding='utf-8')
    checks['gone_owner_recovery_retried'] = ('async function parallelRetryRestartRecovery' in register_js
                                             and 'await parallelRetryRestartRecovery($, state, listed)' in register_js
                                             and 'noteRestartResumeSpawn(id, result)' in register_js)
    # 2026-12-15 (f0a45e9): compaction tail search, wire bytes, launch preflight,
    # main takeover fence, journal-less close, stale fork diagnosis, side watch.
    from ciel_runtime_support import prompt_compaction, upstream_retry, work_parallel_projection
    mcp_src = (source / 'ciel_runtime_support/work_parallel_mcp.py').read_text(encoding='utf-8')
    calls = []
    def counted(body):
        calls.append(1)
        return len(json.dumps(body))
    items = [{'role': 'user', 'content': 'x' * 40} for _ in range(1024)]
    start = prompt_compaction._budget_suffix_start({'messages': []}, 'messages', items, 5000, counted)
    checks['compaction_tail_log_time'] = len(calls) <= 12 and 0 < start < len(items)
    checks['upstream_bytes_are_wire_bytes'] = inspect.getsource(upstream_retry).count('byte_estimate = len(data_bytes)') == 3
    checks['launch_preflight_advertised'] = ('launch_preflight' in work_parallel_projection.PARALLEL_CAPABILITIES
                                             and 'if event == "launch_preflight":' in mcp_src
                                             and "event:'launch_preflight'" in register_js)
    checks['ledger_takeover_fences'] = ('store.main_takeover(lease["id"], proof="main ledger recovery: "' in mcp_src
                                        and 'unbound_takeover' in (source / 'ciel_runtime_support/work_parallel.py').read_text(encoding='utf-8'))
    checks['journal_less_close'] = (callable(getattr(work_parallel.WorkParallelStore, 'close_submitted_unreviewed', None))
                                    and '_retire_unjournaled_submitted_lease' in mcp_src
                                    and 'review-close' in (source / 'ciel_runtime_support/work_ctl.py').read_text(encoding='utf-8')
                                    and 'function renderUnreviewed(data)' in (source / 'ciel_runtime_support/work_web_ui.py').read_text(encoding='utf-8'))
    checks['fork_diagnose_stale_unknown'] = '"unknown_stale"' in mcp_src and 'native_seen_age_seconds' in mcp_src
    checks['side_actor_late_waiting_watch'] = ('async function sweepSettledSides' in side_js
                                               and 'void sweepSettledSides($)' in side_js
                                               and side_js.count('settleSide(') >= 3)
    print(json.dumps({'source': str(source), 'version': VERSION, 'checks': checks, 'ok': all(checks.values())}))
    assert all(checks.values()), checks
