"""Bounded read-only backup inventory and restore-plan contract."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_sriov_retired_diagnostics import app
from pve_toolkit_sriov import backups


class BackupObservation(unittest.TestCase):
    """Use only temporary files and never perform a restore."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / 'backups'
        self.current = self.root / 'current'
        self.boot = self.root / 'boot'
        self.store.mkdir()
        self.current.mkdir()
        self.boot.write_text('current boot')
        for name, value in [('BACKUP_DIR', self.store),
                            ('CONFIG_DIR', self.current),
                            ('BOOT_FILES', [self.boot])]:
            context = patch.object(backups, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.snapshot = self.make_snapshot('20261129T120000Z-a')

    def make_snapshot(self, name):
        folder = self.store / name
        folder.mkdir()
        target = folder / 'boot-files' / self.boot.relative_to('/')
        target.parent.mkdir(parents=True)
        target.write_text('saved boot')
        (folder / 'etc-pve-toolkit-sriov').mkdir()
        (folder / 'metadata.json').write_text(json.dumps({
            'id': name, 'created_at': '2026-11-29T12:00:00Z',
            'actor': 'fixture@pam', 'reason': 'test', 'files': [str(self.boot)]}))
        return folder

    def test_list_and_plan_read_only(self):
        before = {p: p.read_bytes() for p in self.snapshot.rglob('*') if p.is_file()}
        self.assertEqual(backups.list_snapshots()[0]['id'], self.snapshot.name)
        result = backups.restore_plan(self.snapshot.name)
        self.assertEqual(result['files'], [str(self.boot)])
        self.assertTrue(result['config_restore'])
        self.assertEqual(result, backups.restore_plan(self.snapshot.name))
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.boot.write_text('changed')
        self.assertNotEqual(result['current_sha256'],
                            backups.restore_plan(self.snapshot.name)['current_sha256'])
        (self.snapshot / 'etc-pve-toolkit-sriov' / 'empty').mkdir()
        self.assertNotEqual(result['snapshot_sha256'],
                            backups.restore_plan(self.snapshot.name)['snapshot_sha256'])

    def test_inventory_counts_before_limit(self):
        self.make_snapshot('20261129T130000Z-b')
        with patch.object(backups, 'MAX_BACKUP_ENTRIES', 1):
            with self.assertRaises(ValueError):
                backups.list_snapshots(1)

    def test_metadata_strict_and_bounded(self):
        meta = self.snapshot / 'metadata.json'
        for value in ('{"id":"a","id":"b"}', '[]', ' ' * 100):
            meta.write_text(value)
            with patch.object(backups, 'MAX_METADATA_BYTES', 64):
                with self.assertRaises(ValueError):
                    backups.list_snapshots()
                with self.assertRaises(ValueError):
                    backups.restore_plan(self.snapshot.name)

    def test_fifo_and_links_rejected(self):
        config = self.snapshot / 'etc-pve-toolkit-sriov'
        for kind in ('fifo', 'symlink', 'hardlink'):
            entry = config / kind
            if kind == 'fifo':
                os.mkfifo(entry)
            elif kind == 'symlink':
                entry.symlink_to(self.boot)
            else:
                os.link(self.boot, entry)
            with self.assertRaises((ValueError, OSError)):
                backups.restore_plan(self.snapshot.name)
            entry.unlink()
        (self.snapshot / 'metadata.json').unlink()
        (self.snapshot / 'metadata.json').symlink_to(self.boot)
        with self.assertRaises(OSError):
            backups.list_snapshots()

    def test_shared_bytes_and_directory_entry_budget(self):
        with patch.object(backups, 'MAX_TREE_ENTRIES', 1):
            with self.assertRaises(ValueError):
                backups.restore_plan(self.snapshot.name)
        self.boot.write_bytes(b'a' * 4096)
        with patch.object(backups, 'MAX_BACKUP_BYTES', 4096):
            with self.assertRaises(ValueError):
                backups.restore_plan(self.snapshot.name)

    def test_file_mutation_during_read(self):
        original = os.read

        def changed(fd, size):
            chunk = original(fd, size)
            if chunk:
                self.boot.write_text('modified during read')
            return chunk

        with patch.object(backups.os, 'read', side_effect=changed):
            with self.assertRaises(ValueError):
                backups._read_observed(self.boot, None, backups.ScanBudget(1, 1024))

    def test_metadata_scope_mismatch(self):
        meta = self.snapshot / 'metadata.json'
        data = json.loads(meta.read_text())
        data['files'] = []
        meta.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            backups.restore_plan(self.snapshot.name)

    def test_deadline_and_missing_store(self):
        with patch.object(backups, 'SCAN_SECONDS', 0):
            with self.assertRaises(ValueError):
                backups.restore_plan(self.snapshot.name)
        with patch.object(backups, 'BACKUP_DIR', self.root / 'absent'):
            self.assertEqual(backups.list_snapshots(), [])
            self.assertFalse((self.root / 'absent').exists())


class ReviewedRestoreAdmission(unittest.TestCase):
    """The legacy route and unreviewed worker must not start mutations."""

    def test_legacy_route_refused_before_access_and_forwarding(self):
        from test_sriov_retired_diagnostics import server
        from unittest.mock import Mock
        application = app.ApiApplication(jobs=Mock(), confirmations=Mock())
        user = server.AuthUser('operator@pam')
        with patch.object(app, 'authorize') as acl:
            with self.assertRaises(app.ApiError) as error:
                application.dispatch('POST', f'/api/nodes/{application.node}/v1/backups/restore', {}, user)
            self.assertEqual(error.exception.status, 409)
            acl.assert_not_called()
        handler = Mock(app=application, path='/api/nodes/peer/v1/backups/restore')
        handler._authenticate.return_value = user
        handler._decode_json.return_value = {}
        with patch.object(server, 'forward_to_peer') as peer:
            server.SriovRequestHandler._handle(handler, 'POST')
        peer.assert_not_called()
        handler._send_json.assert_called_once()
        self.assertEqual(handler._send_json.call_args.args[0], 409)
        application.jobs.submit.assert_not_called()

    def test_worker_requires_exact_confirmed_scope(self):
        from test_sriov_retired_diagnostics import server
        from unittest.mock import Mock
        application = app.ApiApplication(jobs=Mock(), confirmations=Mock())
        user = server.AuthUser('operator@pam')
        fresh = {'backup_id': 'a', 'snapshot_sha256': 'fresh'}
        with patch.object(app, 'authorize', return_value=True), \
             patch.object(app, 'restore_plan', return_value=fresh), \
             patch.object(app, 'restore_snapshot') as restore, \
             patch.object(app, 'manual_recovery_state', return_value={'restore_allowed': True}):
            for scope in (None, {'backup_id': 'a', 'snapshot_sha256': 'stale'}):
                with self.assertRaises(app.ApiError):
                    application._execute_restore_backup('a', user, scope)
            restore.assert_not_called()
            application._execute_restore_backup('a', user, fresh)
            self.assertEqual(restore.call_args.kwargs['confirmed'], fresh)
