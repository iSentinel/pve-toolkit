"""Verify reviewed restore staging and boot-file replacement in a lab tree."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_sriov_retired_diagnostics import app
from pve_toolkit_sriov import backups, boot_config, reboot_state, system, writer_lock


class RestoreStaging(unittest.TestCase):
    """Never operate on real configuration, boot paths or refresh commands."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = self.root / 'backups'
        self.store.mkdir()
        self.config = self.root / 'absent-config'
        self.boot = self.root / 'boot'
        self.boot.write_bytes(b'old boot')
        for module, name, value in [
            (backups, 'BACKUP_DIR', self.store),
            (backups, 'CONFIG_DIR', self.config),
            (backups, 'BOOT_FILES', [self.boot]),
            (writer_lock, 'LOCK_PATH', self.root / 'writer.lock'),
            (writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'),
            (reboot_state, 'REBOOT_MARKER', self.root / 'reboot'),
            (reboot_state, 'RECOVERY_MARKER', self.root / 'recovery'),
        ]:
            context = patch.object(module, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.meta = backups.create_snapshot('fixture')
        self.id = self.meta['id']
        self.snapshot = self.store / self.id
        self.boot.write_bytes(b'current boot')
        self.plan = backups.restore_plan(self.id)
        self.undo = self.store / 'sriov-restore-fixture'
        self.undo.mkdir(mode=0o700)

    def test_stage_and_undo_match_confirmed_plan(self):
        saved, files, originals, manifest = backups._prepare_restore(
            self.id, self.plan, self.undo)
        self.assertFalse(saved.exists())
        self.assertEqual(files[0][0].read_bytes(), b'old boot')
        self.assertEqual(originals[0][0].read_bytes(), b'current boot')
        self.assertEqual(manifest['source_sha256'], self.plan['snapshot_sha256'])
        self.assertEqual(manifest['current_sha256'], self.plan['current_sha256'])
        self.assertEqual(json.loads((self.undo / 'recovery-manifest.json').read_text()),
                         manifest)
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        self.assertFalse((self.store / 'restore-intent.json').exists())

    def test_tampered_staged_source_rejected(self):
        original = backups._copy_undo_targets

        def tamper(undo, targets, config, budget):
            original(undo, targets, config, budget)
            (undo / 'source' / 'boot-files' / self.boot.relative_to('/')).write_bytes(b'changed')

        with patch.object(backups, '_copy_undo_targets', side_effect=tamper):
            with self.assertRaisesRegex(ValueError, 'differ from reviewed plan'):
                backups._prepare_restore(self.id, self.plan, self.undo)
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        self.assertFalse((self.undo / 'recovery-manifest.json').exists())

    def test_tampered_undo_rejected(self):
        original = backups._copy_undo_targets

        def tamper(undo, targets, config, budget):
            original(undo, targets, config, budget)
            (undo / '0').write_bytes(b'wrong original')

        with patch.object(backups, '_copy_undo_targets', side_effect=tamper):
            with self.assertRaisesRegex(ValueError, 'differ from reviewed plan'):
                backups._prepare_restore(self.id, self.plan, self.undo)
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        self.assertFalse((self.undo / 'recovery-manifest.json').exists())

    def test_staging_budget_refuses_before_target_mutation(self):
        with patch.object(backups, 'MAX_BACKUP_BYTES', 4):
            with self.assertRaises(ValueError):
                backups._prepare_restore(self.id, self.plan, self.undo)
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        self.assertFalse((self.store / 'restore-intent.json').exists())

    def test_boot_replacement_checks_exact_copied_bytes(self):
        source = self.root / 'candidate'
        source.write_bytes(b'candidate')
        source.chmod(0o640)
        expected = hashlib.sha256(b'candidate').hexdigest(), 0o640
        with self.assertRaisesRegex(ValueError, 'source changed'):
            backups._copy_boot_file(source, self.boot, ('0' * 64, 0o640))
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        backups._copy_boot_file(source, self.boot, expected)
        self.assertEqual(self.boot.read_bytes(), b'candidate')
        self.assertEqual(self.boot.stat().st_mode & 0o777, 0o640)
        self.assertEqual(list(self.root.glob('.sriov-restore-*')), [])

    def test_boot_only_restore_with_stubbed_refresh(self):
        with patch.object(boot_config, '_detect_bootloader', return_value=('fixture',)), \
             patch.object(boot_config, '_refresh_command', return_value=['fixture-refresh']), \
             patch.object(backups.shutil, 'which', return_value='/fixture'), \
             patch.object(system, 'run') as run:
            result = backups.restore_snapshot(self.id, confirmed=self.plan)
        self.assertEqual(result['restored'], [str(self.boot)])
        self.assertEqual(self.boot.read_bytes(), b'old boot')
        self.assertTrue((self.root / 'reboot').exists())
        run.assert_called_once_with(['fixture-refresh'], timeout=120)

    def test_boot_only_rollback_with_stubbed_refresh(self):
        with patch.object(boot_config, '_detect_bootloader', return_value=('fixture',)), \
             patch.object(boot_config, '_refresh_command', return_value=['fixture-refresh']), \
             patch.object(backups.shutil, 'which', return_value='/fixture'), \
             patch.object(system, 'run', side_effect=[RuntimeError('fixture'), None]) as run:
            with self.assertRaisesRegex(RuntimeError, 'previous files restored'):
                backups.restore_snapshot(self.id, confirmed=self.plan)
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        self.assertFalse((self.store / 'restore-intent.json').exists())
        self.assertEqual(run.call_count, 2)

    def _with_config(self):
        """Create a reviewed snapshot including a temporary config tree."""
        self.config.mkdir()
        (self.config / 'value').write_text('saved config')
        (self.config / 'empty').mkdir()
        self.meta = backups.create_snapshot('configuration fixture')
        self.id = self.meta['id']
        (self.config / 'value').write_text('current config')
        self.plan = backups.restore_plan(self.id)

    def _restore(self, refresh):
        with patch.object(boot_config, '_detect_bootloader', return_value=('fixture',)), \
             patch.object(boot_config, '_refresh_command', return_value=['fixture-refresh']), \
             patch.object(backups.shutil, 'which', return_value='/fixture'), \
             patch.object(system, 'run', side_effect=refresh):
            return backups.restore_snapshot(self.id, confirmed=self.plan)

    def test_config_exchange_retains_original_and_undo(self):
        self._with_config()
        self._restore(None)
        self.assertEqual((self.config / 'value').read_text(), 'saved config')
        self.assertTrue((self.config / 'empty').is_dir())
        retained = list(self.root.glob('.absent-config-sriov-restore-*/candidate'))
        self.assertEqual(len(retained), 1)
        self.assertEqual((retained[0] / 'value').read_text(), 'current config')
        self.assertFalse((self.store / 'restore-intent.json').exists())
        self.assertTrue(any(self.store.glob('sriov-restore-*/recovery-manifest.json')))

    def test_config_exchange_rollback(self):
        self._with_config()
        with self.assertRaisesRegex(RuntimeError, 'previous files restored'):
            self._restore([RuntimeError('fixture refresh'), None])
        self.assertEqual((self.config / 'value').read_text(), 'current config')
        self.assertFalse((self.store / 'restore-intent.json').exists())

    def test_absent_config_rolls_back_without_deletion(self):
        self._with_config()
        (self.config / 'value').unlink()
        (self.config / 'empty').rmdir()
        self.config.rmdir()
        self.plan = backups.restore_plan(self.id)
        with self.assertRaisesRegex(RuntimeError, 'previous files restored'):
            self._restore([RuntimeError('fixture refresh'), None])
        self.assertFalse(self.config.exists())
        self.assertTrue(any(self.root.glob('.absent-config-sriov-restore-*/candidate/value')))

    def test_rollback_refuses_changed_configuration_and_boot(self):
        self._with_config()

        def changed(*args, **kwargs):
            (self.config / 'value').write_text('third party config')
            self.boot.write_bytes(b'third party boot')
            raise RuntimeError('fixture refresh')

        with self.assertRaisesRegex(RuntimeError, 'original files retained'):
            self._restore(changed)
        self.assertEqual((self.config / 'value').read_text(), 'third party config')
        self.assertEqual(self.boot.read_bytes(), b'third party boot')
        self.assertTrue((self.store / 'restore-intent.json').exists())
        self.assertTrue((self.root / 'recovery').exists())

    def test_boot_target_change_rejected_before_replace(self):
        source = self.root / 'candidate'
        source.write_bytes(b'new')
        expected = backups._boot_observation(source)
        previous = backups._boot_observation(self.boot)
        self.boot.write_bytes(b'third party')
        with self.assertRaisesRegex(ValueError, 'target differs'):
            backups._copy_boot_file(source, self.boot, expected,
                                    expected_current=previous)
        self.assertEqual(self.boot.read_bytes(), b'third party')

    def test_uncertain_intent_clear_retains_barrier(self):
        manifest = {'backup_id': 'fixture'}
        intent = self.store / 'restore-intent.json'
        intent.write_text(json.dumps(manifest))
        with patch.object(backups, '_sync_directory', side_effect=OSError('fsync')):
            with self.assertRaisesRegex(RuntimeError, 'retained for review'):
                backups._clear_restore_intent(manifest)
        self.assertEqual(json.loads(intent.read_text()), manifest)
