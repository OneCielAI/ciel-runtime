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


if __name__ == '__main__':
    unittest.main()
