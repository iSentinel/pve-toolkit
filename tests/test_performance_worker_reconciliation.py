"""Test stale worker and namespace transitions using private local fixtures."""
import os
import stat
import subprocess
import time
import unittest
from unittest.mock import patch
import uuid

import test_performance_state_boundary as fixture
import perf_jobs
import perf_process
import perf_state


class WorkerReconciliationTests(unittest.TestCase):
    """Reject changed claims without overwriting or repeating the operation."""

    setUp = fixture.PerformancePollingBoundary.setUp
    write = fixture.PerformancePollingBoundary.write

    def test_changed_claim_is_not_replaced(self):
        """Reject changed bytes and byte-identical replacement inodes."""
        for identical in (False, True):
            with self.subTest(identical=identical):
                self.write(expires=int(time.time()) + 60)
                def execute(state):
                    raw = self.record.read_bytes()
                    replacement = self.root / 'replacement'
                    replacement.write_bytes(raw if identical else raw + b' ')
                    replacement.chmod(0o600)
                    replacement.replace(self.record)
                    return {'ok': True}
                with patch.object(perf_jobs, '_execute_background_job', side_effect=execute) as run:
                    with self.assertRaisesRegex(ValueError, 'reservation changed'):
                        perf_jobs.run_job_worker(self.job, self.owner)
                    run.assert_called_once()
                self.assertEqual(perf_state.load_state(self.job, self.owner)['status'], 'running')

    def test_directory_replacement_is_not_written(self):
        """A new directory with identical record bytes is not the old claim."""
        self.write(expires=int(time.time()) + 60)
        def execute(state):
            raw = self.record.read_bytes()
            self.root.rename(self.root.with_name('retired'))
            self.root.mkdir(mode=0o700)
            self.record.write_bytes(raw)
            self.record.chmod(0o600)
            return {'ok': True}
        with patch.object(perf_jobs, '_execute_background_job', side_effect=execute):
            with self.assertRaisesRegex(ValueError, 'reservation changed'):
                perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(perf_state.load_state(self.job, self.owner)['status'], 'running')

    def test_create_only_collision(self):
        """A late competing record cannot be overwritten or spawn a worker."""
        original = self.write()
        with patch.object(uuid, 'uuid4', return_value=type('ID', (), {'hex': self.job})()), \
                patch.object(perf_jobs, '_validate_background_job'), \
                patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaises(FileExistsError):
                perf_jobs.start_background_job('pveperf', {'path': '/'}, self.owner)
            spawn.assert_not_called()
        self.assertEqual(self.record.read_bytes(), original)
        self.assertEqual(list(self.root.iterdir()), [self.record])

    def test_spawn_error_preserves_changed_reservation(self):
        """An error starting the worker cannot overwrite a newer record."""
        def spawn(command, **kwargs):
            path = perf_state.state_file(command[-1])
            path.write_bytes(path.read_bytes() + b' ')
            raise OSError('fixture spawn failure')
        with patch.object(perf_jobs, '_validate_background_job'), \
                patch.object(subprocess, 'Popen', side_effect=spawn):
            with self.assertRaisesRegex(ValueError, 'reservation changed'):
                perf_jobs.start_background_job('pveperf', {'path': '/'}, self.owner)
        records = list(self.root.glob('*.json'))
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0].read_bytes().endswith(b' '))

    def test_process_identity_change_holds_result(self):
        """Only the exact process incarnation can publish a terminal result."""
        self.write(expires=int(time.time()) + 60)
        with patch.object(perf_process, 'process_identity', side_effect=[{'boot_id': 'one'},
                                                                         {'boot_id': 'two'}]), \
                patch.object(perf_jobs, '_execute_background_job', return_value={'ok': True}):
            with self.assertRaisesRegex(ValueError, 'worker identity changed'):
                perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(perf_state.load_state(self.job, self.owner)['status'], 'running')

    def test_status_rejects_changed_record(self):
        """Do not report an observation against a replaced retained record."""
        self.write(status='running', pid=123, identity={'boot_id': 'old'})
        def observe(state):
            self.record.write_bytes(self.record.read_bytes() + b' ')
            return False
        with patch.object(perf_jobs, '_job_process_alive', side_effect=observe):
            with self.assertRaisesRegex(ValueError, 'changed during observation'):
                perf_jobs.job_status(self.job, self.owner)

    def test_cancel_rejects_changed_record(self):
        """Cancellation cannot acknowledge a different reservation."""
        self.write()
        original_sync = perf_jobs._sync_cancellation_marker
        def sync(directory, name):
            original_sync(directory, name)
            self.record.write_bytes(self.record.read_bytes() + b' ')
        with patch.object(perf_jobs, '_sync_cancellation_marker', side_effect=sync):
            with self.assertRaises(perf_state.StateDurabilityUncertain):
                perf_jobs.cancel_job(self.job, self.owner)
        self.assertTrue(perf_state.cancel_file(self.job).exists())

    def test_cancel_rejects_replaced_marker(self):
        """A different inode cannot acknowledge the synced cancellation."""
        self.write()
        original_sync = os.fsync
        marker = perf_state.cancel_file(self.job)
        def sync(fd):
            original_sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                replacement = self.root / 'replacement'
                replacement.write_bytes(marker.read_bytes())
                replacement.chmod(0o600)
                replacement.replace(marker)
        with patch.object(os, 'fsync', side_effect=sync):
            with self.assertRaises(perf_state.StateDurabilityUncertain):
                perf_jobs.cancel_job(self.job, self.owner)
        self.assertTrue(marker.exists())

    def test_execution_checks_namespace_at_cancellation_poll(self):
        """A swapped directory cannot make a running claim appear uncancelled."""
        self.write(expires=int(time.time()) + 60)

        def execute(state):
            raw = self.record.read_bytes()
            self.root.rename(self.root.with_name('retired'))
            self.root.mkdir(mode=0o700)
            self.record.write_bytes(raw)
            self.record.chmod(0o600)
            with self.assertRaises(perf_state.ExecutionStateUncertain):
                perf_state._cancel_requested(self.job)
            raise perf_state.ExecutionStateUncertain('fixture')

        with patch.object(perf_jobs, '_execute_background_job', side_effect=execute):
            with self.assertRaisesRegex(ValueError, 'reservation changed'):
                perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(perf_state.load_state(self.job, self.owner)['status'], 'running')
        self.assertIsNone(perf_state._EXECUTION_CLAIM.get())

    def test_execution_uncertainty_is_not_cancellation(self):
        """Unknown execution outcome cannot be reported as confirmed cancellation."""
        with patch.object(perf_jobs, '_execute_background_job',
                          side_effect=perf_state.ExecutionStateUncertain('fixture')):
            report = perf_jobs.terminal_state({'status': 'running'})
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['operation_outcome'], 'unknown')

    def test_disappearing_observed_cancel_is_unknown(self):
        """A marker observed by the worker cannot be silently retracted."""
        self.write(expires=int(time.time()) + 60)

        def execute(state):
            marker = perf_state.cancel_file(self.job)
            marker.touch()
            self.assertTrue(perf_state._cancel_requested(self.job))
            marker.unlink()
            with self.assertRaises(perf_state.ExecutionStateUncertain):
                perf_state._cancel_requested(self.job)
            raise perf_state.BenchmarkCancelled('fixture')

        with patch.object(perf_jobs, '_execute_background_job', side_effect=execute):
            report = perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['operation_outcome'], 'unknown')
        self.assertIsNone(perf_state._OBSERVED_CANCEL.get())

    def test_terminal_late_cancel_withholds_returned_result(self):
        """A cancellation between command return and publication is ambiguous."""
        self.write(expires=int(time.time()) + 60)

        def execute(state):
            perf_state.cancel_file(self.job).touch()
            return {'ok': True}

        with patch.object(perf_jobs, '_execute_background_job', side_effect=execute):
            report = perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['operation_outcome'], 'unknown')
        self.assertNotIn('result', report)
        self.assertTrue(perf_state.cancel_file(self.job).exists())

    def test_retained_observed_cancel_can_be_reported(self):
        """A consistent observed marker keeps the existing cancellation result."""
        self.write(expires=int(time.time()) + 60)

        def execute(state):
            perf_state.cancel_file(self.job).touch()
            perf_state._raise_if_cancelled(self.job)

        with patch.object(perf_jobs, '_execute_background_job', side_effect=execute):
            report = perf_jobs.run_job_worker(self.job, self.owner)
        self.assertEqual(report['status'], 'cancelled')
        self.assertTrue(perf_state.cancel_file(self.job).exists())
