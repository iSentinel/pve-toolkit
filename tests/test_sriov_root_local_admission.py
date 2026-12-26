"""Root-local admission tests using only disposable state and mocked hardware."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import jobs
from pve_toolkit_sriov import backups, cli, ctl, reboot_state, service, workflow
from pve_toolkit_sriov import writer_lock, runtime, preflight_core, state_init


class DisposableNode(unittest.TestCase):
    """Play a node with its SR-IOV state in a temporary folder."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / 'jobs'
        self.directory.mkdir(mode=0o700)
        self.manager = jobs.JobManager(self.directory)
        self.addCleanup(self.manager.executor.shutdown)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for module, name, value in (
            (jobs, 'JOB_DIR', self.directory),
            (writer_lock, 'LOCK_PATH', self.root / 'writer.lock'),
            (writer_lock, 'PUBLICATION_MARKER', self.manager.marker),
            (reboot_state, 'RECOVERY_MARKER', self.root / 'recovery.json'),
            (backups, 'BACKUP_DIR', self.root / 'backups'),
            (state_init, 'MARKER', self.root / 'sriov-state.json'),
            (state_init, 'CONFIG_DIR', self.root / 'etc'),
        ):
            self.stack.enter_context(patch.object(module, name, value))
        # The test folder plays a node whose state was already set up.
        state_init.adopt(self.root)
        self.args = ctl.build_parser().parse_args(
            ['apply', '0000:01:00.0', '--vfs', '4'])

    def record(self, number, state='success'):
        """Write one fixture record with an independent identifier."""
        job = jobs.Job(f'{number:032x}', 'adapter-apply', 'root@pam',
                       state, '2026-11-29', '2026-11-29')
        self.manager._save(job)


