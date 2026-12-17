"""Guard diagnostics preserve caller contracts and use managed recovery texts."""
import unittest
from ciel_runtime_support.work_guard_diagnostics import diagnose_exception, format_diagnostic
from ciel_runtime_support.work_parallel_primitives import WorkParallelConflict


class GuardDiagnosticTests(unittest.TestCase):
    def test_version_prefix_and_real_tools(self):
        error = WorkParallelConflict('state changed; reread')
        diagnostic = diagnose_exception(error)
        self.assertEqual('state changed; reread', format_diagnostic(diagnostic).splitlines()[0])
        self.assertTrue(diagnostic.retryable)
        self.assertEqual('work_guard_version', diagnostic.code)
        self.assertEqual(['work_status', 'work_parallel_status'],
                         [x['tool'] for x in diagnostic.recovery_tools])
        self.assertTrue(diagnostic.recovery_steps)

    def test_unavailable_never_discloses_original(self):
        diagnostic = diagnose_exception(ValueError('private token fixture-SECRET'), unavailable=True)
        self.assertNotIn('SECRET', str(diagnostic.to_dict()))
        self.assertEqual('Work state unreadable', diagnostic.message)

    def test_blocked_is_not_misclassified_as_lock_busy(self):
        diagnostic = diagnose_exception(ValueError('item is blocked'))
        self.assertEqual('work_guard_refused', diagnostic.code)
        self.assertFalse(diagnostic.retryable)

    def test_workspace_points_to_diagnose_not_unproven_release(self):
        diagnostic = diagnose_exception(ValueError('stale completion workspace snapshot; result retained'))
        self.assertEqual('fork_diagnose', diagnostic.recovery_tools[0]['args']['event'])
        self.assertIn('lease_id', diagnostic.recovery_tools[0]['args'])
        self.assertFalse(diagnostic.retryable)


    def test_migration_block_explains_quiescence_and_storage_checks(self):
        diagnostic = diagnose_exception(ValueError('migration_blocked: Side legacy writers must be quiesced; source preserved'))
        text = format_diagnostic(diagnostic)
        self.assertEqual('work_guard_migration', diagnostic.code)
        self.assertTrue(text.startswith('migration_blocked:'))
        self.assertIn('work_storage', text)
        self.assertIn('원본 JSON', text)
        self.assertFalse(diagnostic.retryable)

    def test_storage_refusal_points_to_storage_tools(self):
        from ciel_runtime_support.work_storage_application import StorageRequestError
        diagnostic = diagnose_exception(StorageRequestError('storage reclaim changes stored state; repeat with confirmed=true'))
        text = format_diagnostic(diagnostic)
        self.assertEqual('work_guard_storage', diagnostic.code)
        self.assertTrue(text.startswith('storage reclaim changes stored state'))
        self.assertEqual(['work_storage', 'work_storage'], [x['tool'] for x in diagnostic.recovery_tools])
        self.assertIn('confirmed=true', text)
        self.assertFalse(diagnostic.retryable)

    def test_plan_conflict_and_stale_messages_are_retryable_version_guards(self):
        from ciel_runtime_support.work_plan_store import WorkPlanConflict
        for exc in (WorkPlanConflict('work plan changed'), ValueError('side delivery changed; refresh before retry')):
            diagnostic = diagnose_exception(exc)
            self.assertEqual('work_guard_version', diagnostic.code)
            self.assertTrue(diagnostic.retryable)
            self.assertEqual(str(exc), format_diagnostic(diagnostic).splitlines()[0])

    def test_capacity_guard_directs_to_storage_inspection_and_maintenance(self):
        from ciel_runtime_support.work_plan_tree import WorkPlanCapacityError
        for exc in (WorkPlanCapacityError('no unfinished-node slot'), ValueError('coordination byte limit')):
            diagnostic = diagnose_exception(exc)
            self.assertEqual('work_guard_capacity', diagnostic.code)
            self.assertFalse(diagnostic.retryable)
            self.assertEqual(['work_storage', 'work_storage', 'work_status'],
                             [x['tool'] for x in diagnostic.recovery_tools])
            self.assertEqual(str(exc), format_diagnostic(diagnostic).splitlines()[0])

    def test_permission_work_mode_and_side_guards_use_specific_managed_guidance(self):
        perm = diagnose_exception(ValueError('invalid or revoked worker capability'))
        self.assertEqual('work_guard_permission', perm.code)
        self.assertEqual(['work_status'], [x['tool'] for x in perm.recovery_tools])
        self.assertIn('인증', perm.reason)

        mode = diagnose_exception(ValueError('Work is off; handoff mutation denied'))
        self.assertEqual('work_guard_work_mode', mode.code)
        self.assertEqual(['work_status', 'work_mode_set'], [x['tool'] for x in mode.recovery_tools])

        side = diagnose_exception(ValueError('side code path escapes the workspace'))
        self.assertEqual('work_guard_side', side.code)
        self.assertEqual(['work_status'], [x['tool'] for x in side.recovery_tools])
        self.assertTrue(format_diagnostic(side).startswith('side code path escapes the workspace'))

    def test_side_disabled_does_not_recommend_enabling_work_mode(self):
        diagnostic = diagnose_exception(ValueError('side processing is disabled'))
        self.assertEqual('work_guard_side', diagnostic.code)
        self.assertNotIn('work_mode_set', [row['tool'] for row in diagnostic.recovery_tools])
        action = diagnostic.recovery_tools[-1]
        self.assertEqual({'tool': 'work_live_settings', 'args': {
            'key': 'work_side_intake_enabled', 'value': 'on'}}, action)
        self.assertNotIn('임의로 켜지', format_diagnostic(diagnostic))
        self.assertIn('ciel-runtimectl work set', format_diagnostic(diagnostic))
        # Execute the suggested key/value through the actual settings service.
        from ciel_runtime_support.work_live_settings import settings
        config = {'work_side_intake': {'enabled': False}}
        saved = []
        settings(config, action['args'], save=lambda value: saved.append(value.copy()))
        self.assertTrue(config['work_side_intake']['enabled'])
        self.assertEqual(1, len(saved))

    def test_handoff_format_points_to_retry_or_manual_reporting_not_side(self):
        diagnostic = diagnose_exception(ValueError('handoff done'))
        message = format_diagnostic(diagnostic)
        self.assertEqual('work_guard_report_format', diagnostic.code)
        self.assertTrue(diagnostic.retryable)
        self.assertEqual((), diagnostic.recovery_tools)
        self.assertIn('같은 리스·같은 event의 work_parallel_report', message)
        self.assertIn('completion)를 handoff로 바꾸지', message)
        self.assertIn('detail.workspace는 생략하거나 null', message)
        self.assertIn('저널', message)
        self.assertNotIn('work_side_intake_enabled', message)

    def test_completion_artifact_format_has_corrective_not_status_recovery(self):
        for message in (
            'completion artifact must be only the 64-character lowercase SHA-256 hex '
            'digest of the result; put file paths in evidence',
            'artifact SHA256 required',
        ):
            with self.subTest(message=message):
                diagnostic = diagnose_exception(ValueError(message))
                text = format_diagnostic(diagnostic)
                self.assertEqual('work_guard_artifact_format', diagnostic.code)
                self.assertTrue(diagnostic.retryable)
                self.assertEqual((), diagnostic.recovery_tools)
                self.assertEqual(message, text.splitlines()[0])
                for required in ('git rev-parse HEAD', '40', '64', 'Get-FileHash',
                                 'hashlib', '실제 파일', '같은 리스·같은 event',
                                 'work_parallel_report', 'evidence', 'handoff로 바꾸지',
                                 '같은 잘못된 artifact'):
                    self.assertIn(required, text)
                self.assertNotIn('Recovery tool: work_status', text)

    def test_artifact_format_does_not_swallow_other_completion_refusals(self):
        for message in ('completion evidence required', 'artifact does not match workflow evidence',
                        'completion has no bound worktree; omit detail.workspace or set it to null'):
            self.assertNotEqual('work_guard_artifact_format', diagnose_exception(ValueError(message)).code)

    def test_missing_identity_does_not_suggest_repeating_the_same_read(self):
        diagnostic = diagnose_exception(ValueError('conversation identity is unavailable; no shared Work fallback is allowed'))
        self.assertEqual('work_guard_identity', diagnostic.code)
        self.assertFalse(diagnostic.retryable)
        self.assertEqual((), diagnostic.recovery_tools)
        self.assertIn('ciel-runtimectl work status --session', format_diagnostic(diagnostic))

    def test_every_diagnostic_recovery_tool_is_a_registered_work_tool(self):
        from ciel_runtime_support.work_mode_launch import WORK_TOOL_NAMES
        from ciel_runtime_support.work_plan_tree import WorkPlanCapacityError
        from ciel_runtime_support.work_storage_application import StorageRequestError
        samples = (
            WorkParallelConflict('state changed; reread'),
            ValueError('Work ledger busy; reread and retry'),
            ValueError('stale completion workspace snapshot; result retained'),
            ValueError('migration_blocked: live router'),
            StorageRequestError('storage backup changes stored state'),
            WorkPlanCapacityError('unfinished-node capacity'),
            ValueError('coordinator required'),
            ValueError('Work is off; handoff mutation denied'),
            ValueError('side receipt missing'),
            ValueError('item is blocked'),
        )
        for sample in samples:
            for unavailable in (False, True):
                diag = diagnose_exception(sample, unavailable=unavailable)
                for row in diag.recovery_tools:
                    self.assertIn(row['tool'], WORK_TOOL_NAMES, (diag.code, row))


if __name__ == '__main__':
    unittest.main()
