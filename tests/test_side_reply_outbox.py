import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.side_intake_processing import claim, finish
from ciel_runtime_support.side_reply_outbox import prepare, record, pending


class SideReplyTests(unittest.TestCase):
    @unittest.skipUnless(__import__('shutil').which('node'), 'Node required')
    def test_walkie_write_order_and_readback(self):
        import shutil
        import subprocess
        here = Path(__file__).resolve().parent
        hooks = here.parent / 'ciel_runtime_support/claude_mods/ciel-work/hooks'
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / 'package.json').write_text('{"type":"module"}', encoding='utf8')
            for file in (hooks / 'side-intake.js', hooks / 'texts.generated.js',
                         here / 'side_source_status_harness.mjs'):
                shutil.copyfile(file, root / file.name)
            run = subprocess.run(['node', str(root / 'side_source_status_harness.mjs')],
                                 capture_output=True, text=True, timeout=20)
            self.assertEqual(0, run.returncode, run.stderr)
    def test_committed_walkie_create_owes_source_status_even_without_chat_reply(self):
        import json
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            identity = 'claude:test'
            inbox = SideIntakeInbox(root, identity)
            room = '256a28fd-f1c3-443a-9782-19405288a8d3'
            event = json.dumps({'type': 'com.ciel.walkie.task.auto_assigned', 'data': {
                'conversation': room, 'message_id': '163544', 'agent_context': {
                    'guidance': 'messages.work.update state="ack"'}}})
            key = inbox.receive(event, 'event', route={'channel': 'external:default',
                'source_kind': 'external_event', 'sender_id': 'source', 'thread_id': 'thread'})['receipt_id']
            leased = claim(root, identity, 'actor')
            finish(root, identity, key, leased['generation'], {'action': 'create', 'item_id': 'n3018',
                'no_reply': True, 'reply': 'registered', 'delivery': 'not_applicable'})
            self.assertEqual([key], [row['receipt_id'] for row in pending(root, identity)])
            out = prepare(root, identity, key, source_status=True)
            self.assertEqual('163544', out['source_status']['target']['message_id'])
            self.assertIn('n3018', out['source_status']['memo'])
            self.assertNotEqual(out['source_status']['ack_key'], out['source_status']['complete_key'])
            self.assertNotIn('arguments', prepare(root, identity, key))
            self.assertTrue(out['source_status']['send'])
            def mark(state, attempt):
                return record(root, identity, key, state, source_status=True, attempt_id=attempt)

            mark('uncertain', out['attempt_id'])
            resumed = prepare(root, identity, key, source_status=True)
            self.assertFalse(resumed['source_status']['send'])
            self.assertEqual('ack', resumed['source_status']['phase'])
            mark('submitted', resumed['attempt_id'])
            # 166788 H6 (Daniel 167049): registering is not doing the work, so
            # the source status stops at the ACK; no completed phase follows.
            self.assertEqual([], pending(root, identity))
            settled = prepare(root, identity, key, source_status=True)
            self.assertEqual('submitted', settled['state'])
            self.assertNotIn('source_status', settled)
            row = SideIntakeInbox(root, identity)._load(key)['source_status']
            self.assertEqual(('ack', 'submitted'), (row['phase'], row['state']))
            with self.assertRaisesRegex(Exception, 'stale source status attempt'):
                mark('submitted', out['attempt_id'])

    def test_gate_checker_round_reply_is_not_applicable(self):
        # A gate checker round reports to main, never to an external source.
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            identity = 'claude:test'
            inbox = SideIntakeInbox(root, identity)
            key = inbox.receive('gate round', 'gate-check:round:r1',
                                route={'source_kind': 'gate_check', 'round_id': 'r1'})['receipt_id']
            leased = claim(root, identity, 'actor')
            finish(root, identity, key, leased['generation'], {'action': 'answer', 'kind': 'info',
                                                               'summary': 'Checked', 'reply': 'Report for main'})
            out = prepare(root, identity, key)
            self.assertEqual('not_applicable', out['state'])
            self.assertEqual([], pending(root, identity))

    def test_pending_reads_only_new_or_changed_receipts(self):
        """Andy 2026-11-22: every work_side_claim read all 5,459 receipt files (108 MB,
        about 9 s each call, 0 owed) and took ~41% of the router's CPU samples."""
        import os
        import time
        from unittest import mock
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, 'claude:test')
            keys = []
            for index in range(3):
                key = inbox.receive('question %d' % index, 'event-%d' % index, route={
                    'channel': 'web', 'thread_id': 't', 'reply_token': 'private', 'source_kind': 'web_chat'})['receipt_id']
                leased = claim(root, 'claude:test', 'actor')
                finish(root, 'claude:test', key, leased['generation'], {'reply': 'answer', 'delivery': 'pending'})
                keys.append(key)
            for key in keys[:2]:
                out = prepare(root, 'claude:test', key)
                record(root, 'claude:test', key, 'submitted', attempt_id=out['attempt_id'])
            old = time.time() - 60
            for path in (inbox.directory / 'receipts').glob('*/*.json'):
                os.utime(path, (old, old))
            reads = []
            original = SideIntakeInbox._read_file

            def counting(path, limit=None):
                if path.parent.parent.name == 'receipts':
                    reads.append(path.stem)
                return original(path, limit)

            with mock.patch.object(SideIntakeInbox, '_read_file', staticmethod(counting)):
                self.assertEqual([keys[2]], [row['receipt_id'] for row in pending(root, 'claude:test')])
                self.assertEqual(3, len(reads))
                reads.clear()
                self.assertEqual([keys[2]], [row['receipt_id'] for row in pending(root, 'claude:test')])
                self.assertEqual([], reads)
                # A changed receipt is read again and its new state counts.
                out = prepare(root, 'claude:test', keys[2])
                record(root, 'claude:test', keys[2], 'submitted', attempt_id=out['attempt_id'])
                reads.clear()
                self.assertEqual([], pending(root, 'claude:test'))
                self.assertEqual([keys[2]], reads)

    def test_correlated_route_is_host_only_and_submitted_once(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            inbox=SideIntakeInbox(root,'claude:test')
            row=inbox.receive('question','key',route={'channel':'web','thread_id':'thread','reply_token':'private','source_kind':'web_chat'})
            leased=claim(root,'claude:test','actor')
            self.assertNotIn('reply_token',leased['route'])
            finish(root,'claude:test',row['receipt_id'],leased['generation'],{'reply':'answer','delivery':'pending'})
            self.assertEqual(row['receipt_id'],pending(root,'claude:test')[0]['receipt_id'])
            out=prepare(root,'claude:test',row['receipt_id'])
            self.assertEqual('private',out['arguments']['reply_token'])
            self.assertEqual('answer',out['arguments']['message'])
            self.assertNotIn('arguments',prepare(root,'claude:test',row['receipt_id']))
            self.assertEqual([],pending(root,'claude:test'))
            result=record(root,'claude:test',row['receipt_id'],'submitted',attempt_id=out['attempt_id'])
            self.assertEqual('submitted',result['result']['delivery'])
            self.assertNotIn('arguments',prepare(root,'claude:test',row['receipt_id']))

    def test_restart_after_prepare_never_blindly_resends_unknown_submission(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, 'claude:test')
            key = inbox.receive('question', 'event', route={
                'channel': 'web', 'source_kind': 'web_chat', 'reply_token': 'private'})['receipt_id']
            leased = claim(root, 'claude:test', 'actor')
            finish(root, 'claude:test', key, leased['generation'], {'reply': 'answer', 'delivery': 'pending'})
            first = prepare(root, 'claude:test', key)
            self.assertIn('arguments', first)
            restarted = SideIntakeInbox(root, 'claude:test')
            self.assertEqual('submitting', restarted.summaries()[0]['result']['delivery'])
            self.assertEqual([], pending(root, 'claude:test'))
            again = prepare(root, 'claude:test', key)
            self.assertEqual('submitting', again['state'])
            self.assertNotIn('arguments', again)
            result = record(root, 'claude:test', key, 'uncertain',attempt_id=first['attempt_id'])
            self.assertEqual('uncertain', result['result']['delivery'])
            self.assertNotIn('arguments', prepare(root, 'claude:test', key))
            from ciel_runtime_support.side_reply_outbox import retry
            from ciel_runtime_support.side_wake import attempt_ref
            # The exact attempt (retry pins): a late replay cannot resend another one.
            pins = {'attempt_ref': attempt_ref(first['attempt_id']), 'revision': 0}
            with self.assertRaisesRegex(Exception, 'duplicate-send confirmation'):
                retry(root, 'claude:test', key, 'uncertain', **pins)
            with self.assertRaisesRegex(Exception, 'side delivery changed'):
                retry(root, 'claude:test', key, 'submitted', confirmed=True, **pins)
            retried = retry(root, 'claude:test', key, 'uncertain', confirmed=True, **pins)
            # The public receipt row (as GET /side lists it), never the raw record.
            self.assertEqual('pending', retried['delivery'])
            self.assertNotIn('original', retried)
            self.assertEqual(key, pending(root, 'claude:test')[0]['receipt_id'])
            second = prepare(root, 'claude:test', key)
            self.assertIn('arguments', second)
            self.assertNotEqual(first['attempt_id'],second['attempt_id'])
            from ciel_runtime_support.work_plan_tree import WorkPlanError
            with self.assertRaises(WorkPlanError):
                record(root,'claude:test',key,'submitted',attempt_id=first['attempt_id'])
            record(root,'claude:test',key,'submitted',attempt_id=second['attempt_id'])
            history = SideIntakeInbox(root, 'claude:test')._load(key)['delivery_retries']
            self.assertTrue(history[0]['duplicate_send_confirmed'])

    def test_advice_status_then_final_answer_respects_real_browser_one_shot_reply(self):
        from dataclasses import replace
        from test_channel_mcp_tools import ChannelMcpToolsTests
        from ciel_runtime_support.channel_mcp_tools import dispatch_channel_mcp_tool
        fixture = ChannelMcpToolsTests()
        fixture.setUp()
        fixture.messages.append({'id': 1, 'channel': 'web-chat-owned', 'thread_id': 'thread',
                                 'kind': 'web_chat', 'message': 'Question',
                                 'meta': {'source': 'ciel-runtime-web-chat', 'input_mode': 'text'}})
        route = {'source_kind': 'web_chat', 'channel': 'web-chat-owned',
                 'thread_id': 'thread', 'parent_id': '1', 'reply_token': 'private'}
        services = replace(fixture.services, runtime=replace(fixture.services.runtime,
            read_runtime_inputs=lambda *args: [{'channel': route['channel'], 'thread_id': 'thread',
                'meta': {'reply_parent_id': '1', 'web_reply_token': 'private'}}]))
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, 'claude:test')
            for event, action, expected_kind in [('question', 'advise', 'status'), ('followup', 'answer', 'reply')]:
                key = inbox.receive(event, event, route=route)['receipt_id']
                leased = claim(root, 'claude:test', 'actor')
                finish(root, 'claude:test', key, leased['generation'], {'action': action, 'reply': event})
                prepared = prepare(root, 'claude:test', key)
                self.assertEqual(expected_kind, prepared['arguments']['kind'])
                sent = dispatch_channel_mcp_tool(1, {'name': 'send_message', 'arguments': prepared['arguments']}, services)
                self.assertFalse(sent['result'].get('isError'), sent)
                record(root, 'claude:test', key, 'submitted',attempt_id=prepared['attempt_id'])
            final = dispatch_channel_mcp_tool(2, {'name': 'send_message', 'arguments': prepared['arguments']}, services)
            self.assertTrue(final['result']['isError'])
            self.assertEqual(['web_chat', 'status', 'reply'], [row['kind'] for row in fixture.messages])

    def test_new_contract_sends_host_composed_final_text_once_through_walkie_preset(self):
        import json
        config = {'work_side_intake': {'reply_connectors': [{
            'source': 'urn:owned', 'receiver_id': 'receiver', 'preset': 'walkie', 'server': 'walkie'}]}}
        original = json.dumps({'data': {'conversation': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '118635'}})
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, 'claude:test')
            row = inbox.receive(original, 'key', route={'channel': 'external:receiver',
                'sender_id': 'urn:owned', 'source_kind': 'external_event'})
            leased = claim(root, 'claude:test', 'actor')
            finish(root, 'claude:test', row['receipt_id'], leased['generation'], {
                'action': 'answer', 'reply': 'model answer',
                'final_text': 'model answer\n\n큐에 등록하지 않았습니다.', 'delivery': 'pending'})
            first = prepare(root, 'claude:test', row['receipt_id'], config=config)
            self.assertEqual('walkie_send_message', first['tool'])
            self.assertEqual('model answer\n\n큐에 등록하지 않았습니다.', first['arguments']['text'])
            self.assertNotIn('arguments', prepare(root, 'claude:test', row['receipt_id'], config=config))
            record(root, 'claude:test', row['receipt_id'], 'submitted', attempt_id=first['attempt_id'])
            self.assertNotIn('arguments', prepare(root, 'claude:test', row['receipt_id'], config=config))

    def test_coordinator_followup_replies_to_the_original_walkie_message(self):
        # Walkie 2026-11-09: 8 handoff follow-ups ended route_unavailable because
        # their own text is main's answer, not a Walkie CloudEvent.
        import json
        config = {'work_side_intake': {'reply_connectors': [{
            'source': '*', 'receiver_id': 'default', 'preset': 'walkie', 'server': 'walkie'}]}}
        route = {'channel': 'external:default', 'sender_id': 'http://walkie/conversations/c',
                 'source_kind': 'external_event'}
        original = json.dumps({'data': {'conversation': '34886995-4a66-4527-a618-814e9cb0a5bf', 'message_id': '119474'}})
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            inbox = SideIntakeInbox(root, 'claude:test')
            source = inbox.receive(original, 'walkie-event', route=route)['receipt_id']
            leased = claim(root, 'claude:test', 'actor')
            finish(root, 'claude:test', source, leased['generation'], {'action': 'update', 'reply': 'queued'})
            followup = inbox.receive('Coordinator answer to side question ' + source + ':\nHandled as P1',
                                     'handoff:' + source, route=route)['receipt_id']
            leased = claim(root, 'claude:test', 'actor')
            finish(root, 'claude:test', followup, leased['generation'], {'action': 'answer', 'reply': 'main answered'})
            prepared = prepare(root, 'claude:test', followup, config=config)
            self.assertEqual('walkie_send_message', prepared['tool'])
            self.assertEqual(('34886995-4a66-4527-a618-814e9cb0a5bf', '119474'),
                             (prepared['arguments']['conversation_id'], prepared['arguments']['reply_to_message_id']))

    def test_external_input_channel_is_not_assumed_to_be_reply_connector(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            inbox=SideIntakeInbox(root,'claude:test')
            row=inbox.receive('question','key',route={'channel':'external:receiver'})
            leased=claim(root,'claude:test','actor')
            finish(root,'claude:test',row['receipt_id'],leased['generation'],{'reply':'answer'})
            self.assertEqual('route_unavailable',prepare(root,'claude:test',row['receipt_id'])['state'])
            from ciel_runtime_support.side_reply_outbox import retry
            self.assertEqual('pending', retry(root,'claude:test',row['receipt_id'],'route_unavailable',revision=0)['delivery'])
            self.assertEqual('route_unavailable',prepare(root,'claude:test',row['receipt_id'])['state'])

    def test_external_event_answered_by_the_side_ai_through_mcp_is_side_mcp(self):
        for reported, expected in ((['mcp__walkie__walkie_send_message'], 'side_mcp'), ([], 'route_unavailable')):
            with self.subTest(reported=reported), tempfile.TemporaryDirectory() as raw:
                root=Path(raw)
                inbox=SideIntakeInbox(root,'claude:test')
                row=inbox.receive('question','key',route={'channel':'external:default','source_kind':'external_event'})
                leased=claim(root,'claude:test','actor')
                finish(root,'claude:test',row['receipt_id'],leased['generation'],{'reply':'answer','reported_sends':reported})
                prepared=prepare(root,'claude:test',row['receipt_id'])
                self.assertEqual(expected,prepared['state'])
                self.assertNotIn('arguments',prepared)
                self.assertEqual(expected,prepared['receipt']['result']['delivery'])
                self.assertEqual([],pending(root,'claude:test'))
                if expected == 'side_mcp':
                    from ciel_runtime_support.side_reply_outbox import retry
                    from ciel_runtime_support.work_plan_tree import WorkPlanError
                    with self.assertRaisesRegex(WorkPlanError, 'cannot be retried'):
                        retry(root,'claude:test',row['receipt_id'],'side_mcp',revision=0)

    def test_resolve_keeps_only_reported_mcp_tool_names(self):
        from ciel_runtime_support.work_mcp_tools import dispatch_work_tool
        from ciel_runtime_support.work_plan_store import session_work_plan_store
        import json
        token='outbox-host-token-'*3
        config={'work_mode':True,'work_parallel_host':{'token':token},'work_side_intake':{'enabled':True,'context_mode':'isolated'}}
        def respond(_i,text,error=False): return {'content':[{'type':'text','text':text}],'isError':error}
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            SideIntakeInbox(root,'claude:test').receive('question','key',route={'source_kind':'external_event'})
            claimed=dispatch_work_tool(1,'work_side_claim',{'owner':'side-1','session_id':'claude:test','_host':{'token':token}},
                                       load_config=lambda:config,state_dir=root,respond=respond)
            event=json.loads(claimed['content'][0]['text'])['claim']
            version=session_work_plan_store(root,'claude:test').read()['version']
            reported=['mcp__walkie__walkie_send_message','Bash',{'tool':'x'},'mcp__walkie__walkie_send_message']
            resolved=dispatch_work_tool(2,'work_side_resolve',{'session_id':'claude:test',
                'decision':{'action':'answer','summary':'s','reply':'r'},'expected_version':version,
                '_host':{'token':token,'receipt_id':event['receipt_id'],'generation':event['generation'],'reported_sends':reported}},
                load_config=lambda:config,state_dir=root,respond=respond)
            self.assertFalse(resolved['isError'],resolved)
            self.assertEqual(['mcp__walkie__walkie_send_message'],json.loads(resolved['content'][0]['text'])['result']['reported_sends'])
