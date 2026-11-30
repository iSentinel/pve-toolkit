"""Offline fault injection for SR-IOV job publication and startup."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import jobs
from pve_toolkit_sriov import reboot_state


class JobPublication(unittest.TestCase):
    """Use only disposable files and synthetic mutation callbacks."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.manager = jobs.JobManager(Path(self.temp.name) / 'jobs')
        self.addCleanup(self.manager.executor.shutdown)

    def queued(self):
        job = self.manager._new_job('adapter-apply', 'operator@pam', {})
        self.manager._publish(job)
        return job

    def test_failed_running_publication_prevents_execution(self):
        job = self.queued()
        action = Mock(return_value={'ok': True})
        with patch.object(self.manager, '_save', side_effect=OSError) as save:
            self.manager._run(job.id, action)
        save.assert_called_once()
        action.assert_not_called()
        self.assertEqual(self.manager.jobs[job.id].state, 'queued')
        self.assertEqual(self.manager._disk_jobs()[0].state, 'queued')
        with self.assertRaises(jobs.JobPublicationError):
            self.manager.get(job.id)
        with self.assertRaises(jobs.JobPublicationError):
            self.manager.submit('adapter-apply', job.actor, action)

    def test_post_rename_failure_does_not_retry_or_replace_memory(self):
        job = self.queued()
        action = Mock(return_value={'ok': True})
        save = self.manager._save

        def uncertain(candidate):
            save(candidate)
            if candidate.state == 'success':
                raise OSError('synthetic post-rename failure')

        with patch.object(self.manager, '_save', side_effect=uncertain) as calls, \
             patch.object(reboot_state, 'manual_recovery_state', return_value={'required': False}):
            self.manager._run(job.id, action)
        action.assert_called_once()
        self.assertEqual(calls.call_count, 2)
        self.assertTrue(self.manager.publication_failed)
        self.assertEqual(self.manager.jobs[job.id].state, 'running')
        self.assertEqual(self.manager._disk_jobs()[0].state, 'success')
        with self.assertRaises(jobs.JobPublicationError):
            self.manager.get(job.id)
        self.assertEqual(self.manager.list_recent(job.actor), [])
        self.assertEqual(self.manager.recovery_observation()['unresolved_jobs'], 1)

    def test_oversized_result_retains_running(self):
        job = self.queued()
        action = Mock(return_value={'value': 'x' * jobs.MAX_JOB_BYTES})
        with patch.object(reboot_state, 'manual_recovery_state', return_value={'required': False}):
            self.manager._run(job.id, action)
        action.assert_called_once()
        self.assertEqual(self.manager._disk_jobs()[0].state, 'running')
        with self.assertRaises(jobs.JobPublicationError):
            self.manager.get(job.id)
        self.assertTrue(self.manager.publication_failed)

    def test_nonfinite_and_oversized_queued_record_rejected(self):
        for context in ({'x': float('nan')}, {'x': 'x' * jobs.MAX_JOB_BYTES}):
            job = self.manager._new_job('adapter-apply', 'operator@pam', context)
            with self.assertRaises((ValueError, jobs.JobObservationError)):
                self.manager._save(job)
        self.assertFalse(self.manager.directory.exists())

    def test_startup_observes_without_rewriting(self):
        job = self.queued()
        path = self.manager.directory / (job.id + '.json')
        before = path.read_bytes()
        restarted = jobs.JobManager(self.manager.directory)
        self.addCleanup(restarted.executor.shutdown)
        restarted.reconcile()
        self.assertTrue(restarted.publication_failed)
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(jobs.JobPublicationError):
            restarted.submit(job.kind, job.actor, Mock())

    def test_success_and_execution_failure_are_terminal(self):
        for outcome in ({'ok': True}, RuntimeError('synthetic'), {'ok': False}):
            job = self.queued()
            action = Mock(side_effect=outcome if isinstance(outcome, Exception) else None,
                          return_value=outcome)
            with patch.object(reboot_state, 'manual_recovery_state', return_value={'required': False}):
                self.manager._run(job.id, action)
            expected = 'success' if outcome == {'ok': True} else 'failed'
            self.assertEqual(self.manager.get(job.id).state, expected)
            self.assertEqual(self.manager.jobs[job.id].state, expected)
            self.assertFalse(self.manager.publication_failed)

    def test_parent_sync_before_job_publication(self):
        job = self.manager._new_job('adapter-apply', 'operator@pam', {})
        with patch.object(os, 'fsync', side_effect=OSError), \
             patch.object(jobs, 'atomic_write') as writer:
            with self.assertRaises(OSError):
                self.manager._save(job)
        writer.assert_not_called()
        self.assertFalse((self.manager.directory / (job.id + '.json')).exists())

    def test_scheduling_failure_holds_queue(self):
        action = Mock()
        with patch.object(self.manager.executor, 'submit', side_effect=RuntimeError):
            with self.assertRaises(jobs.JobPublicationError):
                self.manager.submit('adapter-apply', 'operator@pam', action)
        job = next(iter(self.manager.jobs.values()))
        self.manager._run(job.id, action)
        action.assert_not_called()
        self.assertEqual(self.manager.get(job.id).state, 'queued')

    def test_duplicate_transition_cannot_execute_again(self):
        job = self.queued()
        action = Mock(return_value={"ok": True})
        with patch.object(reboot_state, 'manual_recovery_state', return_value={'required': False}):
            self.manager._run(job.id, action)
            self.manager._run(job.id, action)
        action.assert_called_once()
        self.assertEqual(self.manager.get(job.id).state, 'success')
        self.assertTrue(self.manager.publication_failed)
