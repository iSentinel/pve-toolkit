"""Verify retained transaction outcome evidence and independent admission."""
import json
import unittest
from unittest.mock import patch

import test_sriov_restore_staging as fixture
from pve_toolkit_sriov import backups, reboot_state, system


class TransactionCompletion(unittest.TestCase):
    """Use disposable boot/config files and stubbed refresh commands."""

    setUp = fixture.RestoreStaging.setUp
    _restore = fixture.RestoreStaging._restore
    _with_config = fixture.RestoreStaging._with_config

    def records(self):
        """Return the single started fixture transaction directory."""
        return next(self.store.glob('sriov-restore-*/transaction-start.json')).parent

    def observe(self, state, key):
        """Verify aggregate observation and absence of release authority."""
        result = backups.transaction_completion_observation()
        self.assertEqual(result['state'], state, result)
        self.assertEqual(result['counts'][key], 1)
        self.assertFalse(result['release_allowed'])
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_success_completion_and_cleanup(self):
        self._with_config()
        self._restore(None)
        self.observe('clear', 'restored')
        self.assertFalse(reboot_state.manual_recovery_state()['required'])
        self.assertEqual(self.boot.read_bytes(), b'current boot')
        record = self.records()
        self.assertTrue((record / 'transaction-cleanup.json').exists())
        self.assertFalse((self.store / 'restore-intent.json').exists())

    def test_rollback_completion(self):
        with self.assertRaisesRegex(RuntimeError, 'previous files restored'):
            self._restore([RuntimeError('refresh'), None])
        self.observe('clear', 'rolled-back')
        self.assertEqual(self.boot.read_bytes(), b'current boot')

    def test_double_clear_failure_without_intent_stays_held(self):
        original = backups._clear_restore_intent

        def fail(manifest):
            with patch.object(backups, '_sync_directory', side_effect=OSError('sync')), \
                 patch.object(backups, 'atomic_write', side_effect=OSError('retain')):
                original(manifest)

        with patch.object(backups, '_clear_restore_intent', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'retention uncertain'):
                self._restore(None)
        self.assertFalse((self.store / 'restore-intent.json').exists())
        self.observe('held', 'cleanup-unconfirmed')
        self.assertFalse(reboot_state.manual_recovery_state()['restore_allowed'])
        self.plan = backups.restore_plan(self.id)
        with self.assertRaisesRegex(ValueError, 'Interrupted restore'):
            self._restore(None)

    def test_failure_to_publish_completion_keeps_intent(self):
        publish = backups._publish_transaction

        def fail(undo, name, record):
            if name == 'transaction-completion.json':
                raise OSError('completion')
            publish(undo, name, record)

        with patch.object(backups, '_publish_transaction', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'completion'):
                self._restore(None)
        self.observe('held', 'pending')
        self.assertTrue((self.store / 'restore-intent.json').exists())

    def test_cleanup_publication_failure_keeps_hold(self):
        publish = backups._publish_transaction

        def fail(undo, name, record):
            if name == 'transaction-cleanup.json':
                raise OSError('cleanup')
            publish(undo, name, record)

        with patch.object(backups, '_publish_transaction', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'cleanup'):
                self._restore(None)
        self.observe('held', 'cleanup-unconfirmed')
        self.assertFalse((self.store / 'restore-intent.json').exists())

    def test_tampered_completion_and_legacy_staging(self):
        self.observe('clear', 'legacy-or-prepared')
        self._restore(None)
        record = self.records() / 'transaction-completion.json'
        data = json.loads(record.read_text())
        data['manifest_sha256'] = '0' * 64
        system.atomic_write(record, json.dumps(data), 0o600)
        self.assertEqual(backups.transaction_completion_observation()['state'], 'unknown')
        self.assertTrue(reboot_state.manual_recovery_state()['required'])

    def test_post_refresh_external_change_prevents_completion(self):
        def changed(*args, **kwargs):
            self.boot.write_bytes(b'external change')

        with self.assertRaisesRegex(RuntimeError, 'outcome evidence differs'):
            self._restore(changed)
        self.observe('held', 'pending')
        self.assertEqual(self.boot.read_bytes(), b'external change')
        self.assertTrue((self.store / 'restore-intent.json').exists())
