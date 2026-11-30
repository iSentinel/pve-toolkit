"""Read-only recovery reconciliation against disposable real file trees."""
import json
import os
import unittest
from unittest.mock import patch

import test_sriov_restore_staging as fixture
from pve_toolkit_sriov import backups, system


class RecoveryManifest(unittest.TestCase):
    """Reuse the fixture setup without inheriting its test methods."""

    setUp = fixture.RestoreStaging.setUp
    _with_config = fixture.RestoreStaging._with_config

    def prepare(self, config=True):
        """Publish a matching fixture intent and staged manifest."""
        if config:
            self._with_config()
            self.boot.write_bytes(b'new live boot')
            self.plan = backups.restore_plan(self.id)
        saved, files, originals, manifest = backups._prepare_restore(
            self.id, self.plan, self.undo)
        replacement = None
        if self.plan['config_restore']:
            replacement = backups.ConfigReplacement(saved, self.undo, manifest)
            manifest['config_staging'] = str(replacement.root)
        self.publish(manifest)
        return replacement, files, originals, manifest

    def publish(self, manifest):
        """Write both manifest copies using the existing private publisher."""
        for path in (self.undo / 'recovery-manifest.json',
                     self.store / 'restore-intent.json'):
            system.atomic_write(path, json.dumps(manifest), 0o600)

    def observe(self, expected):
        """Require no release, replay or cleanup authority in any state."""
        result = backups.recovery_manifest_observation()
        self.assertEqual(result['state'], expected, result)
        for key in ('release_allowed', 'replay_allowed', 'cleanup_allowed'):
            self.assertIs(result[key], False)
        self.assertNotIn(str(self.root), json.dumps(result))
        return result

    def test_before_mixed_after_and_conflict(self):
        replacement, files, originals, _ = self.prepare()
        self.assertTrue(self.observe('before')['evidence_verified'])
        replacement.apply()
        self.observe('mixed')
        source, target, expected = files[0]
        backups._copy_boot_file(source, target, expected,
                                expected_current=originals[0][2])
        self.observe('after')
        self.boot.write_bytes(b'external')
        self.observe('conflict')
        self.assertEqual(self.boot.read_bytes(), b'external')
        self.assertTrue((self.store / 'restore-intent.json').exists())

    def test_displaced_tree_change_is_conflict(self):
        replacement, _, _, _ = self.prepare()
        replacement.apply()
        (replacement.candidate / 'value').write_text('changed')
        self.observe('conflict')

    def test_tampered_source_and_undo_are_unknown(self):
        _, files, originals, _ = self.prepare(False)
        source = files[0][0]
        before = source.read_bytes()
        source.write_bytes(b'changed')
        self.observe('unknown')
        source.write_bytes(before)
        originals[0][0].write_bytes(b'wrong undo')
        self.assertFalse(self.observe('unknown')['evidence_verified'])

    def test_manifest_mismatch_and_unsafe_path(self):
        _, _, _, manifest = self.prepare(False)
        manifest['created_at'] = 'changed'
        system.atomic_write(self.store / 'restore-intent.json',
                            json.dumps(manifest), 0o600)
        self.observe('unknown')
        manifest['undo'] = str(self.root)
        self.publish(manifest)
        self.observe('unknown')

    def test_missing_and_special_intent(self):
        self.observe('no-intent-observed')
        intent = self.store / 'restore-intent.json'
        os.mkfifo(intent, 0o600)
        self.observe('unknown')
        intent.unlink()
        intent.symlink_to('/nonexistent')
        self.observe('unknown')

    def test_aggregate_budget(self):
        self.prepare()
        with patch.object(backups, 'MAX_BACKUP_BYTES', 32):
            self.observe('unknown')

    def test_originally_absent_config(self):
        self._with_config()
        (self.config / 'value').unlink()
        (self.config / 'empty').rmdir()
        self.config.rmdir()
        self.boot.write_bytes(b'new live boot')
        self.plan = backups.restore_plan(self.id)
        replacement, _, _, _ = self.prepare(False)
        self.observe('before')
        replacement.apply()
        self.observe('mixed')
        replacement.rollback()
        self.observe('before')

    def test_unchanged_boot_and_read_only(self):
        self.boot.write_bytes(b'old boot')
        self.plan = backups.restore_plan(self.id)
        self.prepare(False)
        paths = [p for p in self.root.rglob('*') if p.is_file()]
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
        self.observe('unchanged')
        self.assertEqual(before, {p: (p.read_bytes(), p.stat().st_mtime_ns)
                                  for p in paths})
        self.assertEqual(set(paths), {p for p in self.root.rglob('*') if p.is_file()})
