"""Durable reply submission state; uncertain sends are never silently repeated."""
import time
import uuid

from .channel_message_repository import exclusive_file_lock
from .side_intake_inbox import (SideIntakeInbox, completed_unmentioned_walkie_reply,
                                reply_retry_pin as retry_pin, unaddressed_reply)
from .side_notice import PIN_REF
from .side_receipt_rules import owed_reply_state  # noqa: F401 - re-exported
from .stat_verdict_cache import StatVerdictCache
from .work_plan_tree import WorkPlanError
import heapq


_RECEIPT_VERDICTS = StatVerdictCache()


def _owed_reply_state(path):
    """The outbox state of a processed receipt that still owes its reply, else None."""
    row = SideIntakeInbox._read_file(path)
    if row and row.get('source_status', {}).get('state') in ('pending', 'submitting', 'uncertain'):
        return 'source_status'
    if (row and row.get('stage') == 'processed' and row.get('result', {}).get('delivery') not in ('route_unavailable', 'side_mcp', 'duplicate_source', 'not_applicable')
            and row.get('outbox', {}).get('state') not in ('submitted', 'uncertain', 'submitting', 'failed')):
        return row.get('outbox', {}).get('state', 'pending')
    return None


def pending(state_dir, identity, limit=10):
    inbox = SideIntakeInbox(state_dir, identity)
    if inbox._sqlite_enabled():
        from .side_sqlite_repository import entries as sqlite_entries
        rows = []
        for key, *_ in sqlite_entries(inbox.path, reply_owed=True, limit=limit):
            row = inbox._load(key)
            state = owed_reply_state(row)
            if state is not None:
                rows.append({'receipt_id': key, 'state': state})
                if len(rows) >= limit:
                    break
        return rows
    directory = inbox.directory / 'receipts'
    # Andy 2026-11-22: reading every receipt on every claim (5,459 files,
    # ~9 s, none owed) took ~41% of the router's CPU samples. Unchanged
    # receipts keep their last verdict; new or rewritten ones are read.
    def eligible():
        for path, state in _RECEIPT_VERDICTS.scan(str(directory), directory.glob('*/*.json'), _owed_reply_state):
            if state is not None:
                yield {'receipt_id': path.stem, 'state': state}
    rows = heapq.nsmallest(limit, eligible(), key=lambda row: row['receipt_id'])
    # A quarantined event never reaches 'processed'; its truthful failure reply
    # is owed from the moment its original was handed to main.
    from .side_forward import FIELD as FORWARD
    pending_dir = inbox.directory / 'pending'
    for path in pending_dir.glob('*/*.json') if len(rows) < limit else ():
        row = SideIntakeInbox._read_file(path)
        if (row and (row.get('side_failure') or {}).get('quarantined') and row.get(FORWARD)
                and (row.get('route') or {}).get('source_kind') == 'external_event'
                and (row.get('outbox') or {}).get('state') not in ('submitted','uncertain','submitting','failed','not_applicable')):
            rows.append({'receipt_id': path.stem, 'state': 'failure_reply'})
            if len(rows) >= limit:
                break
    return rows


def _reply_original(inbox, row):
    event_key = str(row.get('event_key') or '')
    if event_key.startswith('handoff:'):
        # The follow-up routes to the original receipt, not its synthetic text.
        source = inbox._load(event_key[len('handoff:'):])
        return source.get('text', '') if source else ''
    return row.get('text', '')


def _closed_source_reply(row, original):
    return ((row.get('route') or {}).get('source_kind') == 'external_event'
            and completed_unmentioned_walkie_reply(original))


def _prepare_failure(inbox, receipt_id, row, config):
    """A quarantined event is main's: nothing is posted to the source.

    166788 H3 (Daniel 167049): the public failure notice told people "main
    will answer" in place of an answer. Main already has the original
    (side_forward) and replies itself, so the owed failure reply settles as
    not_applicable. An attempt an older build started stays recordable
    (record keeps failure_reply).
    """
    row['outbox'] = {'state': 'not_applicable', 'updated_at': time.time(), 'failure_reply': True}
    inbox._save_file(inbox._event_path('pending', receipt_id), row)
    return {'state': 'not_applicable', 'receipt_id': receipt_id}


