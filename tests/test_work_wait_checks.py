"""Explicit wait checks never interpret legacy prose or mutate state."""
import copy
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.work_application import WorkApplication
from ciel_runtime_support.work_parallel import default_policy
from ciel_runtime_support.work_parallel_primitives import WorkParallelError
from ciel_runtime_support.work_parallel_receipts import _validate_detail
from ciel_runtime_support.work_plan_store import session_work_plan_store
from ciel_runtime_support.work_wait_checks import evaluate_waits


def default_document():
    return dict(schema=1, version=0, policy=default_policy(), leases={}, launches=[])


def check(kind, **fields):
    return {'version': 1, 'kind': kind, **fields}


def hint(typed=None):
    value = {'condition': 'Exact prerequisite satisfied', 'lookup': 'Read the exact source'}
    if typed is not None:
        value['check'] = typed
    return value


class TypedWaitChecksTests(unittest.TestCase):
    def setUp(self):
        self.doc = tree.empty_document()
        self.root = tree.add_node(self.doc, None, 'Goal')
        self.dep = tree.add_node(self.doc, self.root, 'Dependency')
        self.wait = tree.add_node(self.doc, self.root, 'Wait')

    def record(self, typed=None, **kwargs):
        tree.update_node(self.doc, self.wait, waiting_on='Prerequisite', release_hint=hint(typed), **kwargs)

    def observation(self, **kwargs):
        rows = evaluate_waits(self.doc, **kwargs)
        return next(row for row in rows if row['item_id'] == self.wait)

    def test_legacy_free_text_that_names_done_item_is_not_interpreted(self):
        tree.update_node(self.doc, self.dep, status='done', evidence='verified')
        self.record()
        node = next(n for n in self.doc['nodes'] if n['id'] == self.wait)
        node['waiting_on'] = self.dep + ' done AND external approval'
        before = copy.deepcopy(self.doc)
        observed = self.observation()
        self.assertIsNone(observed['met'])
        self.assertNotIn('release_proposal', observed)
        self.assertEqual(before, self.doc)
        self.assertEqual(node['release_hint'], tree.normalize_document(self.doc)['nodes'][-1]['release_hint'])

    def test_exact_item_completion_observed_but_never_automatically_cleared(self):
        self.record(check('item_done', item_id=self.dep), status='blocked')
        self.assertIs(self.observation()['met'], False)
        tree.update_node(self.doc, self.dep, status='done', evidence='verified')
        before = copy.deepcopy(self.doc)
        result = self.observation()
        self.assertIs(result['met'], True)
        self.assertEqual(self.dep, result['evidence']['item_id'])
        proposal = result['release_proposal']
        self.assertEqual(self.wait, proposal['id'])
        self.assertEqual('blocked', proposal['status'])
        self.assertEqual('Prerequisite', proposal['waiting_on'])
        self.assertEqual(self.doc['version'], proposal['expected_version'])
        self.assertEqual(before, self.doc)
        proposal['release_hint']['check']['item_id'] = 'other'
        self.assertEqual(self.dep, self.observation()['check']['item_id'])

    def test_missing_target_or_external_compound_is_unknown(self):
        self.record(check('item_done', item_id='n99999'))
        self.assertIsNone(self.observation()['met'])
        tree.update_node(self.doc, self.dep, status='done', evidence='verified')
        external = check('external', source='ci', target='https://ci.example/runs/42')
        self.record(check('all', checks=[check('item_done', item_id=self.dep), external]))
        row = self.observation()
        self.assertIsNone(row['met'])
        self.assertNotIn('release_proposal', row)
        self.assertEqual(external['target'], row['evidence']['checks'][1]['evidence']['target'])
        # Even when another prerequisite is false, missing external evidence is
        # unknown, not a machine assertion about the entire compound condition.
        self.record(check('all', checks=[check('item_done', item_id=self.wait), external]))
        self.assertIsNone(self.observation()['met'])

    def test_internal_compound_requires_every_exact_condition(self):
        self.record(check('all', checks=[check('item_done', item_id=self.dep),
                                        check('urgent_released', root_id=self.root)]))
        self.assertIs(self.observation()['met'], False)
        tree.update_node(self.doc, self.dep, status='done', evidence='verified')
        self.assertIs(self.observation()['met'], True)

    def test_urgent_release_uses_actual_scheduler_hold_not_only_flag(self):
        self.doc['nodes'][0]['urgent'] = True
        self.record(check('urgent_released', root_id=self.root))
        # Dependency is runnable, so the urgent root still holds other goals.
        self.assertIs(self.observation()['met'], False)
        tree.update_node(self.doc, self.dep, waiting_on='External signal')
        # With no runnable leaves, the scheduler lets independent goals run.
        self.assertIs(self.observation()['met'], True)
        self.record(check('urgent_released', root_id=self.dep))
        self.assertIsNone(self.observation()['met'])
        self.record(check('urgent_released', root_id='n99999'))
        self.assertIsNone(self.observation()['met'])

    def test_urgent_changed_active_goal_and_done_root_release_only_named_hold(self):
        self.doc['nodes'][0]['urgent'] = True
        self.record(check('urgent_released', root_id=self.root))
        other = tree.add_node(self.doc, None, 'Other')
        tree.select_root(self.doc, other, user_requested=True)
        self.assertIs(self.observation()['met'], True)
        # A different urgent hold does not mean this named one still holds.
        next(n for n in self.doc['nodes'] if n['id'] == other)['urgent'] = True
        self.assertIs(self.observation()['met'], True)

    def test_external_target_is_required_for_explicit_use_and_preserved(self):
        typed = check('external', source='messages', target='channel-7/thread-8/message-9')
        self.record(typed)
        normalized = tree.normalize_document(self.doc)
        self.assertEqual(typed, normalized['nodes'][-1]['release_hint']['check'])
        row = self.observation()
        self.assertIsNone(row['met'])
        self.assertEqual(typed['target'], row['evidence']['target'])
        for bad in ({'version': 1, 'kind': 'external', 'source': 'messages'},
                    check('external', source='messages', target=''),
                    check('external', source='messages', target='a\nb'),
                    check('external', source='messages', target='a\x00b')):
            with self.subTest(bad=bad), self.assertRaises(tree.WorkPlanError):
                tree.normalize_release_hint(hint(bad))

    def test_invalid_explicit_contract_is_refused_without_mutation(self):
        invalid = [check('item_done', item_id=''), check('capacity_available', priority='P0'),
                   {'version': True, 'kind': 'item_done', 'item_id': self.dep},
                   {'version': 2, 'kind': 'item_done', 'item_id': self.dep},
                   {'version': 1, 'kind': 'item_done', 'item_id': self.dep, 'extra': True},
                   check('all', checks=[]), check('all', checks=[check('all', checks=[check('item_done', item_id=self.dep)])])]
        for bad in invalid:
            before = copy.deepcopy(self.doc)
            with self.subTest(bad=bad), self.assertRaises(tree.WorkPlanError):
                self.record(bad)
            self.assertEqual(before, self.doc)
        self.assertEqual(hint(), tree.normalize_release_hint(hint()))

    def test_unknown_future_check_in_raw_observation_is_never_proposed(self):
        self.record()
        next(n for n in self.doc['nodes'] if n['id'] == self.wait)['release_hint']['check'] = {'version': 2}
        self.assertIsNone(self.observation()['met'])
        self.assertNotIn('release_proposal', self.observation())

    def test_capacity_requires_complete_exact_observations(self):
        self.record(check('capacity_available', priority='P3'))
        ledger = default_document()
        for kwargs in ({}, {'ledger': ledger, 'scope': 'claude:test', 'total_limit': 2},
                       {'ledger': ledger, 'scope': 'claude:test', 'excluded_lease_ids': set()},
                       {'ledger': {}, 'scope': 'claude:test', 'total_limit': 2, 'excluded_lease_ids': set()}):
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(self.observation(**kwargs)['met'])
        kwargs = dict(ledger=ledger, scope='claude:test', total_limit=2, excluded_lease_ids=set())
        self.assertIs(self.observation(**kwargs)['met'], True)
        ledger['policy']['paused'] = True
        self.assertIs(self.observation(**kwargs)['met'], False)

    @staticmethod
    def lease(ident, scope, priority):
        return {'id': ident, 'scope': scope, 'item_id': ident, 'priority': priority, 'created_at': 1,
                'role': 'worker', 'mode': 'fork', 'plan_version': 1, 'state': 'reserved', 'host_id': None,
                'slot': True, 'usage': 0, 'artifact': None, 'rework': 0, 'evidence': None,
                'idle_proof': None, 'cleanup_proof': None}

    def test_capacity_is_scope_local_counts_total_and_excludes_exact_p0(self):
        self.record(check('capacity_available', priority='P3'))
        ledger = default_document()
        ledger['policy']['priority_limits']['P3'] = 2
        ledger['leases'] = {
            'a': self.lease('a', 'claude:test', 'P3'),
            'b': self.lease('b', 'claude:test', 'P2'),
            'other': self.lease('other', 'claude:other', 'P3')}
        kwargs = dict(ledger=ledger, scope='claude:test', total_limit=2, excluded_lease_ids=set())
        self.assertIs(self.observation(**kwargs)['met'], False)
        kwargs['excluded_lease_ids'] = {'b'}
        row = self.observation(**kwargs)
        self.assertIs(row['met'], True)
        self.assertEqual(1, row['evidence']['active'])
        self.assertEqual(1, row['evidence']['total_active'])
        ledger['policy']['priority_limits']['P3'] = 1
        self.assertIs(self.observation(**kwargs)['met'], False)

    def test_question_receipts_accept_additive_check_and_keep_legacy(self):
        detail = {'question': 'Which source?', 'blocking_todos': [self.wait], 'decision_needed': 'Source',
                  'waiting_on': 'Prerequisite', 'release_hint': hint()}
        _validate_detail('question', detail)
        detail['release_hint'] = hint(check('external', source='message', target='42'))
        _validate_detail('question', detail)
        detail['release_hint']['check']['target'] = ''
        with self.assertRaises(WorkParallelError):
            _validate_detail('question', detail)

    def test_structured_checks_roundtrip_through_application_and_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = session_work_plan_store(Path(tmp), 'claude:typed')
            app = WorkApplication(store, approval_ask=False)
            typed = check('external', source='ci', target='https://ci.example/runs/42')
            result = app.command('plan_set', {'goal': 'Ship', 'expected_version': 0,
                                 'children': [{'title': 'CI', 'waiting_on': 'Run 42',
                                               'release_hint': hint(typed)}]}, 'typed-plan')
            doc = store.read()
            leaf = next(n for n in doc['nodes'] if n['parent_id'])
            self.assertEqual(typed, leaf['release_hint']['check'])
            self.assertIsNone(evaluate_waits(doc)[0]['met'])
            app.command('node_update', {'id': leaf['id'], 'waiting_on': '',
                                       'expected_version': result['version']}, 'typed-clear')
            self.assertEqual([], evaluate_waits(store.read()))
            self.assertNotIn('release_hint', next(n for n in store.read()['nodes'] if n['id'] == leaf['id']))

    def test_schemas_expose_same_versioned_contract(self):
        from ciel_runtime_support.work_mcp_tools import _RELEASE_HINT
        from ciel_runtime_support.work_parallel_schemas import schemas
        self.assertIn('check', _RELEASE_HINT['properties'])
        report = next(row for row in schemas() if row['name'] == 'work_parallel_report')
        self.assertEqual(_RELEASE_HINT, report['inputSchema']['properties']['detail']['properties']['release_hint'])
        typed = _RELEASE_HINT['properties']['check']
        self.assertEqual(['external', 'item_done', 'capacity_available', 'urgent_released', 'all'],
                         typed['properties']['kind']['enum'])
        self.assertNotIn('all', typed['properties']['checks']['items']['properties']['kind']['enum'])
        self.assertNotIn('checks', typed['properties']['checks']['items']['properties'])
        # No oneOf/anyOf: no other tool schema here uses them.
        self.assertNotIn('oneOf', str(_RELEASE_HINT))
        self.assertNotIn('anyOf', str(_RELEASE_HINT))


