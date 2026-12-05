"""SQLite repository tests for Side mailbox, outboxes, processing, forward, and outcomes."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

from ciel_runtime_support import (
    side_ack_outbox,
    side_forward,
    side_intake_processing,
    side_notice,
    side_reply_outbox,
    side_request_outcome,
    side_understanding_outbox,
)
from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
from ciel_runtime_support.work_ctl import WorkCtl
from ciel_runtime_support.work_plan_tree import WorkPlanError


class SideSqliteRepositoryTests(unittest.TestCase):
    def test_migration_requires_quiescence_and_preserves_legacy_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:side-mig-01'
            inbox = SideIntakeInbox(root, sid)
            r1 = inbox.receive('first pending message', 'evt-1')
            r2 = inbox.receive('second message to link', 'evt-2')
            inbox.link(r2['receipt_id'], 'n1')
            inbox.mark_ack_owed(r1['receipt_id'])

            with self.assertRaisesRegex(WorkPlanError, 'migration_blocked'):
                inbox.migrate_storage(writers_quiesced=False)
            self.assertFalse(inbox._sqlite_enabled())

            res = inbox.migrate_storage(writers_quiesced=True)
            self.assertEqual('migrated', res['status'])
            self.assertTrue(res['source_preserved'])
            self.assertTrue(inbox._sqlite_enabled())
            # Second call is idempotent
            self.assertEqual('already', inbox.migrate_storage(writers_quiesced=True)['status'])

            # Legacy JSON files remain untouched on disk
            self.assertTrue(inbox._event_path('pending', r1['receipt_id']).is_file())
            self.assertTrue(inbox._event_path('receipts', r2['receipt_id']).is_file())

            # Queries serve from SQLite
            pending = inbox.pending()
            self.assertEqual([r1['receipt_id']], [row['receipt_id'] for row in pending])
            self.assertEqual([r1['receipt_id']], side_ack_outbox.pending(root, sid))
            page = inbox.receipt_page(limit=10)
            self.assertEqual(2, page['total'])
            detail = inbox.receipt_detail(r2['receipt_id'])
            self.assertIsNotNone(detail)
            self.assertEqual('n1', detail['item_id'])

            # New writes stay in SQLite only, no new JSON files created in pending/receipts
            r3 = inbox.receive('third sqlite only message', 'evt-3')
            self.assertFalse(inbox._event_path('pending', r3['receipt_id']).exists())
            self.assertEqual(2, len(inbox.pending()))
            self.assertEqual(3, inbox.receipt_page(limit=10)['total'])

            # Settling ack removes SQLite ack-pending marker without error
            ack_res = side_ack_outbox.prepare(root, sid, r1['receipt_id'])
            self.assertEqual('not_applicable', ack_res['state'])
            self.assertEqual([], side_ack_outbox.pending(root, sid))

    def test_sqlite_claim_understanding_finish_reply_and_notice_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:side-flow-01'
            inbox = SideIntakeInbox(root, sid)
            inbox.migrate_storage(writers_quiesced=True)
            self.assertTrue(inbox._sqlite_enabled())

            route = {
                'source_kind': 'web_chat',
                'channel': 'chan-1',
                'reply_token': 'tok-1',
                'thread_id': 'thr-1',
            }
            wm0 = inbox.watermark()
            r = inbox.receive('please check status of task', 'evt-flow-1', route=route)
            rid = r['receipt_id']
            wm1 = inbox.watermark()
            self.assertNotEqual(wm0, wm1)

            now = time.time()
            claimed = side_intake_processing.claim(root, sid, 'owner-1', now=now)
            self.assertIsNotNone(claimed)
            self.assertEqual(rid, claimed['receipt_id'])
            gen = claimed['generation']

            decision = {'action': 'answer', 'kind': 'status', 'summary': 'Checked status', 'reply': 'All clear'}
            side_understanding_outbox.save_proposal(
                root, sid, rid, gen,
                {'understanding': 'User asks for current task status.', 'decision': decision, 'expected_version': 0},
            )
            u_prep = side_understanding_outbox.prepare(root, sid, rid)
            self.assertEqual('not_applicable', u_prep['state'])

            finished = side_intake_processing.finish(
                root, sid, rid, gen,
                {**decision, 'item_id': None, 'delivery': 'pending', 'handoff': 'not_required', 'ask_main': True},
                main_notice='Main attention needed',
                now=now + 10.0,
            )
            self.assertEqual('processed', finished['stage'])
            self.assertEqual([], inbox.pending())

            # Reply outbox indexed query finds owed reply without filesystem glob
            owed = side_reply_outbox.pending(root, sid, limit=10)
            self.assertEqual([{'receipt_id': rid, 'state': 'pending'}], owed)
            prep = side_reply_outbox.prepare(root, sid, rid)
            self.assertEqual('submitting', prep['state'])
            side_reply_outbox.record(root, sid, rid, 'submitted', attempt_id=prep['attempt_id'])
            self.assertEqual([], side_reply_outbox.pending(root, sid, limit=10))

            # Notice flow works over SQLite
            offered = side_notice.offered(inbox)
            self.assertEqual([rid], [x['receipt_id'] for x in offered])
            n_prep = side_notice.prepare(inbox, rid, 'nonce-1')
            self.assertEqual('claimed', n_prep['state'])
            side_notice.record(inbox, rid, 'appended', n_prep['attempt_id'], owner_nonce='nonce-1')
            self.assertEqual([], side_notice.offered(inbox))

            # Rapid updates never serve stale summary cache
            page = inbox.receipt_page(limit=5)
            self.assertEqual(1, page['total'])
            self.assertEqual('processed', page['items'][0]['stage'])
            self.assertEqual('submitted', page['items'][0]['delivery'])

    def test_sqlite_quarantine_forward_discard_and_ctl_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:side-fail-01'
            inbox = SideIntakeInbox(root, sid)
            inbox.migrate_storage(writers_quiesced=True)

            # Event 1: permanent invalid_answer -> quarantined + forwarded to main + failure_reply owed
            r1 = inbox.receive(
                json.dumps({'type': 'ext', 'data': {'text': 'hello'}}),
                'evt-q-1',
                route={'source_kind': 'external_event'},
            )
            c1 = side_intake_processing.claim(root, sid, 'owner-1', now=2000.0)
            side_intake_processing.fail(
                root, sid, c1['receipt_id'], c1['generation'],
                {'category': 'invalid_answer', 'reason': 'bad schema'},
                now=2005.0,
            )
            self.assertIn(r1['receipt_id'], inbox.quarantined_keys())
            fwd = side_forward.offered(inbox, limit=4)
            self.assertEqual([r1['receipt_id']], [x['receipt_id'] for x in fwd])
            owed = side_reply_outbox.pending(root, sid, limit=10)
            self.assertEqual([{'receipt_id': r1['receipt_id'], 'state': 'failure_reply'}], owed)

            # Event 2: retryable failure -> operator discard_failed_workspace discovers SQLite session
            r2 = inbox.receive('second failing message', 'evt-q-2')
            c2 = side_intake_processing.claim(root, sid, 'owner-1', now=2010.0)
            side_intake_processing.fail(
                root, sid, c2['receipt_id'], c2['generation'],
                {'category': 'turn_error', 'reason': 'transient'},
                now=2015.0,
            )
            ws_res = side_intake_processing.discard_failed_workspace(root, category='turn_error', now=2020.0)
            self.assertEqual(1, ws_res['sessions'])
            self.assertEqual(1, ws_res['discarded'])
            self.assertIn(r2['receipt_id'], inbox.quarantined_keys())

            # No state JSON files written under pending/ or receipts/
            self.assertFalse((inbox.directory / 'pending').exists())
            self.assertFalse((inbox.directory / 'receipts').exists())
            # WorkCtl discovers SQLite-only mailbox even when side-inboxes folder is absent
            import shutil
            if (root / 'side-inboxes').exists():
                shutil.rmtree(root / 'side-inboxes')
            ctl = WorkCtl(lambda: {}, lambda _c: None, root)
            self.assertEqual(sid, ctl.require_session(sid))
            discovered = ctl.sessions()
            self.assertEqual(1, len(discovered))
            self.assertEqual(sid, discovered[0]['session'])
            self.assertTrue(discovered[0]['side_inbox'])
            self.assertEqual(2, discovered[0]['receipts'])

    def test_sqlite_side_request_outcome_migration_and_fallback_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:side-out-01'
            side_request_outcome.record(root, sid, 'agent-legacy', 'rec-legacy', {'status': 402, 'code': 'billing_error'})
            res = side_request_outcome.migrate_storage(root, writers_quiesced=True)
            self.assertEqual('migrated', res['status'])
            self.assertEqual(1, res['records'])

            # Legacy migrated record readable via fallback agent_id mismatch
            peeked = side_request_outcome.peek(root, sid, 'different-agent-spelling', 'rec-legacy', not_before=0)
            self.assertIsNotNone(peeked)
            self.assertEqual(402, peeked['status'])
            taken = side_request_outcome.take(root, sid, 'different-agent-spelling', 'rec-legacy')
            self.assertIsNotNone(taken)
            self.assertIsNone(side_request_outcome.peek(root, sid, 'agent-legacy', 'rec-legacy', not_before=0))

            # New writes go to SQLite only
            side_request_outcome.record(root, sid, 'agent-new', 'rec-new', {'status': 500, 'code': 'upstream'})
            self.assertEqual(500, side_request_outcome.take(root, sid, 'agent-new', 'rec-new')['status'])


    def test_concurrent_outcome_take_has_one_consumer(self):
        import concurrent.futures
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            side_request_outcome.migrate_storage(root, writers_quiesced=True)
            side_request_outcome.record(root, 'claude:atomic', 'agent', 'receipt', {'status': 500})
            def take(_):
                return side_request_outcome.take(root, 'claude:atomic', 'agent', 'receipt')
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                rows = list(pool.map(take, range(8)))
            self.assertEqual(1, sum(row is not None for row in rows))

    def test_outcome_invalid_import_rolls_back_and_preserves_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            side_request_outcome.record(root, 'claude:atomic', 'agent', 'receipt', {'status': 500})
            bad = root / 'side-outcomes' / 'ff' / ('f' * 64 + '.json')
            bad.parent.mkdir(parents=True, exist_ok=True)
            bad.write_text('{broken', encoding='utf8')
            with self.assertRaises(ValueError):
                side_request_outcome.migrate_storage(root, writers_quiesced=True)
            self.assertFalse(side_request_outcome._sqlite_enabled(root))
            self.assertTrue(bad.is_file())
            self.assertEqual(500, side_request_outcome.take(root, 'claude:atomic', 'agent', 'receipt')['status'])

    def test_concurrent_duplicate_sqlite_receive_and_atomic_commit(self):
        import concurrent.futures
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inbox = SideIntakeInbox(root, 'claude:atomic')
            inbox.migrate_storage(writers_quiesced=True)
            def receive(_):
                return inbox.receive('original', 'event')
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                rows = list(pool.map(receive, range(12)))
            self.assertEqual(1, sum(not row['duplicate'] for row in rows))
            rid = rows[0]['receipt_id']
            old = inbox._load(rid)
            inbox.link(rid, 'n1')
            self.assertEqual([], inbox.pending())
            with self.assertRaisesRegex(WorkPlanError, 'already committed'):
                inbox._save_file(inbox._event_path('pending', rid), old)
            self.assertEqual('n1', inbox._load(rid)['item_id'])
            self.assertEqual(1, inbox.receipt_page()['total'])


    def _processed(self, root, sid, text, key, *, now):
        inbox = SideIntakeInbox(root, sid)
        inbox.receive(text, key, route={'source_kind': 'external_event'})
        claimed = side_intake_processing.claim(root, sid, 'owner', now=now)
        side_intake_processing.finish(root, sid, claimed['receipt_id'], claimed['generation'],
                                      {'action': 'answer', 'kind': 'status', 'summary': 's', 'reply': '',
                                       'item_id': None, 'delivery': 'not_applicable', 'handoff': 'not_required'},
                                      now=now + 1)
        return claimed['receipt_id']

    def test_retention_archives_completed_keeps_open_and_fences_replay(self):
        from ciel_runtime_support import side_retention
        from ciel_runtime_support.side_sqlite_repository import purge_tombstones
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:retention'
            inbox = SideIntakeInbox(root, sid)
            inbox.migrate_storage(writers_quiesced=True)
            now = time.time()
            old = self._processed(root, sid, 'old event', 'evt-old', now=now - 1)
            reviewed = self._processed(root, sid, 'pending review', 'evt-review', now=now)
            newest = self._processed(root, sid, 'newest event', 'evt-new', now=now + 1)
            pending = inbox.receive('still pending', 'evt-pending')['receipt_id']
            policy = {'completed_max_age_days': 30, 'completed_max_count_per_store': 1}
            board = {'side_reviews': {reviewed: {'state': 'pending'}}}
            preview = side_retention.run(root, sid, policy, board=board, now=now, dry_run=True)
            self.assertEqual(1, preview['candidates'])
            self.assertIsNotNone(inbox._load(old))
            applied = side_retention.run(root, sid, policy, board=board, now=now, dry_run=False)
            self.assertEqual(1, applied['archived'])
            self.assertIsNone(inbox._load(old))
            self.assertIsNotNone(inbox._load(newest))
            self.assertIsNotNone(inbox._load(reviewed))
            self.assertIsNotNone(inbox._load(pending))
            replay = inbox.receive('old event', 'evt-old', route={'source_kind': 'external_event'})
            self.assertTrue(replay['duplicate'])
            self.assertTrue(replay['archived'])
            self.assertEqual([pending], [row['receipt_id'] for row in inbox.pending()])
            with self.assertRaises(WorkPlanError):
                inbox.receive('different text', 'evt-old')
            db = root / 'work-state.db'
            self.assertEqual(0, purge_tombstones(db, now=now, max_age_seconds=86400)['tombstones'])
            purge = purge_tombstones(db, now=now + 2 * 86400, max_age_seconds=86400)
            self.assertEqual(0, purge['tombstones'])
            self.assertEqual(1, purge['protected_replay_frontier_unknown'])
            self.assertTrue(inbox.receive('old event', 'evt-old', route={'source_kind': 'external_event'})['duplicate'])

    def test_storage_maintenance_preview_writes_nothing_and_apply_is_confirmed(self):
        from ciel_runtime_support.work_storage_application import WorkStorageApplication
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid = 'claude:maint'
            inbox = SideIntakeInbox(root / 'ws', sid)
            inbox.migrate_storage(writers_quiesced=True)
            app = WorkStorageApplication(root / 'ws', root / 'cfg')
            with self.assertRaisesRegex(WorkPlanError, 'confirmed=true'):
                app.execute('maintenance-apply')
            preview = app.execute('maintenance-preview')
            self.assertTrue(preview['results']['dry_run'])
            self.assertFalse((root / 'cfg' / 'work-parallel.db').exists())
            applied = app.execute('maintenance-apply', confirmed=True)
            self.assertFalse(applied['results']['dry_run'])

    def test_archives_are_readable_only_by_their_own_conversation_and_redacted(self):
        from ciel_runtime_support.work_storage_application import WorkStorageApplication
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sid, other = 'claude:archive-owner', 'claude:archive-other'
            inbox = SideIntakeInbox(root / 'ws', sid)
            inbox.migrate_storage(writers_quiesced=True)
            now = time.time()
            receipt = self._processed(root / 'ws', sid, 'archived event body', 'evt-arch', now=now - 60 * 86400)
            app = WorkStorageApplication(root / 'ws', root / 'cfg')
            app.execute('maintenance-apply', confirmed=True)
            owner = app.execute('archives', target='workspace', scope_identity=sid)['results']['workspace']
            self.assertEqual(1, owner['count'])
            row = owner['items'][0]
            self.assertEqual(receipt, row['record_key'])
            self.assertGreater(row['body_bytes'], 0)
            self.assertNotIn('body', row)
            # A different conversation sees none of it and cannot name it either.
            stranger = app.execute('archives', target='workspace', scope_identity=other)['results']['workspace']
            self.assertEqual(0, stranger['count'])
            with self.assertRaisesRegex(WorkPlanError, "own scope"):
                app.execute('archives', target='workspace', options={'scope_key': row['scope_key']},
                            scope_identity=other)
            opened = app.execute('archive-get', target='workspace', options={'archive_id': row['archive_id']},
                                 scope_identity=sid)['results']['workspace']
            self.assertEqual('side_receipts', opened['store_name'])
            self.assertEqual('archived event body', opened['body']['text'])
            # Internal delivery state is not part of the operator copy.
            self.assertNotIn('route', opened['body'])
            self.assertNotIn('outbox', opened['body'])
            with self.assertRaisesRegex(WorkPlanError, 'another conversation'):
                app.execute('archive-get', target='workspace', options={'archive_id': row['archive_id']},
                            scope_identity=other)
            with self.assertRaisesRegex(WorkPlanError, 'positive integer'):
                app.execute('archive-get', target='workspace', scope_identity=sid)
            with self.assertRaisesRegex(WorkPlanError, 'target workspace or device'):
                app.execute('archive-get', target='all', options={'archive_id': row['archive_id']},
                            scope_identity=sid)
            missing = app.execute('archives', target='workspace', options={'query': 'no-such-record'},
                                  scope_identity=sid)['results']['workspace']
            self.assertEqual(0, missing['count'])


if __name__ == '__main__':
    unittest.main()
