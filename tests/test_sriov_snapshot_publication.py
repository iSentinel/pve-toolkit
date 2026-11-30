"""Bounded snapshot publication using disposable configuration files only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_sriov_retired_diagnostics import app
from pve_toolkit_sriov import backups, writer_lock


class SnapshotPublication(unittest.TestCase):
    """Exercise real copies and fault injection without touching host state."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = self.root / 'backups'
        self.config = self.root / 'config'
        self.config.mkdir(mode=0o700)
        (self.config / 'empty').mkdir(mode=0o750)
        self.source = self.config / 'settings'
        self.source.write_bytes(b'config bytes')
        self.source.chmod(0o640)
        self.boot = self.root / 'boot'
        self.boot.write_bytes(b'boot bytes')
        for module, name, value in [
            (backups, 'BACKUP_DIR', self.store),
            (backups, 'CONFIG_DIR', self.config),
            (backups, 'BOOT_FILES', [self.boot]),
            (writer_lock, 'LOCK_PATH', self.root / 'writer.lock'),
            (writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'),
        ]:
            context = patch.object(module, name, value)
            context.start()
            self.addCleanup(context.stop)

    def assert_unpublished(self):
        """Failed staging is retained and never listed as a usable snapshot."""
        self.assertEqual(backups.list_snapshots(), [])
        entries = list(self.store.iterdir())
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0].name.startswith('snapshot-pending-'))
        with self.assertRaises(ValueError):
            backups.restore_plan(entries[0].name)
        self.assertEqual(self.source.read_bytes(), b'config bytes')

    def test_publish_and_manifest_validation(self):
        meta = backups.create_snapshot('fixture', 'operator@pam')
        root = self.store / meta['id']
        copied = root / 'etc-pve-toolkit-sriov' / 'settings'
        self.assertEqual(copied.read_bytes(), self.source.read_bytes())
        self.assertEqual(copied.stat().st_mode & 0o777, 0o640)
        self.assertTrue((copied.parent / 'empty').is_dir())
        self.assertEqual((root / 'boot-files' / self.boot.relative_to('/')).read_bytes(),
                         self.boot.read_bytes())
        self.assertEqual(json.loads((root / 'metadata.json').read_text()), meta)
        self.assertEqual(backups.list_snapshots(), [meta])
        self.assertEqual(backups.restore_plan(meta['id'])['files'], [str(self.boot)])
        copied.write_bytes(b'altered snapshot')
        with self.assertRaisesRegex(ValueError, 'manifest mismatch'):
            backups.restore_plan(meta['id'])
        self.assertEqual(self.source.read_bytes(), b'config bytes')

    def test_copy_budget_preserves_staging(self):
        with patch.object(backups, 'MAX_BACKUP_BYTES', 4):
            with self.assertRaises(ValueError):
                backups.create_snapshot('fixture')
        self.assert_unpublished()

    def test_special_source_preserves_staging(self):
        os.mkfifo(self.config / 'fifo')
        with self.assertRaises(ValueError):
            backups.create_snapshot('fixture')
        self.assert_unpublished()

    def test_changed_source_rejected_before_publication(self):
        original = backups._staged_targets

        def changed(root, budget):
            result = original(root, budget)
            self.boot.write_bytes(b'changed boot')
            return result

        with patch.object(backups, '_staged_targets', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'source changed'):
                backups.create_snapshot('fixture')
        self.assert_unpublished()
        self.assertEqual(self.boot.read_bytes(), b'changed boot')

    def test_file_sync_failure_preserves_staging(self):
        original = os.fsync

        def failed(fd):
            if os.path.isfile(f'/proc/self/fd/{fd}'):
                raise OSError('injected file sync failure')
            return original(fd)

        with patch.object(backups.os, 'fsync', side_effect=failed):
            with self.assertRaises(OSError):
                backups.create_snapshot('fixture')
        self.assert_unpublished()

    def test_capacity_includes_pending_directories(self):
        self.store.mkdir()
        (self.store / 'snapshot-pending-old').mkdir()
        with patch.object(backups, 'MAX_BACKUP_ENTRIES', 1):
            with self.assertRaisesRegex(ValueError, 'capacity'):
                backups.create_snapshot('fixture')
        self.assertEqual(len(list(self.store.iterdir())), 1)

    def test_missing_state_parent_not_created(self):
        target = self.root / 'missing' / 'backups'
        with patch.object(backups, 'BACKUP_DIR', target):
            with self.assertRaises(FileNotFoundError):
                backups.create_snapshot('fixture')
        self.assertFalse(target.parent.exists())