class RootLocalAdmission(DisposableNode):
    """Exercise CLI entry points without real host changes."""

    def assert_held(self):
        """Neither apply planning nor boot restore may run while held."""
        with patch.object(ctl, 'build_plan') as plan, \
             patch.object(ctl, 'restore_all') as restore:
            with self.assertRaises(RuntimeError):
                ctl._dispatch(self.args)
            with self.assertRaises(RuntimeError):
                ctl._restore_cli()
            plan.assert_not_called()
            restore.assert_not_called()

    def test_old_unresolved_job_blocks_both_paths(self):
        self.record(0, 'running')
        for number in range(1, 52):
            self.record(number)
        self.assert_held()

    def test_malformed_record_blocks_both_paths(self):
        (self.directory / ('a' * 32 + '.json')).write_text('invalid')
        self.assert_held()

    def test_publication_and_recovery_markers_block(self):
        for marker in (self.manager.marker, reboot_state.RECOVERY_MARKER,
                       backups.BACKUP_DIR / 'restore-intent.json'):
            marker.parent.mkdir(exist_ok=True)
            marker.symlink_to('/nonexistent')
            self.assert_held()
            self.assertTrue(marker.is_symlink())
            marker.unlink()

    def test_apply_plans_and_executes_inside_lock(self):
        self.record(1)
        plan = Mock()
        result = ctl.ApplyResult('0000:01:00.0', 'eth0', False, False, False,
                                 'fixture result')
        def check_lock(value):
            self.assertTrue(getattr(writer_lock._LOCAL, 'held', {}))
            return value
        with patch.object(ctl, 'build_plan', side_effect=lambda _: check_lock(plan)), \
             patch.object(ctl, 'apply_plan', side_effect=lambda _: check_lock(result)):
            self.assertEqual(ctl._dispatch(self.args), {**result.to_dict(), 'ok': True})
        self.assertFalse(getattr(writer_lock._LOCAL, 'held', {}))

    def test_clean_boot_restore_keeps_existing_callback(self):
        self.directory.rmdir()
        with patch.object(ctl, 'restore_all', return_value={'ok': True}) as restore:
            self.assertEqual(ctl._restore_cli(), {'ok': True})
            restore.assert_called_once_with()
        self.assertFalse(self.directory.exists())

    def test_read_only_plan_not_held(self):
        self.manager.marker.touch()
        args = ctl.build_parser().parse_args(['plan', '0000:01:00.0', '--vfs', '4'])
        with patch.object(ctl, 'build_plan') as plan:
            plan.return_value.to_dict.return_value = {'plan': True}
            self.assertEqual(ctl._dispatch(args), {'plan': True})

    def test_retired_entrypoints_preserve_evidence(self):
        marker = self.root / 'reboot.json'
        marker.write_text('retained')
        with patch.object(reboot_state, 'REBOOT_MARKER', marker):
            for function, args in (
                (cli._run_selected_mode, (Mock(),)),
                (workflow.run_interactive, ()),
                (workflow.run_noninteractive, ([],)),
                (service.create_service, (Mock(),)),
                (service.remove_service, ('eth0',)),
                (reboot_state.clear_reboot_required, ()),
            ):
                with self.assertRaises(RuntimeError):
                    function(*args)
        self.assertEqual(marker.read_text(), 'retained')

    def test_main_reports_hold_as_failure(self):
        self.manager.marker.touch()
        with patch.object(sys, 'argv', ['sriovctl', 'restore']), \
             patch.object(ctl.os, 'geteuid', return_value=0), \
             patch.object(ctl, '_log_to_journal'), \
             contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as exc:
                ctl.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertIn('"ok": false', output.getvalue())

    def test_success_clears_only_own_intent(self):
        def restore():
            self.assertEqual(self.manager.marker.read_text(),
                             'root-local:restore-all\n')
            with writer_lock.mutation_lock():
                pass
            return {'ok': True}
        with patch.object(ctl, 'restore_all', side_effect=restore):
            self.assertEqual(ctl._restore_cli(), {'ok': True})
        self.assertFalse(self.manager.marker.exists())

    def test_partial_restore_retains_intent(self):
        with patch.object(ctl, 'restore_all', return_value={'ok': False}):
            self.assertEqual(ctl._restore_cli(), {'ok': False})
        self.assertTrue(self.manager.marker.exists())
        self.assert_held()

    def test_exception_and_invalid_outcome_retain_intent(self):
        with patch.object(ctl, 'restore_all', side_effect=OSError('fixture')):
            with self.assertRaises(OSError):
                ctl._restore_cli()
        self.assertTrue(self.manager.marker.exists())
        self.manager.marker.unlink()  # fixture reset, not application behavior
        with patch.object(ctl, 'restore_all', return_value={'ok': 1}):
            with self.assertRaises(jobs.JobPublicationError):
                ctl._restore_cli()
        self.assertTrue(self.manager.marker.exists())

    def test_intent_fsync_failure_precedes_callback(self):
        with patch.object(jobs.os, 'fsync', side_effect=OSError('fixture')), \
             patch.object(ctl, 'restore_all') as restore:
            with self.assertRaises(OSError):
                ctl._restore_cli()
        restore.assert_not_called()
        self.assertTrue(self.manager.marker.exists())

    def test_intent_requires_default_lock(self):
        callback = Mock(return_value={'ok': True})
        with self.assertRaises(RuntimeError):
            jobs.execute_root_local_intent('restore-all', callback)
        callback.assert_not_called()
        self.assertFalse(self.manager.marker.exists())

    def test_real_process_exit_retains_intent(self):
        code = (
            'import os, sys\nfrom pathlib import Path\n'
            'from pve_toolkit_sriov import jobs, writer_lock, backups, reboot_state, state_init\n'
            'root=Path(sys.argv[1])\n'
            'state_init.MARKER=root/"sriov-state.json"\n'
            'jobs.JOB_DIR=root/"jobs"\n'
            'backups.BACKUP_DIR=root/"backups"\n'
            'reboot_state.RECOVERY_MARKER=root/"recovery.json"\n'
            'writer_lock.LOCK_PATH=root/"writer.lock"\n'
            'writer_lock.PUBLICATION_MARKER=root/"job-publication.pending"\n'
            'with writer_lock.mutation_lock():\n'
            '    jobs.execute_root_local_intent("restore-all", lambda: os._exit(17))\n'
        )
        env = dict(os.environ, PYTHONPATH=str(Path(jobs.__file__).parents[1]),
                   PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-c', code, str(self.root)],
                                env=env, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 17, result.stderr.decode())
        self.assertEqual(self.manager.marker.read_text(), 'root-local:restore-all\n')
        other = jobs.JobManager(self.directory)
        self.addCleanup(other.executor.shutdown)
        other.reconcile()
        self.assertFalse(other.admission_observation()['changes_allowed'])
        self.assert_held()

    def test_direct_restore_refused_before_udev(self):
        with patch.object(runtime, '_settle_udev') as settle:
            with self.assertRaisesRegex(RuntimeError, 'active admitted intent'):
                runtime.restore_all()
            settle.assert_not_called()

    def test_admitted_restore_cannot_disable_protection(self):
        with patch.object(runtime, '_settle_udev') as settle, writer_lock.mutation_lock():
            with self.assertRaisesRegex(RuntimeError, 'protection'):
                jobs.execute_root_local_intent('restore-all', lambda: runtime.restore_all(protect_running_vms=False))
            settle.assert_not_called()
        self.assertTrue(self.manager.marker.exists())

    def test_restore_scope_expires_after_callback(self):
        with patch.object(runtime, '_settle_udev'), patch.object(runtime, 'list_configs', return_value=[]):
            with writer_lock.mutation_lock():
                result = jobs.execute_root_local_intent('restore-all', runtime.restore_all)
                self.assertTrue(result['ok'])
                with self.assertRaises(RuntimeError):
                    runtime.restore_all()

    def test_replaced_intent_not_removed(self):
        def replace():
            marker = self.manager.marker
            marker.unlink()
            marker.write_text('root-local:restore-all\n')
            marker.chmod(0o600)
            return {'ok': True}
        with writer_lock.mutation_lock(), self.assertRaises(jobs.JobPublicationError):
            jobs.execute_root_local_intent('restore-all', replace)
        self.assertTrue(self.manager.marker.exists())

    def test_direct_intent_cannot_bypass_retained_jobs(self):
        self.record(0, 'running')
        callback = Mock()
        with writer_lock.mutation_lock(), self.assertRaises(jobs.JobObservationError):
            jobs.execute_root_local_intent('restore-all', callback)
        callback.assert_not_called()
        self.assertFalse(self.manager.marker.exists())

    def test_preflight_direct_and_runtime_paths_refused(self):
        with patch.object(preflight_core, 'inspect_preflight') as inspect:
            with self.assertRaisesRegex(RuntimeError, 'reviewed execution guard'):
                preflight_core.apply_preflight_repairs()
            with self.assertRaisesRegex(RuntimeError, 'admitted execution scope'):
                preflight_core.apply_preflight_repairs(execution_guard=lambda: None)
            with writer_lock.execution_scope(lambda: None):
                with self.assertRaisesRegex(RuntimeError, 'separate reviewed operation'):
                    preflight_core.apply_preflight_repairs(runtime_restore=True, execution_guard=lambda: None)
            inspect.assert_not_called()

    def test_failed_pf_stops_batch_and_retains_intent(self):
        configs = [Mock(pci='01:00.0'), Mock(pci='02:00.0')]
        failure = {'pci': '01:00.0', 'status': 'failed', 'changed': None}
        with patch.object(runtime, '_settle_udev'), \
             patch.object(runtime, 'list_configs', return_value=configs), \
             patch.object(runtime, '_restore_one', return_value=failure) as restore, \
             writer_lock.mutation_lock():
            result = jobs.execute_root_local_intent('restore-all', runtime.restore_all)
        restore.assert_called_once_with(configs[0], protect_running_vms=True)
        self.assertFalse(result['ok'])
        self.assertTrue(result['outcome_uncertain'])
        self.assertEqual(result['results'][1]['status'], 'not_attempted')
        self.assertTrue(self.manager.marker.exists())

    def test_attempt_failure_does_not_claim_unchanged(self):
        config = Mock(pci='01:00.0', vf_count=1)

        def broken(*_args, on_write, **_kwargs):
            on_write()
            raise OSError('fixture')

        with patch.object(runtime, 'apply_runtime', side_effect=broken), \
             patch.object(runtime, 'write_event'):
            result = runtime._attempt_apply(config, 'eth0', 1, True)
        self.assertIsNone(result['changed'])
        self.assertEqual(result['status'], 'failed')

    def test_missing_card_holds_back_neither_other_card_nor_next_boot(self):
        """Seen on the lab: one boot without a card disabled every VF."""
        configs = [Mock(pci='01:00.0'), Mock(pci='02:00.0')]
        results = [{'pci': '01:00.0', 'status': 'failed', 'changed': False},
                   {'pci': '02:00.0', 'status': 'applied', 'changed': True}]
        with patch.object(runtime, '_settle_udev'), \
             patch.object(runtime, 'list_configs', return_value=configs), \
             patch.object(runtime, '_restore_one', side_effect=results), \
             writer_lock.mutation_lock():
            result = jobs.execute_root_local_intent('restore-all', runtime.restore_all)
        self.assertFalse(result['ok'])
        self.assertEqual(result['applied'], ['02:00.0'])
        self.assertFalse(self.manager.marker.exists())
        with patch.object(ctl, 'restore_all', return_value={'ok': True}):
            self.assertEqual(ctl._restore_cli(), {'ok': True})

    def test_refusal_before_a_write_is_certain(self):
        config = Mock(pci='01:00.0', vf_count=1)
        with patch.object(runtime, 'apply_runtime', side_effect=RuntimeError('in use')), \
             patch.object(runtime, 'write_event'):
            result = runtime._attempt_apply(config, 'eth0', 1, True)
        self.assertIs(result['changed'], False)

    def test_refused_apply_leaves_no_intent_but_started_apply_does(self):
        """A write always calls the guard first; that decides what stays."""
        with patch.object(ctl, 'build_plan'), \
             patch.object(ctl, 'apply_plan', side_effect=RuntimeError('in use')):
            with self.assertRaisesRegex(RuntimeError, 'in use'):
                ctl._dispatch(self.args)
        self.assertFalse(self.manager.marker.exists())

        def broken(_plan):
            writer_lock.guard_write()
            raise RuntimeError('half done')

        with patch.object(ctl, 'build_plan'), \
             patch.object(ctl, 'apply_plan', side_effect=broken):
            with self.assertRaisesRegex(RuntimeError, 'half done'):
                ctl._dispatch(self.args)
        self.assertTrue(self.manager.marker.exists())

    def test_service_started_during_boot_restore_is_not_blocked_later(self):
        """The service starts while the boot restore still runs."""
        other = jobs.JobManager(self.directory)
        self.addCleanup(other.executor.shutdown)

        def restore():
            other.reconcile()
            self.assertFalse(other.admission_observation()['changes_allowed'])
            return {'ok': True}

        with patch.object(ctl, 'restore_all', side_effect=restore):
            ctl._restore_cli()
        self.assertTrue(other.admission_observation()['changes_allowed'])