def outbound_text(row):
    """The one message an event's source gets: the understanding, then the result.

    User 2026-11-19: the source got a receipt ACK, the understanding and the
    result as three messages; it now gets this one. A row with no saved
    understanding (a coordinator follow-up, an older build) sends the result alone.
    """
    result = row['result'].get('final_text') or row['result']['reply']
    proposal = row.get('proposal') if isinstance(row.get('proposal'), dict) else {}
    understanding = proposal.get('understanding')
    already = (row.get('understanding_outbox') or {}).get('state') in ('submitting', 'uncertain', 'submitted')
    if not isinstance(understanding, str) or not understanding.strip() or already:
        return result
    understanding = understanding.strip()
    if understanding in result:
        return result
    return understanding + '\n\n' + result


def _drop_pending_outbox(row):
    # A retry left outbox {'state': 'pending'}. An outcome with no send attempt
    # must not keep it: the receipt shows result.delivery, while the retry and
    # review rows read outbox.state first, so it could never be retried again.
    if (row.get('outbox') or {}).get('state') == 'pending':
        row.pop('outbox', None)


def prepare(state_dir, identity, receipt_id, *, config=None, source_status=False):
    inbox = SideIntakeInbox(state_dir, identity)
    with exclusive_file_lock(inbox._event_path('locks', receipt_id)):
        row = inbox._load(receipt_id)
        if source_status:
            job = (row or {}).get('source_status', {})
            state = job.get('state')
            if state not in ('pending', 'submitting', 'uncertain'):
                return {'state': state or 'not_applicable', 'receipt_id': receipt_id}
            checks = int(job.get('checks') or 0)
            if checks >= 3:
                job['state'] = 'unconfirmed'
                inbox._save_file(inbox._event_path('receipts', receipt_id), row)
                return {'state': 'unconfirmed', 'receipt_id': receipt_id}
            if state == 'pending':
                job.update(state='submitting', attempt_id=uuid.uuid4().hex)
            job['checks'] = checks + 1
            inbox._save_file(inbox._event_path('receipts', receipt_id), row)
            return {'state': 'submitting', 'attempt_id': job['attempt_id'],
                    'source_status': {**job['plan'], 'phase': job['phase'], 'send': state == 'pending'}}
        previous = (row or {}).get('outbox', {})
        if row and row.get('stage') != 'processed' and (row.get('side_failure') or {}).get('quarantined'):
            if previous.get('state') in ('submitting', 'uncertain', 'submitted', 'failed', 'not_applicable'):
                return {'state': previous['state'], 'receipt_id': receipt_id}
            return _prepare_failure(inbox, receipt_id, row, config)
        if not row or row.get('stage') != 'processed':
            raise WorkPlanError('processed side decision required')
        route = row.get('route', {})
        if previous.get('state') in ('submitting', 'uncertain', 'submitted'):
            return {'state': previous['state'], 'receipt_id': receipt_id}
        result = row['result']
        main_only_info = (result.get('kind') == 'info' and result.get('ask_main') is True
                          and not any(result.get(key) for key in ('complaint', 'relay', 'release_waits', 'released_waits')))
        suppress_source = (result.get('action') == 'answer'
                           and (result.get('kind') == 'status' or main_only_info)
                           and route.get('source_kind') == 'external_event'
                           and unaddressed_reply(row.get('text')))
        # Outbound suppression is separate from coordinator delivery. Keep ask_main intact.
        original = _reply_original(inbox, row) if route.get('source_kind') == 'external_event' else ''
        if result.get('no_reply') is True or suppress_source or _closed_source_reply(row, original):
            # Keep the decision and any main handoff; do not post to the source.
            row['result']['delivery'] = 'not_applicable'
            _drop_pending_outbox(row)
            inbox._save_file(inbox._event_path('receipts', receipt_id), row)
            return {'state': 'not_applicable', 'receipt_id': receipt_id,
                    'receipt': inbox._receipt(receipt_id, row, duplicate=False)}
        kind = 'status' if row['result'].get('action') == 'advise' else 'reply'
        # final_text closes the model's reply with the committed queue outcome;
        # the understanding leads it in the same message.
        message = outbound_text(row)
        connector = None
        if route.get('source_kind') == 'external_event':
            from .side_reply_connector import prepare as connector_prepare
            connector = connector_prepare(config or {}, route, receipt_id, message, kind, original=original)
        # An event that referenced no message or thread has no source to answer:
        # not_applicable, never route_unavailable (which asks main to send it).
        if connector is None and (row.get('source_context') == 'none_referenced'
                                  or row['result'].get('source_context') == 'none_referenced'
                                  or route.get('source_kind') in ('gate_check', 'turn_investigation')):
            row['result']['delivery'] = 'not_applicable'
            _drop_pending_outbox(row)
            inbox._save_file(inbox._event_path('receipts', receipt_id), row)
            return {'state': 'not_applicable', 'receipt_id': receipt_id,
                    'receipt': inbox._receipt(receipt_id, row, duplicate=False)}
        # External receiver channel names alone are not outbound connectors.
        if connector is None and (route.get('source_kind') != 'web_chat' or not route.get('reply_token') or not route.get('channel')):
            # Legacy actors may have answered through the source MCP themselves
            # (reported by the side AI, not host-observed). New actors cannot send.
            row['result']['delivery'] = 'side_mcp' if row['result'].get('reported_sends') else 'route_unavailable'
            _drop_pending_outbox(row)
            inbox._save_file(inbox._event_path('receipts', receipt_id), row)
            return {'state': row['result']['delivery'], 'receipt_id': receipt_id,
                    'receipt': inbox._receipt(receipt_id, row, duplicate=False)}
        attempt_id = uuid.uuid4().hex
        row['outbox'] = {'state': 'submitting', 'started_at': time.time(), 'attempt_id': attempt_id}
        row['result']['delivery'] = 'submitting'
        inbox._save_file(inbox._event_path('receipts', receipt_id), row)
        if connector is not None:
            return {'state': 'submitting', 'receipt_id': receipt_id, 'attempt_id': attempt_id, **connector}
        arguments = {key: route[key] for key in ('channel', 'thread_id', 'parent_id', 'recipients', 'reply_token') if key in route}
        # Advice is an interim status, not the browser's one allowed final
        # reply. Its correlated coordinator follow-up can then send that reply.
        return {'state': 'submitting', 'receipt_id': receipt_id, 'attempt_id': attempt_id,
                'arguments': {**arguments, 'message': message,
                              'kind': kind, 'delivery': ['web']}}


