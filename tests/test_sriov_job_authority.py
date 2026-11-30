"""Offline retained job authority and recovery admission tests."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_sriov_retired_diagnostics import app, jobs, server
from pve_toolkit_sriov import reboot_state


class JobAuthority(unittest.TestCase):
    """Use real disposable files and mocked native ACLs, never host state."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / 'jobs'
        self.directory.mkdir(mode=0o700)
        self.manager = jobs.JobManager(self.directory)
        self.addCleanup(self.manager.executor.shutdown)
        self.application = app.ApiApplication(jobs=self.manager)
        self.user = server.AuthUser('operator@pam')

    def record(self, number, actor='operator@pam', state='success',
               kind='adapter-apply', context=None):
        job = jobs.Job(f'{number:032x}', kind, actor, state,
                       f'2026-11-29T00:{number:03d}', '2026-11-29',
                       result={'secret': 'fixture'}, context=context)
        self.manager._save(job)
        return job

    def request(self, route, method='GET', user=None):
        return self.application.dispatch(method,
            f'/api/nodes/{self.application.node}/v1{route}', {}, user or self.user)

    def test_exact_owner_and_metadata(self):
        own = self.record(1)
        other = self.record(2, actor='operator@pam!other')
        with patch.object(app, 'authorize', return_value=True):
            rows = self.request('/jobs')[1]['data']
            self.assertEqual([row['id'] for row in rows], [own.id])
            self.assertNotIn('result', rows[0])
            self.assertNotIn('context', rows[0])
            self.assertEqual(self.request('/jobs/'+own.id)[1]['data']['result'],
                             {'secret': 'fixture'})
            for user in (self.user, server.AuthUser('root@pam')):
                with self.assertRaises(app.ApiError) as error:
                    self.request('/jobs/'+other.id, user=user)
                self.assertEqual(error.exception.status, 404)

    def test_vm_scope_and_current_acl(self):
        valid = self.record(1, kind='vm-vf-apply', context={'vmid': 123})
        missing = self.record(2, kind='vm-vf-apply')
        with patch.object(app, 'authorize', return_value=True), \
             patch.object(app, 'authorize_vm', return_value=False) as acl:
            self.assertEqual(self.request('/jobs')[1]['data'], [])
            with self.assertRaises(app.ApiError):
                self.request('/jobs/'+valid.id)
            acl.assert_called_with(self.user, 123, True)
        with patch.object(app, 'authorize', return_value=True), \
             patch.object(app, 'authorize_vm', return_value=True):
            self.assertEqual([r['id'] for r in self.request('/jobs')[1]['data']],
                             [valid.id])
            with self.assertRaises(app.ApiError):
                self.request('/jobs/'+missing.id)

    def test_node_write_revocation_blocks_detail(self):
        job = self.record(1)
        with patch.object(app, 'authorize', side_effect=lambda u,n,w: not w):
            self.assertEqual(len(self.request('/jobs')[1]['data']), 1)
            with self.assertRaises(app.ApiError) as error:
                self.request('/jobs/'+job.id)
            self.assertEqual(error.exception.status, 403)

    def test_invalid_file_and_fifo_fail_closed(self):
        job = self.record(1)
        path = self.directory / (job.id+'.json')
        for content in (b'{"id":1,"id":2}', b'[]', b'\xff', b' ' * 25):
            path.write_bytes(content)
            with patch.object(jobs, 'MAX_JOB_BYTES', 24), \
                 self.assertRaises(jobs.JobObservationError):
                self.manager.get(job.id)
        path.unlink()
        os.mkfifo(path, 0o600)
        with self.assertRaises(jobs.JobObservationError):
            self.manager.get(job.id)
        path.unlink()
        path.symlink_to('/dev/null')
        with self.assertRaises(jobs.JobObservationError):
            self.manager.get(job.id)
        self.assertIsNone(self.manager.get('../outside'))

    def test_scan_budgets_and_admission(self):
        self.record(1)
        self.record(2)
        with patch.object(jobs, 'MAX_JOB_ENTRIES', 1), \
             self.assertRaises(jobs.JobObservationError):
            self.manager.list_recent(self.user.userid)
        with patch.object(jobs, 'MAX_SCAN_BYTES', 64), \
             self.assertRaises(jobs.JobObservationError):
            self.manager.list_recent(self.user.userid)
        action = Mock()
        with patch.object(jobs, 'MAX_JOB_ENTRIES', 2), \
             self.assertRaises(jobs.JobObservationError):
            self.manager.submit('adapter-apply', self.user.userid, action)
        action.assert_not_called()
        self.assertEqual(len(list(self.directory.iterdir())), 2)

    def test_recovery_observes_older_unresolved_job(self):
        self.record(0, state='running')
        for number in range(1, 52):
            self.record(number)
        self.assertEqual(len(self.manager.list_recent(self.user.userid)), 50)
        self.assertEqual(self.manager.recovery_observation(),
                         {'unresolved_jobs': 1, 'release_allowed': False})
        with patch.object(app, 'authorize', return_value=True), \
             patch.object(app, 'manual_recovery_state', return_value={'required': True}):
            with self.assertRaises(app.ApiError) as error:
                self.request('/recovery/ack', 'POST')
            self.assertEqual(error.exception.status, 409)
        marker = Path(self.temp.name) / 'recovery.json'
        marker.write_text('evidence')
        with patch.object(reboot_state, 'RECOVERY_MARKER', marker), \
             self.assertRaises(ValueError):
            reboot_state.acknowledge_recovery('I CONFIRM BOOT RECOVERY')
        self.assertEqual(marker.read_text(), 'evidence')

    def test_owner_filtered_before_window(self):
        own = self.record(0)
        for number in range(1, 52):
            self.record(number, actor='other@pam')
        self.assertEqual([job.id for job in self.manager.list_recent(self.user.userid)], [own.id])

    def test_invalid_retained_state_blocks_inventory_and_submission(self):
        job = self.record(1)
        path = self.directory / (job.id+'.json')
        data = json.loads(path.read_text())
        data['state'] = 'unknown'
        path.write_text(json.dumps(data))
        action = Mock()
        with self.assertRaises(jobs.JobObservationError):
            self.manager.submit('adapter-apply', self.user.userid, action)
        with self.assertRaises(jobs.JobObservationError):
            self.manager.recovery_observation()
        action.assert_not_called()
        self.assertEqual(json.loads(path.read_text())['state'], 'unknown')
