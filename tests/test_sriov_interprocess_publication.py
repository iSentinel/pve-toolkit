"""Disposable cross-process publication and writer admission checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import jobs
from pve_toolkit_sriov import reboot_state, writer_lock


class InterprocessPublication(unittest.TestCase):
    """Never invoke a host mutation or use the actual node writer lock."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = jobs.JobManager(Path(self.temp.name) / 'jobs')
        self.addCleanup(self.manager.executor.shutdown)

    def test_terminal_failure_survives_new_manager(self):
        manager = self.manager
        job = manager._new_job('adapter-apply', 'operator@pam', {})
        manager._publish(job)
        save = manager._save

        def uncertain(candidate):
            save(candidate)
            if candidate.state == 'success':
                raise OSError('post rename fault')

        with patch.object(manager, '_save', side_effect=uncertain), \
             patch.object(reboot_state, 'manual_recovery_state',
                          return_value={'required': False}):
            manager._run(job.id, Mock(return_value={'ok': True}))
        self.assertTrue(manager.marker.exists())
        other = jobs.JobManager(manager.directory)
        self.addCleanup(other.executor.shutdown)
        other.reconcile()
        self.assertFalse(other.admission_observation()['changes_allowed'])
        self.assertEqual(other.list_recent(job.actor), [])
        with self.assertRaises(jobs.JobPublicationError):
            other.get(job.id)
        with self.assertRaises(jobs.JobPublicationError):
            other.submit(job.kind, job.actor, Mock())
        self.assertEqual(other._disk_jobs()[0].state, 'success')

    def test_marker_fsync_failure_precedes_record_write(self):
        job = self.manager._new_job('adapter-apply', 'operator@pam', {})
        with patch.object(os, 'fsync', side_effect=OSError), \
             patch.object(self.manager, '_save') as save:
            with self.assertRaises(jobs.JobPublicationError):
                self.manager._publish(job)
        save.assert_not_called()
        self.assertTrue(self.manager.marker.exists())

    def test_existing_marker_blocks_default_writer(self):
        self.manager.marker.symlink_to('/nonexistent')
        with patch.object(writer_lock, 'LOCK_PATH', self.manager.writer_path), \
             patch.object(writer_lock, 'PUBLICATION_MARKER', self.manager.marker):
            with self.assertRaises(RuntimeError):
                with writer_lock.mutation_lock(timeout=0.1):
                    self.fail('writer entered despite marker')
        self.assertTrue(self.manager.marker.is_symlink())

    def test_real_other_process_cannot_enter_during_callback(self):
        manager = self.manager
        job = manager._new_job('adapter-apply', 'operator@pam', {})
        manager._publish(job)
        code = ('from pve_toolkit_sriov.writer_lock import mutation_lock\n'
                'import sys\ntry:\n'
                '    with mutation_lock(sys.argv[1], timeout=0.1): pass\n'
                'except RuntimeError: sys.exit(7)\n')
        env = dict(os.environ, PYTHONPATH=str(Path(jobs.__file__).parents[1]),
                   PYTHONDONTWRITEBYTECODE='1')

        def callback():
            result = subprocess.run([sys.executable, '-c', code,
                                     str(manager.writer_path)], env=env,
                                    capture_output=True, timeout=5, check=False)
            self.assertEqual(result.returncode, 7, result.stderr.decode())
            return {'ok': True}

        with patch.object(reboot_state, 'manual_recovery_state',
                          return_value={'required': False}):
            manager._run(job.id, callback)
        self.assertEqual(manager.get(job.id).state, 'success')
        self.assertFalse(manager.marker.exists())
        result = subprocess.run([sys.executable, '-c', code,
                                 str(manager.writer_path)], env=env,
                                capture_output=True, timeout=5, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
