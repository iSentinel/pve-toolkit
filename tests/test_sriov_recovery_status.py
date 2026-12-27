"""Offline recovery observation and admission tests."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import app, jobs, server
from pve_toolkit_sriov import backups, reboot_state


class RecoveryStatus(unittest.TestCase):
    """Use only private temporary state and mocked privileges."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manager = jobs.JobManager(self.root / 'jobs')
        self.addCleanup(self.manager.executor.shutdown)
        self.application = app.ApiApplication(jobs=self.manager)
        self.user = server.AuthUser('operator@pam')
        self.marker = self.root / 'manual.json'
        for module, name, value in (
            (reboot_state, 'RECOVERY_MARKER', self.marker),
            (backups, 'BACKUP_DIR', self.root / 'backups'),
        ):
            context = patch.object(module, name, value)
            context.start()
            self.addCleanup(context.stop)

    def test_clear_does_not_create_or_authorize_release(self):
        result = self.manager.admission_observation()
        self.assertEqual(result['state'], 'clear')
        self.assertTrue(result['changes_allowed'])
        self.assertFalse(result['release_allowed'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_retained_intent_and_older_active_job(self):
        job = self.manager._new_job('adapter-apply', 'other@pam', {})
        self.manager._save(job)
        self.manager.marker.symlink_to('/nonexistent')
        result = self.manager.admission_observation()
        self.assertEqual(result['state'], 'held')
        self.assertEqual(result['unresolved_jobs'], 1)
        self.assertFalse(result['changes_allowed'])
        self.assertNotIn(job.id, json.dumps(result))
        self.assertNotIn(job.actor, json.dumps(result))

    def test_busy_and_malformed_state_unknown(self):
        with self.manager.lock:
            self.assertEqual(self.manager.admission_observation()['state'], 'unknown')
        self.manager.directory.mkdir()
        (self.manager.directory / 'invalid').touch()
        result = self.manager.admission_observation()
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['changes_allowed'])

    def test_unsafe_manual_marker_and_restore_intent(self):
        for kind in ('fifo', 'symlink', 'oversize'):
            if kind == 'fifo':
                os.mkfifo(self.marker, 0o600)
            elif kind == 'symlink':
                self.marker.symlink_to('/nonexistent')
            else:
                self.marker.write_bytes(b' ' * (reboot_state.MAX_MARKER_BYTES + 1))
                self.marker.chmod(0o600)
            result = reboot_state.manual_recovery_state()
            self.assertTrue(result['required'])
            self.assertFalse(result['restore_allowed'])
            self.marker.unlink()
        self.marker.write_text(json.dumps({'required': True, 'reasons': [
            {'reason': 'secret', 'source': 'fixture'}]}))
        self.marker.chmod(0o600)
        self.assertTrue(reboot_state.manual_recovery_state()['restore_allowed'])
        self.assertNotIn('secret', json.dumps(reboot_state.manual_recovery_state()))
        backups.BACKUP_DIR.mkdir()
        (backups.BACKUP_DIR / 'restore-intent.json').symlink_to('/nonexistent')
        self.assertFalse(reboot_state.manual_recovery_state()['restore_allowed'])

    def test_readiness_and_status_use_admission(self):
        with patch.object(app, 'authorize', return_value=True), \
             patch.object(app, 'list_snapshots', return_value=[]):
            data = self.application._route('GET', '/backups/readiness', {}, self.user)[1]['data']
            self.assertTrue(data['actions']['restore'])
            self.manager.marker.touch()
            data = self.application._route('GET', '/backups/readiness', {}, self.user)[1]['data']
            self.assertFalse(data['actions']['restore'])
            self.assertFalse(self.application._action_permitted(self.user))
            data = self.application._route_get('/recovery/status', self.user)[1]['data']
            self.assertFalse(data['release_allowed'])
            self.assertEqual(data['restore_evidence']['state'], 'no-intent-observed')
            self.assertFalse(data['restore_evidence']['release_allowed'])
            self.assertEqual(data['job_admission']['state'], 'held')

    def test_missing_snapshot_answers_not_found(self):
        """A snapshot that does not exist is 404, with or without the folder."""
        route = '/backups/20260101T000000Z-absent/readiness'
        for folder in (False, True):
            if folder:
                backups.BACKUP_DIR.mkdir(mode=0o700)
            with self.subTest(folder=folder), \
                    patch.object(app, 'authorize', return_value=True), \
                    self.assertRaises(app.ApiError) as error:
                self.application._route('GET', route, {}, self.user)
            self.assertEqual(error.exception.status, 404)

    def test_missing_preflight_items_are_not_a_reboot_reason(self):
        """A reboot is asked for only when it would change something."""
        report = Mock(boot={'reboot_required': False},
                      missing_iommu_params=['intel_iommu=on'],
                      missing_modules=['vfio'])
        with patch.object(app, 'reboot_state', return_value={'reasons': []}):
            self.assertEqual(app._reboot_reasons(report, []), [])
            report.boot = {'reboot_required': True}
            self.assertEqual(app._reboot_reasons(report, []), [
                'Configured boot parameters are not active yet.'])

    def test_live_unresolved_job_blocks_submission(self):
        job = self.manager._new_job('adapter-apply', 'operator@pam', {})
        self.manager._publish(job)
        operation = Mock()
        with self.assertRaises(jobs.JobObservationError):
            self.manager.submit(job.kind, job.actor, operation)
        operation.assert_not_called()