class GateWaitCheckMcpTests(unittest.TestCase):
    """The router's gate checker (work_side_gate_check) carries each item's wait check."""
    IDENTITY = 'claude:typed-gate'
    HOST = {'token': 'x' * 40, 'agent_id': None}

    def setUp(self):
        import json
        from unittest.mock import patch
        from ciel_runtime_support.work_mcp_tools import dispatch_work_tool
        from ciel_runtime_support.work_parallel import WorkParallelStore
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'state'
        self.config = {'work_mode': True, 'work_parallel_host': {'token': 'x' * 40}}
        # The ledger the capacity check reads is this test's own, never the device one.
        ledger = WorkParallelStore(Path(tmp.name) / 'ledger' / 'work-parallel.json')
        started = patch('ciel_runtime_support.work_parallel_mcp.ledger', return_value=ledger)
        started.start()
        self.addCleanup(started.stop)
        self.json = json
        self.dispatch_tool = dispatch_work_tool

    def dispatch(self, name, args):
        return self.dispatch_tool(1, name, {'session_id': self.IDENTITY, '_host': self.HOST, **args},
                                  load_config=lambda: self.config, state_dir=self.root,
                                  respond=lambda _id, text, error=False: {'text': text, 'error': error})

    def call(self, **args):
        response = self.dispatch('work_side_gate_check', args)
        self.assertFalse(response['error'], response)
        return self.json.loads(response['text'])

    def poll(self):
        return self.call(operation='poll', idle=True, activity_epoch='a', fork_epoch='f', forks=[])

    def test_gate_manifest_status_and_report_carry_typed_checks_without_releasing(self):
        from unittest.mock import patch
        external = check('external', source='github', target='https://github.com/org/repo/actions/runs/42/attempts/1')
        store = session_work_plan_store(self.root, self.IDENTITY)
        ids = {}

        def seed(doc):
            root = tree.set_plan(doc, {'title': 'Goal', 'children': [{'title': 'Dependency'}]}, None)
            ids['dep'] = next(n['id'] for n in doc['nodes'] if n['parent_id'] == root)
            ids['done'] = tree.add_node(doc, root, 'After dependency', waiting_on='Dependency done',
                                        release_hint=hint(check('item_done', item_id=ids['dep'])))
            ids['ci'] = tree.add_node(doc, root, 'After CI', waiting_on='CI run 42',
                                      release_hint=hint(external))
            ids['slot'] = tree.add_node(doc, root, 'After a P3 slot', waiting_on='P3 slot',
                                        release_hint=hint(check('capacity_available', priority='P3')))
            ids['compound'] = tree.add_node(doc, root, 'After dependency and CI', waiting_on='Dependency and CI',
                                            release_hint=hint(check('all', checks=[
                                                check('item_done', item_id=ids['dep']), external])))
            ids['legacy'] = tree.add_node(doc, root, 'Legacy', waiting_on=ids['dep'] + ' done',
                                          release_hint=hint())
            tree.update_node(doc, ids['dep'], status='done', evidence='verified')
        store.transaction(seed)
        before = store.read()
        with patch('time.time', return_value=1000):
            self.poll()
        with patch('time.time', return_value=1600):
            self.assertEqual('instructions_required', self.poll()['state'])
            inventory = {row['id']: row['wait_check'] for row in
                         self.call(operation='instruction-page', epoch=0)['items']}
            status = self.call(operation='status')
            self.call(operation='instructions', epoch=0, text='Read every exact target.',
                      expected_version=status['version'])
            ready = self.poll()
        self.assertEqual('ready', ready['state'])
        page = {row['id']: row['wait_check'] for row in
                self.call(operation='page', round_id=ready['round_id'])['items']}
        status = self.call(operation='status')
        self.assertEqual(inventory, page)
        # Router-evaluated waits (board facts, this session's own ledger) are not
        # the checker actor's work: its manifest holds only what an AI must look up.
        self.assertEqual({ids['ci'], ids['compound'], ids['legacy']}, set(page))
        self.assertEqual(2, ready['auto_checked'])
        self.assertEqual(2, status['auto_checked'])
        # The actor and main see the exact external lookup target as recorded.
        self.assertEqual((None, external['target']), (page[ids['ci']]['met'], page[ids['ci']]['evidence']['target']))
        # A compound with an external part, and legacy prose, stay unverified.
        self.assertIsNone(page[ids['compound']]['met'])
        self.assertIsNone(page[ids['legacy']]['met'])
        self.assertNotIn('release_proposal', page[ids['legacy']])
        # Main still sees every typed check, router-evaluated ones included.
        self.assertEqual({'met': 2, 'unmet': 0, 'unverified': 3, 'proposals': [ids['done'], ids['slot']]},
                         status['wait_checks'])
        entries = [{'item_id': ident, 'finding': 'f', 'evidence': 'e', 'source': 'fixture',
                    'checked_at': '2099-01-01T00:00:00Z', 'observed': 'fixture'} for ident in page]
        self.call(operation='report', round_id=ready['round_id'], entries=entries)
        self.call(operation='finish', round_id=ready['round_id'])
        report_page = self.call(operation='report-page', round_id=ready['round_id'])
        report = {row['item_id']: row for row in report_page['entries']}
        auto = {row['item_id']: row['wait_check'] for row in report_page['auto_wait_checks']}
        self.assertEqual({ids['done'], ids['slot']}, set(auto))
        self.assertIs(True, auto[ids['done']]['met'])
        self.assertIs(True, auto[ids['slot']]['met'])
        self.assertEqual(0, auto[ids['slot']]['evidence']['total_active'])
        proposal = auto[ids['done']]['release_proposal']
        self.assertEqual((ids['done'], 'Dependency done', before['version']),
                         (proposal['id'], proposal['waiting_on'], proposal['expected_version']))
        self.assertNotIn('release_proposal', report[ids['ci']]['wait_check'])
        # Nothing was released: every wait is still on the board.
        after = store.read()
        self.assertEqual(before['version'], after['version'])
        self.assertEqual({ident: before_node['waiting_on'] for ident, before_node in
                          ((n['id'], n) for n in before['nodes']) if before_node['waiting_on']},
                         {n['id']: n['waiting_on'] for n in after['nodes'] if n['waiting_on']})
        # Main uses the existing explicit clear path with the proposal's version.
        response = self.dispatch('work_node_update', {'id': proposal['id'], 'clear_wait': True,
                                                      'expected_version': proposal['expected_version']})
        self.assertFalse(response['error'], response)
        self.assertEqual('', next(n for n in store.read()['nodes'] if n['id'] == ids['done'])['waiting_on'])


if __name__ == '__main__':
    unittest.main()