def retry(state_dir, identity, receipt_id, expected_state, confirmed=False, *, attempt_ref=None, revision=None):
    """Explicit operator retry; ambiguous outcomes require duplicate-send consent.

    Pinned to the exact attempt the person saw (reply_attempt_ref plus
    reply_revision, from retry_pin): after a retry went pending and uncertain
    again, a late replay of the first click cannot resend the newer attempt.
    """
    needs = ("side reply retry needs the receipt's reply_revision and reply_attempt_ref; "
             'refresh before retry')
    if (type(revision) is not int or revision < 0
            or attempt_ref is not None and (not isinstance(attempt_ref, str) or PIN_REF.fullmatch(attempt_ref) is None)):
        raise WorkPlanError(needs)
    inbox = SideIntakeInbox(state_dir, identity)
    with exclusive_file_lock(inbox._event_path('locks', receipt_id)):
        row = inbox._load(receipt_id)
        if not row or row.get('stage') != 'processed':
            raise WorkPlanError('processed side decision required')
        pin = retry_pin(row)
        if attempt_ref is None and 'reply_attempt_ref' in pin:
            raise WorkPlanError(needs)
        current = row.get('outbox', {}).get('state') or row.get('result', {}).get('delivery', 'pending')
        if current != expected_state or pin != {'reply_revision': revision, **({'reply_attempt_ref': attempt_ref} if attempt_ref else {})}:
            raise WorkPlanError('side delivery changed; refresh before retry')
        if current not in ('failed', 'route_unavailable', 'uncertain', 'submitting'):
            raise WorkPlanError('this delivery cannot be retried')
        if ((row.get('route') or {}).get('source_kind') == 'external_event'
                and _closed_source_reply(row, _reply_original(inbox, row))):
            raise WorkPlanError('automatic replies to completed unmentioned threads cannot be retried')
        if current in ('uncertain', 'submitting') and confirmed is not True:
            raise WorkPlanError('unknown send outcome: explicit duplicate-send confirmation required')
        row.setdefault('delivery_retries', []).append({'previous': dict(row.get('outbox', {})),
            'previous_delivery': current, 'duplicate_send_confirmed': confirmed is True, 'at': time.time()})
        row['outbox'] = {'state': 'pending'}
        row['result']['delivery'] = 'pending'
        inbox._save_file(inbox._event_path('receipts', receipt_id), row)
        # Operator surfaces (REST, web, ctl, the pane): the bounded redacted row
        # GET /side lists, with the new delivery and pins; never the raw record.
        return SideIntakeInbox._public_summary(receipt_id, row, now=time.time())


