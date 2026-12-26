"""Offline checks of the root-local Virtual NVMe recovery guard."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'source/pve9/pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/engine'
sys.path.insert(0, str(ENGINE))
from pve_toolkit_vnvme import client  # noqa: E402


class CliRecoveryTests(unittest.TestCase):
    """Use temporary cluster directories and a synthetic command adapter."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'priv'
        self.markers = self.root / 'pve-toolkit/virtual-nvme-operations'
        self.markers.mkdir(parents=True)
        for name, value in [('RECOVERY_ROOT', self.root),
                            ('RECOVERY_MARKERS', self.markers)]:
            mock = patch.object(client, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.commands = []

    def runner(self, command):
        self.commands.append(command)
        if command[0] == 'pvesh':
            return json.dumps({'digest': 'a' * 40, 'args': 'before'})
        return ''

    def test_marker_blocks_only_its_vmid(self):
        (self.markers / '101.json').write_text('retained')
        with self.assertRaises(client.VirtualNvmeError):
            client.assert_recovery_clear('101')
        client.assert_recovery_clear('102')
        with self.assertRaises(client.VirtualNvmeError):
            client.assert_recovery_clear('../101')

    def test_own_operation_may_continue(self):
        marker = self.markers / '101.json'
        own = {client.OPERATION_ENV: 'a' * 32}
        for content, allowed in (({'operation_id': 'a' * 32}, True),
                                 ({'operation_id': 'b' * 32}, False), ([], False)):
            marker.write_text(json.dumps(content))
            with self.subTest(content=content), patch.dict(client.os.environ, own):
                if allowed:
                    client.assert_recovery_clear('101')
                else:
                    self.assertRaises(client.VirtualNvmeError,
                                      client.assert_recovery_clear, '101')
        marker.write_text(json.dumps({'operation_id': 'a' * 32}))
        with self.assertRaises(client.VirtualNvmeError):
            client.assert_recovery_clear('101')

    def test_dangling_marker_and_missing_cluster_root(self):
        (self.markers / '101.json').symlink_to(self.markers / 'missing')
        with self.assertRaises(client.VirtualNvmeError):
            client.assert_recovery_clear('101')
        with patch.object(client, 'RECOVERY_ROOT', self.root / 'missing'):
            with self.assertRaises(client.VirtualNvmeError):
                client.assert_recovery_clear('102')

    def test_symlink_ancestor_refused(self):
        self.markers.rmdir()
        self.markers.symlink_to(self.root / 'missing')
        with self.assertRaises(client.VirtualNvmeError):
            client.assert_recovery_clear('101')

    def test_retained_marker_prevents_command_and_backup(self):
        (self.markers / '101.json').write_text('retained')
        adapter = client.ProxmoxClient(runner=self.runner)
        with patch.object(client, '_vm_lock'), patch.object(adapter, '_backup_config') as backup:
            with self.assertRaises(client.VirtualNvmeError):
                adapter.set_args_guarded('101', 'before', 'after')
            backup.assert_not_called()
        self.assertEqual(self.commands, [])

    def test_marker_appearing_during_backup_prevents_qm_set(self):
        adapter = client.ProxmoxClient(runner=self.runner)

        def backup(_vmid):
            (self.markers / '101.json').write_text('retained')
            return 'fixture'

        with patch.object(client, '_vm_lock'), patch.object(adapter, '_backup_config', backup):
            with self.assertRaises(client.VirtualNvmeError):
                adapter.set_args_guarded('101', 'before', 'after')
        self.assertFalse(any(c[:2] == ['qm', 'set'] for c in self.commands))
