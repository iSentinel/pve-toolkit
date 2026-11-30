"""Offline PF/VF identity and independent MAC postcondition tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_sriov_retired_diagnostics import jobs  # initializes source imports
from pve_toolkit_sriov import runtime, runtime_recovery, writer_lock
from pve_toolkit_sriov.state import PersistedAdapterConfig


class RuntimeReadback(unittest.TestCase):
    """Use synthetic sysfs and iproute2 responses, never real hardware."""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pf = self.root / '0000:01:00.0'
        self.pf.mkdir()
        self.vf = self.root / '0000:01:00.1'
        self.vf.mkdir()
        (self.pf / 'virtfn0').symlink_to(self.vf)
        (self.vf / 'physfn').symlink_to(self.pf)
        self.config = PersistedAdapterConfig('01:00.0', 'eth0', 1, '02:01:02:03:04')
        for module, name, value in (
            (runtime, 'require_physical_interface', self.pf),
            (runtime, '_vf_count', 1),
            (runtime, '_resolve_iface', 'eth0'),
            (runtime, '_read_max_vfs', 8),
            (runtime_recovery, 'read', None),
        ):
            ctx = patch.object(module, name, return_value=value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def payload(self, mac='02:01:02:03:04:00'):
        return [{'ifname': 'eth0', 'vfinfo_list': [{'vf': 0, 'address': mac}]}]

    def test_exact_postcondition(self):
        with patch.object(runtime, 'run', return_value=SimpleNamespace(stdout=json.dumps(self.payload()))) as cmd:
            runtime.verify_runtime(self.config, 'eth0')
        cmd.assert_called_once_with(['ip', '-j', '-d', 'link', 'show', 'dev', 'eth0'], timeout=10)

    def test_same_count_drift_never_writes_automatically(self):
        with patch.object(runtime, 'run', return_value=SimpleNamespace(stdout=json.dumps(self.payload('02:00:00:00:00:00')))), \
             patch.object(runtime, '_set_vf_count') as write, patch.object(runtime, '_assign_macs') as assign, \
             patch.object(writer_lock, 'LOCK_PATH', self.root / 'lock'), \
             patch.object(writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'):
            with self.assertRaisesRegex(RuntimeError, 'MAC drift'):
                runtime.apply_runtime(self.config)
            write.assert_not_called()
            assign.assert_not_called()

    def test_invalid_mac_observations(self):
        invalid = [[], self.payload() * 2, [{'ifname': 'other'}],
                   [{'ifname': 'eth0', 'vfinfo_list': []}],
                   [{'ifname': 'eth0', 'vfinfo_list': [{'vf': False, 'address': '02:01:02:03:04:00'}]}],
                   [{'ifname': 'eth0', 'vfinfo_list': [{'vf': 1, 'address': '02:01:02:03:04:00'}]}],
                   [{'ifname': 'eth0', 'vfinfo_list': [{'vf': 0, 'address': 'bad'}]}],
                   [{'ifname': 'eth0', 'vfinfo_list': [{'vf': 0, 'address': '02:01:02:03:04:00', 'mac': '02:00:00:00:00:00'}]}]]
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                runtime._observed_macs(payload, 'eth0', 1)

    def test_missing_index_or_reciprocal_link(self):
        (self.vf / 'physfn').unlink()
        with self.assertRaisesRegex(RuntimeError, 'different PF'):
            runtime._vf_identity(self.config, 'eth0', 1)
        (self.pf / 'virtfn0').unlink()
        with self.assertRaisesRegex(RuntimeError, 'Incomplete indexed'):
            runtime._vf_identity(self.config, 'eth0', 1)

    def test_topology_change_during_read(self):
        with patch.object(runtime, '_vf_identity', side_effect=[('0000:01:00.1',), ('0000:01:00.2',)]), \
             patch.object(runtime, 'run', return_value=SimpleNamespace(stdout=json.dumps(self.payload()))):
            with self.assertRaisesRegex(RuntimeError, 'topology changed'):
                runtime.verify_runtime(self.config, 'eth0')

    def test_command_success_is_not_readback_success(self):
        with patch.object(runtime, '_set_vf_count') as write, \
             patch.object(runtime, '_assign_macs') as assign, \
             patch.object(runtime, '_guard_running_vfs'), \
             patch.object(runtime, 'run', return_value=SimpleNamespace(stdout=json.dumps(self.payload('02:00:00:00:00:00')))), \
             patch.object(writer_lock, 'LOCK_PATH', self.root / 'lock'), \
             patch.object(writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'):
            with self.assertRaisesRegex(RuntimeError, 'MAC drift'):
                runtime.apply_runtime(self.config, execution_guard=lambda: None, force_macs=True)
            write.assert_called_once()
            assign.assert_called_once()

    def test_verified_marker_cannot_bypass_identity(self):
        runtime_recovery.read.return_value = {'phase': 'VERIFIED', 'node': 'a', 'desired': {'old': True}, 'original': {'vfs': []}}
        with self.assertRaisesRegex(ValueError, 'identity'):
            runtime_recovery.pending('01:00.0', 'b', {'new': True})

    def test_foreign_node_verified_receipt_blocks_before_observation(self):
        from dataclasses import asdict
        runtime_recovery.read.return_value = {'phase': 'VERIFIED', 'node': 'foreign', 'desired': asdict(self.config)}
        with patch.object(runtime, 'local_node', return_value='local'), \
             patch.object(writer_lock, 'LOCK_PATH', self.root / 'lock'), \
             patch.object(writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'):
            with self.assertRaisesRegex(RuntimeError, 'identity'):
                runtime.apply_runtime(self.config)
            runtime._resolve_iface.assert_not_called()

    def test_zero_vfs_and_duplicate_index(self):
        self.assertEqual(runtime._observed_macs([{'ifname': 'eth0'}], 'eth0', 0), {})
        rows = self.payload()[0]['vfinfo_list'] * 2
        with self.assertRaisesRegex(RuntimeError, 'Duplicate'):
            runtime._observed_macs([{'ifname': 'eth0', 'vfinfo_list': rows}], 'eth0', 2)

    def test_reviewed_noop_cannot_become_write(self):
        runtime._vf_count.return_value = 0
        with patch.object(runtime, '_set_vf_count') as write, \
             patch.object(writer_lock, 'LOCK_PATH', self.root / 'lock'), \
             patch.object(writer_lock, 'PUBLICATION_MARKER', self.root / 'pending'):
            with self.assertRaisesRegex(RuntimeError, 'no-op'):
                runtime.apply_runtime(self.config, allow_changes=False)
            write.assert_not_called()


class RecoveryReceipt(unittest.TestCase):
    """Verify receipt transitions in a disposable journal only."""

    def test_changed_receipt_cannot_finish(self):
        from dataclasses import asdict
        config = PersistedAdapterConfig('01:00.0', 'eth0', 1, '02:01:02:03:04')
        data = asdict(config)
        with TemporaryDirectory() as tmp, patch.object(runtime_recovery, 'ROOT', Path(tmp)):
            row = {'pci': config.pci, 'vfs': ['01:00.1']}
            receipt = runtime_recovery.begin('node-a', data, row)
            changed = dict(receipt, error='different writer')
            runtime_recovery.write(changed)
            with self.assertRaisesRegex(ValueError, 'receipt changed'):
                runtime_recovery.finish(receipt, True)
            self.assertEqual(runtime_recovery.read(config.pci), changed)
            runtime_recovery.finish(changed, False, 'uncertain')
            self.assertEqual(runtime_recovery.read(config.pci)['phase'], 'FAILED')

    def test_invalid_verified_record_cannot_be_ignored(self):
        from dataclasses import asdict
        config = PersistedAdapterConfig('01:00.0', 'eth0', 1, '02:01:02:03:04')
        data = asdict(config)
        with TemporaryDirectory() as tmp, patch.object(runtime_recovery, 'ROOT', Path(tmp)):
            receipt = runtime_recovery.begin('node-a', data, {'pci': config.pci, 'vfs': []})
            runtime_recovery.finish(receipt, True)
            self.assertIsNone(runtime_recovery.pending(config.pci, 'node-a', data))
            target = runtime_recovery.path(config.pci)
            record = json.loads(target.read_text())
            record['original']['pci'] = '02:00.0'
            target.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, 'adapter identity'):
                runtime_recovery.pending(config.pci, 'node-a', data)