def _pure_answer(result):
    """166788 H6: an answer (status or info) that is the person's whole reply."""
    return (result.get('action') == 'answer' and result.get('kind') in ('status', 'info')
            and result.get('ask_main') is not True and not result.get('relay')
            and not result.get('complaint'))


def _owe_answer_completion(row, receipt_id, config):
    """After a pure answer's public reply is submitted, plan its completed status."""
    result = row.get('result') or {}
    if row.get('source_status') or not _pure_answer(result):
        return False
    from .side_reply_connector import answer_completion_plan
    plan = answer_completion_plan(config or {}, row.get('route') or {}, row.get('text', ''), receipt_id,
                                  result.get('work_ack_target'))
    if not plan:
        return False
    row['source_status'] = {'plan': plan, 'phase': 'completed', 'state': 'pending'}
    return True


def record(state_dir, identity, receipt_id, state, *, attempt_id, source_status=False, message_id=None, config=None):
    if state not in ('submitted', 'uncertain', 'failed'):
        raise WorkPlanError('invalid side delivery state')
    inbox = SideIntakeInbox(state_dir, identity)
    with exclusive_file_lock(inbox._event_path('locks', receipt_id)):
        row = inbox._load(receipt_id)
        if source_status:
            job = (row or {}).get('source_status', {})
            if not attempt_id or job.get('attempt_id') != attempt_id or job.get('state') not in ('submitting', 'uncertain'):
                raise WorkPlanError('stale source status attempt')
            # 166788 H6 (Daniel 167049): registering a request on the board is
            # not doing it. Its memo says so (side_source_registered_memo), so a
            # create's status stops at the ACK. Only a pure answer's completed
            # phase (planned after its reply was sent) writes completed.
            job['state'] = state
            if state == 'submitted' and job.get('phase') == 'completed':
                job['completed_at'] = time.time()
            inbox._save_file(inbox._event_path('receipts', receipt_id), row)
            return inbox._receipt(receipt_id, row, duplicate=False)
        if not row or row.get('outbox', {}).get('state') != 'submitting':
            raise WorkPlanError('side send was not prepared')
        if not attempt_id or row['outbox'].get('attempt_id') != attempt_id:
            raise WorkPlanError('stale side reply attempt')
        failure_reply = row['outbox'].get('failure_reply') is True
        row['outbox'] = {'state': state, 'updated_at': time.time(), 'attempt_id': attempt_id,
                         **({'failure_reply': True} if failure_reply else {})}
        if failure_reply:
            inbox._save_file(inbox._event_path('pending', receipt_id), row)
            return inbox._receipt(receipt_id, row, duplicate=False)
        row['result']['delivery'] = state
        owed = False
        if state == 'submitted':
            # 166788 H5: the public reply's own message id, when the send named one.
            from .side_reply_connector import _walkie_id
            sent = _walkie_id(message_id)
            if sent:
                row['result']['public_reply_message_id'] = sent
            owed = _owe_answer_completion(row, receipt_id, config)
        inbox._save_file(inbox._event_path('receipts', receipt_id), row)
        receipt = inbox._receipt(receipt_id, row, duplicate=False)
        return {**receipt, 'source_status_owed': True} if owed else receipt
